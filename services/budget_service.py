"""Layanan orkestrasi utama aplikasi Personal Auto-Finance (Phase 1 & Phase 2).

Lapisan ini menjembatani UI (Streamlit) dan repository (SQLite/PostgreSQL),
menjalankan validasi input, membaca konfigurasi threshold terpusat, mengelola
multi-account personal ledger, serta menghitung seluruh metrik secara deterministik.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from config.settings import (
    ADHERENCE_THRESHOLDS,
    DEFAULT_BUDGET_CONFIG,
    PACING_THRESHOLDS,
    REWARD_POLICY,
    AdherenceThresholds,
    PacingThresholds,
    RewardPolicyConfig,
)
from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database
from models.domain import (
    Account,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetPeriod,
    Category,
    DashboardSnapshot,
    IncomeEntry,
    LedgerSummary,
    RewardDisbursementResult,
    Transaction,
)
from models.validators import (
    ValidationError,
    validate_account_input,
    validate_allocation_percentages,
    validate_budget_period_input,
    validate_category_name,
    validate_income_input,
    validate_reconciliation_input,
    validate_rupiah_amount,
    validate_transaction_input,
    validate_transfer_input,
)
from repositories.interfaces import (
    AccountRepository,
    BudgetPeriodRepository,
    CategoryRepository,
    IncomeRepository,
    ReconciliationRepository,
    SettingsRepository,
    TransactionRepository,
    TransferRepository,
)
from repositories.sqlite_repositories import (
    SQLiteAccountRepository,
    SQLiteBudgetPeriodRepository,
    SQLiteCategoryRepository,
    SQLiteIncomeRepository,
    SQLiteReconciliationRepository,
    SQLiteSettingsRepository,
    SQLiteTransactionRepository,
    SQLiteTransferRepository,
)
from services.budget_engine import (
    build_kpi_report,
    calculate_category_breakdown,
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_weekly_summaries,
)
from services.reward_engine import evaluate_reward
from utils.date_utils import get_month_date_range, resolve_elapsed_days
from utils.formatting import format_month_year

_KEEP_EXISTING: Any = object()


class BudgetControlService:
    """Service utama yang tidak bergantung pada Streamlit maupun SQLite secara langsung."""

    def __init__(
        self,
        period_repo: BudgetPeriodRepository,
        category_repo: CategoryRepository,
        transaction_repo: TransactionRepository,
        settings_repo: SettingsRepository,
        account_repo: AccountRepository | None = None,
        income_repo: IncomeRepository | None = None,
        transfer_repo: TransferRepository | None = None,
        reconciliation_repo: ReconciliationRepository | None = None,
    ) -> None:
        self.period_repo = period_repo
        self.category_repo = category_repo
        self.transaction_repo = transaction_repo
        self.settings_repo = settings_repo
        self.account_repo = account_repo
        self.income_repo = income_repo
        self.transfer_repo = transfer_repo
        self.reconciliation_repo = reconciliation_repo

    @classmethod
    def from_sqlite(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Composition root untuk merakit service dengan implementasi SQLite Phase 1 & Phase 2."""
        resolved_path = initialize_database(db_path, seed_defaults=True)
        cm = SQLiteConnectionManager(resolved_path)
        return cls(
            period_repo=SQLiteBudgetPeriodRepository(cm),
            category_repo=SQLiteCategoryRepository(cm),
            transaction_repo=SQLiteTransactionRepository(cm),
            settings_repo=SQLiteSettingsRepository(cm),
            account_repo=SQLiteAccountRepository(cm),
            income_repo=SQLiteIncomeRepository(cm),
            transfer_repo=SQLiteTransferRepository(cm),
            reconciliation_repo=SQLiteReconciliationRepository(cm),
        )

    @classmethod
    def from_database_url(cls, database_url: str) -> BudgetControlService:
        """Composition root untuk backend PostgreSQL / Supabase menggunakan `DATABASE_URL`."""
        from repositories.postgres_repositories import (
            PostgresAccountRepository,
            PostgresBudgetPeriodRepository,
            PostgresCategoryRepository,
            PostgresConnectionManager,
            PostgresIncomeRepository,
            PostgresReconciliationRepository,
            PostgresSettingsRepository,
            PostgresTransactionRepository,
            PostgresTransferRepository,
        )

        cm = PostgresConnectionManager(database_url)
        return cls(
            period_repo=PostgresBudgetPeriodRepository(cm),
            category_repo=PostgresCategoryRepository(cm),
            transaction_repo=PostgresTransactionRepository(cm),
            settings_repo=PostgresSettingsRepository(cm),
            account_repo=PostgresAccountRepository(cm),
            income_repo=PostgresIncomeRepository(cm),
            transfer_repo=PostgresTransferRepository(cm),
            reconciliation_repo=PostgresReconciliationRepository(cm),
        )

    @classmethod
    def from_env(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Memilih backend secara otomatis dari environment (`DATABASE_URL` -> PostgreSQL, selain itu SQLite lokal)."""
        from config.settings import get_database_backend, get_database_url

        if db_path is None and get_database_backend() == "postgres":
            url = get_database_url()
            if url:
                return cls.from_database_url(url)
        return cls.from_sqlite(db_path)

    # ------------------------------------------------------------------
    # Konfigurasi & Threshold Terpusat
    # ------------------------------------------------------------------
    def _get_settings_map(self) -> dict[str, str]:
        return {s.key: s.value for s in self.settings_repo.list_all()}

    @staticmethod
    def _parse_decimal(raw: str | None, fallback: Decimal) -> Decimal:
        if raw is None:
            return fallback
        try:
            parsed = Decimal(raw.strip())
            return parsed if parsed.is_finite() else fallback
        except (InvalidOperation, ValueError):
            return fallback

    @staticmethod
    def _parse_int(raw: str | None, fallback: int) -> int:
        if raw is None:
            return fallback
        try:
            return int(raw.strip())
        except ValueError:
            return fallback

    def get_pacing_thresholds(self) -> PacingThresholds:
        """Memuat threshold Pacing Index dari `application_settings` dengan fallback config."""
        smap = self._get_settings_map()
        ahead = self._parse_decimal(smap.get("pacing_ahead_max"), PACING_THRESHOLDS.ahead_max)
        on_track = self._parse_decimal(
            smap.get("pacing_on_track_max"), PACING_THRESHOLDS.on_track_max
        )
        at_risk = self._parse_decimal(
            smap.get("pacing_at_risk_max"), PACING_THRESHOLDS.at_risk_max
        )
        if not (Decimal("0") < ahead < on_track < at_risk):
            return PACING_THRESHOLDS
        return PacingThresholds(
            ahead_max=ahead,
            on_track_max=on_track,
            at_risk_max=at_risk,
        )

    def get_adherence_thresholds(self) -> AdherenceThresholds:
        """Memuat threshold Daily/Weekly Adherence dari `application_settings`."""
        smap = self._get_settings_map()
        excellent = self._parse_decimal(
            smap.get("adherence_excellent_min"), ADHERENCE_THRESHOLDS.excellent_min
        )
        good = self._parse_decimal(
            smap.get("adherence_good_min"), ADHERENCE_THRESHOLDS.good_min
        )
        monitor = self._parse_decimal(
            smap.get("adherence_monitor_min"), ADHERENCE_THRESHOLDS.monitor_min
        )
        if not (Decimal("0") <= monitor < good < excellent <= Decimal("100")):
            return ADHERENCE_THRESHOLDS
        return AdherenceThresholds(
            excellent_min=excellent,
            good_min=good,
            monitor_min=monitor,
        )

    def get_reward_policy(self) -> RewardPolicyConfig:
        """Memuat kebijakan default reward dari `application_settings`."""
        smap = self._get_settings_map()
        min_adh = self._parse_decimal(
            smap.get("reward_min_adherence_pct"), REWARD_POLICY.min_daily_adherence_pct
        )
        if min_adh < Decimal("0") or min_adh > Decimal("100"):
            min_adh = REWARD_POLICY.min_daily_adherence_pct

        sav = self._parse_int(
            smap.get("default_savings_percentage"), REWARD_POLICY.default_savings_percentage
        )
        rew = self._parse_int(
            smap.get("default_reward_percentage"), REWARD_POLICY.default_reward_percentage
        )
        buf = self._parse_int(
            smap.get("default_next_month_buffer_percentage"),
            REWARD_POLICY.default_next_month_buffer_percentage,
        )
        if sav + rew + buf != 100 or min(sav, rew, buf) < 0:
            sav = REWARD_POLICY.default_savings_percentage
            rew = REWARD_POLICY.default_reward_percentage
            buf = REWARD_POLICY.default_next_month_buffer_percentage

        max_rew = self._parse_int(
            smap.get("default_maximum_reward"), REWARD_POLICY.default_maximum_reward
        )
        if max_rew < 0:
            max_rew = REWARD_POLICY.default_maximum_reward

        return RewardPolicyConfig(
            min_daily_adherence_pct=min_adh,
            default_savings_percentage=sav,
            default_reward_percentage=rew,
            default_next_month_buffer_percentage=buf,
            default_maximum_reward=max_rew,
        )

    def list_settings(self) -> list[ApplicationSetting]:
        return self.settings_repo.list_all()

    def update_system_defaults(
        self,
        *,
        default_monthly_budget: int,
        default_daily_budget: int,
        default_savings_percentage: int,
        default_reward_percentage: int,
        default_next_month_buffer_percentage: int,
        default_maximum_reward: int,
        reward_min_adherence_pct: float,
        default_rollover_release_percentage: int = 100,
        default_max_daily_rollover_cap: int = 0,
        default_protected_savings_buffer: int = 0,
    ) -> None:
        """Memperbarui pengaturan default sistem di tabel `application_settings`."""
        clean_monthly = validate_rupiah_amount(
            default_monthly_budget, "Default monthly budget", allow_zero=False
        )
        clean_daily = validate_rupiah_amount(
            default_daily_budget, "Default daily budget", allow_zero=False
        )
        if clean_daily > clean_monthly:
            raise ValidationError(
                "Default daily budget tidak boleh melebihi default monthly budget."
            )
        sav, rew, buf = validate_allocation_percentages(
            default_savings_percentage,
            default_reward_percentage,
            default_next_month_buffer_percentage,
        )
        clean_max_reward = validate_rupiah_amount(
            default_maximum_reward, "Default maksimum reward", allow_zero=True
        )
        min_adh_dec = Decimal(str(reward_min_adherence_pct))
        if min_adh_dec < Decimal("0") or min_adh_dec > Decimal("100"):
            raise ValidationError("Minimal Daily Adherence reward harus antara 0% dan 100%.")

        if (
            isinstance(default_rollover_release_percentage, bool)
            or not isinstance(default_rollover_release_percentage, int)
            or default_rollover_release_percentage < 0
            or default_rollover_release_percentage > 100
        ):
            raise ValidationError(
                "Default rollover release percentage wajib bilangan bulat 0 hingga 100."
            )
        clean_rollover_cap = validate_rupiah_amount(
            default_max_daily_rollover_cap,
            "Default maksimum rollover harian",
            allow_zero=True,
        )
        clean_protected_buf = validate_rupiah_amount(
            default_protected_savings_buffer,
            "Default protected savings buffer",
            allow_zero=True,
        )
        if clean_protected_buf > clean_monthly:
            raise ValidationError(
                "Default protected savings buffer tidak boleh melebihi default monthly budget."
            )

        updates = {
            "default_monthly_budget": str(clean_monthly),
            "default_daily_budget": str(clean_daily),
            "default_savings_percentage": str(sav),
            "default_reward_percentage": str(rew),
            "default_next_month_buffer_percentage": str(buf),
            "default_maximum_reward": str(clean_max_reward),
            "reward_min_adherence_pct": str(min_adh_dec),
            "default_rollover_release_percentage": str(default_rollover_release_percentage),
            "default_max_daily_rollover_cap": str(clean_rollover_cap),
            "default_protected_savings_buffer": str(clean_protected_buf),
        }
        for key, value in updates.items():
            self.settings_repo.upsert(key, value)

    # ------------------------------------------------------------------
    # Budget Periods
    # ------------------------------------------------------------------
    def list_budget_periods(self) -> list[BudgetPeriod]:
        return self.period_repo.list_all()

    def get_budget_period(self, year: int, month: int) -> BudgetPeriod | None:
        return self.period_repo.get_by_year_month(year, month)

    def get_or_default_budget_period(self, year: int, month: int) -> tuple[BudgetPeriod, bool]:
        """Mengambil periode budget dari database, atau mengembalikan preview default jika belum disimpan."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is not None:
            return existing, True

        smap = self._get_settings_map()
        policy = self.get_reward_policy()
        raw_cap = self._parse_int(
            smap.get("default_max_daily_rollover_cap"),
            DEFAULT_BUDGET_CONFIG.max_daily_rollover_cap,
        )
        rollover_pct = self._parse_int(
            smap.get("default_rollover_release_percentage"),
            DEFAULT_BUDGET_CONFIG.rollover_release_percentage,
        )
        if rollover_pct < 0 or rollover_pct > 100:
            rollover_pct = DEFAULT_BUDGET_CONFIG.rollover_release_percentage
        protected_buf = max(
            0,
            self._parse_int(
                smap.get("default_protected_savings_buffer"),
                DEFAULT_BUDGET_CONFIG.protected_savings_buffer,
            ),
        )
        default_period = BudgetPeriod(
            id=None,
            year=year,
            month=month,
            monthly_budget=self._parse_int(
                smap.get("default_monthly_budget"), DEFAULT_BUDGET_CONFIG.monthly_budget
            ),
            default_daily_budget=self._parse_int(
                smap.get("default_daily_budget"), DEFAULT_BUDGET_CONFIG.default_daily_budget
            ),
            savings_percentage=policy.default_savings_percentage,
            reward_percentage=policy.default_reward_percentage,
            next_month_buffer_percentage=policy.default_next_month_buffer_percentage,
            maximum_reward=policy.default_maximum_reward,
            rollover_release_percentage=rollover_pct,
            max_daily_rollover_cap=raw_cap if raw_cap > 0 else None,
            protected_savings_buffer=protected_buf,
        )
        return default_period, False

    def _assert_period_is_open(self, year: int, month: int, action_label: str) -> None:
        """Menolak mutasi data apabila periode bulan terkait berstatus sudah ditutup."""
        period = self.period_repo.get_by_year_month(year, month)
        if period is not None and period.period_closed:
            raise ValidationError(
                f"Periode {format_month_year(year, month)} sudah ditutup dan dikonfirmasi. "
                f"Buka kembali periode terlebih dahulu sebelum {action_label}."
            )

    def save_budget_period(
        self,
        *,
        year: int,
        month: int,
        monthly_budget: int,
        default_daily_budget: int,
        savings_percentage: int = 80,
        reward_percentage: int = 10,
        next_month_buffer_percentage: int = 10,
        maximum_reward: int = 100_000,
        rollover_release_percentage: int = 100,
        max_daily_rollover_cap: int | None = None,
        protected_savings_buffer: int = 0,
    ) -> BudgetPeriod:
        """Memvalidasi dan menyimpan (insert/update) konfigurasi budget bulanan & rollover guardrails."""
        validated = validate_budget_period_input(
            year=year,
            month=month,
            monthly_budget=monthly_budget,
            default_daily_budget=default_daily_budget,
            savings_percentage=savings_percentage,
            reward_percentage=reward_percentage,
            next_month_buffer_percentage=next_month_buffer_percentage,
            maximum_reward=maximum_reward,
            rollover_release_percentage=rollover_release_percentage,
            max_daily_rollover_cap=max_daily_rollover_cap,
            protected_savings_buffer=protected_savings_buffer,
        )
        self._assert_period_is_open(
            int(validated["year"]), int(validated["month"]), "mengubah pengaturan budget periode"
        )
        period = BudgetPeriod(id=None, **validated)
        return self.period_repo.upsert(period)

    def close_budget_period(
        self,
        year: int,
        month: int,
        *,
        confirmed: bool,
        as_of_date: date | None = None,
    ) -> BudgetPeriod:
        """Menutup dan mengonfirmasi periode bulan yang sudah selesai melalui service layer.

        Aturan:
        - Hanya bulan yang sudah selesai (`period_status == "past"`) yang boleh ditutup.
        - Bulan berjalan dan bulan masa depan ditolak.
        - Pengguna wajib memberikan konfirmasi eksplisit bahwa seluruh transaksi sudah dicatat.
        """
        if not confirmed:
            raise ValidationError(
                'Konfirmasi wajib dicentang: "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."'
            )

        ref_date = as_of_date or date.today()
        _, period_status = resolve_elapsed_days(year, month, ref_date)
        if period_status == "current":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} masih berjalan dan belum dapat ditutup sebelum bulan berakhir."
            )
        if period_status == "future":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} berada di masa depan dan tidak dapat ditutup."
            )

        existing = self.period_repo.get_by_year_month(year, month)
        if existing is None:
            default_period, _ = self.get_or_default_budget_period(year, month)
            existing = self.period_repo.upsert(default_period)

        if existing.period_closed:
            return existing

        closed_timestamp = datetime.now(timezone.utc)
        return self.period_repo.set_period_closed(
            year,
            month,
            period_closed=True,
            closed_at=closed_timestamp,
        )

    def reopen_budget_period(self, year: int, month: int) -> BudgetPeriod:
        """Membuka kembali periode yang sudah ditutup sehingga transaksi dapat diubah dan reward terkunci ulang."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is None:
            raise ValidationError(
                f"Periode {format_month_year(year, month)} belum tersimpan sehingga tidak perlu dibuka kembali."
            )
        if not existing.period_closed:
            return existing
        return self.period_repo.set_period_closed(
            year,
            month,
            period_closed=False,
            closed_at=None,
        )

    def delete_budget_period(self, year: int, month: int) -> bool:
        """Menghapus target budget periode tertentu selama periode tersebut belum ditutup."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is None:
            raise ValidationError(
                f"Target budget {format_month_year(year, month)} belum tersimpan."
            )
        self._assert_period_is_open(year, month, "menghapus target budget")
        return self.period_repo.delete(year, month)

    # ------------------------------------------------------------------
    # Categories
    # ------------------------------------------------------------------
    def list_categories(self, *, active_only: bool = True) -> list[Category]:
        return self.category_repo.list_all(active_only=active_only)

    def create_category(self, name: str) -> Category:
        clean_name = validate_category_name(name)
        existing = self.category_repo.get_by_name(clean_name)
        if existing is not None:
            raise ValidationError(f"Kategori '{clean_name}' sudah terdaftar.")
        return self.category_repo.create(clean_name, transaction_type="expense")

    def update_category(
        self,
        category_id: int,
        *,
        name: str,
        is_active: bool = True,
    ) -> Category:
        """Memperbarui nama dan status aktif kategori pengeluaran."""
        existing = self.category_repo.get_by_id(category_id)
        if existing is None:
            raise ValidationError("Kategori tidak ditemukan.")
        clean_name = validate_category_name(name)
        by_name = self.category_repo.get_by_name(clean_name)
        if by_name is not None and by_name.id != category_id:
            raise ValidationError(f"Nama kategori '{clean_name}' sudah dipakai kategori lain.")
        return self.category_repo.update(category_id, name=clean_name, is_active=bool(is_active))

    def delete_category(self, category_id: int) -> bool:
        """Menghapus kategori permanen jika belum dipakai di transaksi mana pun."""
        existing = self.category_repo.get_by_id(category_id)
        if existing is None:
            raise ValidationError("Kategori tidak ditemukan.")
        usage = self.category_repo.count_usage(category_id)
        if usage > 0:
            raise ValidationError(
                f"Kategori '{existing.name}' masih dipakai pada {usage} transaksi. "
                "Nonaktifkan saja agar riwayat transaksi tetap aman."
            )
        return self.category_repo.delete(category_id)

    def get_sandbox_mode(self) -> str:
        """Mengembalikan mode sandbox aktif ('clean' atau 'demo')."""
        setting = self.settings_repo.get("sandbox_mode")
        if setting is not None and setting.value in ("clean", "demo"):
            return setting.value
        return "demo"

    def set_sandbox_mode(self, mode: str) -> None:
        """Menyimpan mode sandbox ('clean' agar tidak isi otomatis, atau 'demo')."""
        if mode not in ("clean", "demo"):
            raise ValidationError("Mode sandbox harus 'clean' atau 'demo'.")
        self.settings_repo.upsert(
            "sandbox_mode",
            mode,
            description="Status data awal: 'clean' (mulai dari 0) atau 'demo' (data contoh).",
        )

    # ------------------------------------------------------------------
    # Helpers Internal Personal Ledger
    # ------------------------------------------------------------------
    def _require_ledger_repos(self) -> tuple[
        AccountRepository,
        IncomeRepository,
        TransferRepository,
        ReconciliationRepository,
    ]:
        if (
            self.account_repo is None
            or self.income_repo is None
            or self.transfer_repo is None
            or self.reconciliation_repo is None
        ):
            raise RuntimeError(
                "Repository personal ledger belum dikonfigurasi pada BudgetControlService."
            )
        return (
            self.account_repo,
            self.income_repo,
            self.transfer_repo,
            self.reconciliation_repo,
        )

    def _recalculate_accounts(self, *account_ids: int | None) -> None:
        if self.account_repo is None:
            return
        seen: set[int] = set()
        for acc_id in account_ids:
            if acc_id is not None and acc_id not in seen:
                self.account_repo.recalculate_balance(acc_id)
                seen.add(acc_id)

    # ------------------------------------------------------------------
    # Transactions (Create, Read, Update, Soft Delete, Restore)
    # ------------------------------------------------------------------
    def record_expense(
        self,
        *,
        transaction_date: date | str,
        amount: int,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = None,
        idempotency_hash: str | None = None,
    ) -> Transaction:
        """Memvalidasi dan mencatat transaksi pengeluaran baru serta memperbarui saldo akun terkait."""
        validated = validate_transaction_input(
            transaction_date=transaction_date,
            amount=amount,
            category_id=category_id,
            description=description,
            is_reward=is_reward,
            is_complete=is_complete,
            transaction_type="expense",
            require_category=require_category,
            account_id=account_id,
            idempotency_hash=idempotency_hash,
        )
        tx_date: date = validated["transaction_date"]
        self._assert_period_is_open(
            tx_date.year, tx_date.month, "menambahkan transaksi baru"
        )
        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia untuk menautkan akun sumber dana.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                raise ValidationError("Akun sumber dana tidak ditemukan atau tidak aktif.")

        if validated["idempotency_hash"] is not None:
            if self.transaction_repo.exists_by_idempotency_hash(validated["idempotency_hash"]):
                raise ValidationError(
                    "Transaksi duplikat terdeteksi berdasarkan idempotency_hash dan tidak disimpan ulang."
                )

        tx = Transaction(id=None, **validated)
        created = self.transaction_repo.create(tx)
        self._recalculate_accounts(created.account_id)
        return created

    def update_expense(
        self,
        transaction_id: int,
        *,
        transaction_date: date | str,
        amount: int,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = _KEEP_EXISTING,
    ) -> Transaction:
        """Memperbarui transaksi pengeluaran aktif.

        Perubahan pada transaksi masa lalu otomatis memicu perhitungan ulang
        deterministik untuk seluruh hari setelah tanggal transaksi tersebut dan
        memperbarui saldo akun sumber dana lama maupun baru.
        """
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "mengubah transaksi",
        )

        resolved_account_id = (
            existing.account_id if account_id is _KEEP_EXISTING else account_id
        )

        validated = validate_transaction_input(
            transaction_date=transaction_date,
            amount=amount,
            category_id=category_id,
            description=description,
            is_reward=is_reward,
            is_complete=is_complete,
            transaction_type="expense",
            require_category=require_category,
            account_id=resolved_account_id,
            idempotency_hash=existing.idempotency_hash,
        )
        new_date: date = validated["transaction_date"]
        if (new_date.year, new_date.month) != (
            existing.transaction_date.year,
            existing.transaction_date.month,
        ):
            self._assert_period_is_open(
                new_date.year,
                new_date.month,
                "memindahkan transaksi ke periode tersebut",
            )

        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None:
                raise ValidationError("Kategori yang dipilih tidak ditemukan.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None:
                raise ValidationError("Akun sumber dana yang dipilih tidak ditemukan.")

        updated = Transaction(id=transaction_id, **validated)
        saved = self.transaction_repo.update(updated)
        self._recalculate_accounts(existing.account_id, saved.account_id)
        return saved

    def soft_delete_transaction(self, transaction_id: int) -> bool:
        """Menghapus transaksi secara lembut (`deleted_at`) dan menghitung ulang saldo akun terkait."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "menghapus transaksi",
        )
        deleted = self.transaction_repo.soft_delete(transaction_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def restore_transaction(self, transaction_id: int) -> bool:
        """Memulihkan transaksi yang sebelumnya di-soft-delete dan menghitung ulang saldo akun."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=True)
        if existing is None or existing.deleted_at is None:
            return False
        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "memulihkan transaksi",
        )
        restored = self.transaction_repo.restore(transaction_id)
        if restored:
            self._recalculate_accounts(existing.account_id)
        return restored

    def list_month_transactions(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        start_date, end_date = get_month_date_range(year, month)
        return self.transaction_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    # ------------------------------------------------------------------
    # Phase 2 Personal Ledger: Accounts, Income, Transfers, Reconciliations, Reward Disbursement
    # ------------------------------------------------------------------
    def list_accounts(self, *, active_only: bool = True) -> list[Account]:
        if self.account_repo is None:
            return []
        return self.account_repo.list_all(active_only=active_only)

    def get_account(self, account_id: int) -> Account | None:
        if self.account_repo is None:
            return None
        return self.account_repo.get_by_id(account_id)

    def create_account(
        self,
        *,
        name: str,
        account_type: str,
        initial_balance: int = 0,
    ) -> Account:
        """Memvalidasi dan membuat akun keuangan baru pada personal ledger."""
        account_repo, _, _, _ = self._require_ledger_repos()
        validated = validate_account_input(
            name=name,
            account_type=account_type,
            initial_balance=initial_balance,
        )
        existing = account_repo.get_by_name(validated["name"])
        if existing is not None:
            raise ValidationError(f"Akun dengan nama '{validated['name']}' sudah terdaftar.")
        account = Account(
            id=None,
            name=validated["name"],
            account_type=validated["account_type"],
            initial_balance=validated["initial_balance"],
            current_balance=validated["initial_balance"],
            is_active=True,
        )
        return account_repo.create(account)

    def toggle_account_active(self, account_id: int, *, is_active: bool) -> Account:
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        return account_repo.set_active(account_id, is_active=is_active)

    def update_account(
        self,
        account_id: int,
        *,
        name: str,
        account_type: str,
        initial_balance: int,
        is_active: bool = True,
    ) -> Account:
        """Memperbarui nama, tipe, saldo awal, dan status akun lalu menghitung ulang saldo saat ini."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        validated = validate_account_input(
            name=name,
            account_type=account_type,
            initial_balance=initial_balance,
        )
        by_name = account_repo.get_by_name(validated["name"])
        if by_name is not None and by_name.id != account_id:
            raise ValidationError(f"Nama akun '{validated['name']}' sudah dipakai akun lain.")
        return account_repo.update(
            account_id,
            name=validated["name"],
            account_type=validated["account_type"],
            initial_balance=validated["initial_balance"],
            is_active=bool(is_active),
        )

    def delete_account(self, account_id: int) -> bool:
        """Menghapus akun permanen jika belum memiliki riwayat transaksi, pemasukan, transfer, atau rekonsiliasi."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise ValidationError("Akun tidak ditemukan.")
        refs = account_repo.count_references(account_id)
        total_refs = sum(refs.values())
        if total_refs > 0:
            raise ValidationError(
                f"Akun '{existing.name}' masih terhubung ke {total_refs} catatan keuangan. "
                "Nonaktifkan saja agar riwayat saldo tetap akurat."
            )
        return account_repo.delete(account_id)

    def get_ledger_summary(self) -> LedgerSummary:
        """Menghitung total kekayaan bersih, saldo likuid, tabungan, dan dompet reward secara deterministik."""
        if self.account_repo is None:
            return LedgerSummary(
                total_net_worth=0,
                liquid_balance=0,
                savings_balance=0,
                reward_wallet_balance=0,
                active_account_count=0,
                accounts=[],
            )
        accounts = self.account_repo.list_all(active_only=True)
        total_net_worth = sum(a.current_balance for a in accounts)
        liquid_balance = sum(
            a.current_balance for a in accounts if a.account_type in ("bank", "ewallet", "cash")
        )
        savings_balance = sum(
            a.current_balance for a in accounts if a.account_type == "savings"
        )
        reward_wallet_balance = sum(
            a.current_balance for a in accounts if a.account_type == "reward_wallet"
        )
        return LedgerSummary(
            total_net_worth=total_net_worth,
            liquid_balance=liquid_balance,
            savings_balance=savings_balance,
            reward_wallet_balance=reward_wallet_balance,
            active_account_count=len(accounts),
            accounts=accounts,
        )

    def record_income(
        self,
        *,
        account_id: int,
        entry_date: date | str,
        amount: int,
        source: str,
        notes: str = "",
        idempotency_hash: str | None = None,
    ) -> IncomeEntry:
        """Mencatat pemasukan kas ke akun tujuan tanpa mengubah `monthly_budget` secara otomatis."""
        account_repo, income_repo, _, _ = self._require_ledger_repos()
        validated = validate_income_input(
            account_id=account_id,
            entry_date=entry_date,
            amount=amount,
            source=source,
            notes=notes,
            idempotency_hash=idempotency_hash,
        )
        inc_date: date = validated["entry_date"]
        self._assert_period_is_open(inc_date.year, inc_date.month, "mencatat pemasukan baru")

        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None or not acc.is_active:
            raise ValidationError("Akun tujuan pemasukan tidak ditemukan atau tidak aktif.")

        if validated["idempotency_hash"] is not None:
            if income_repo.exists_by_idempotency_hash(validated["idempotency_hash"]):
                raise ValidationError(
                    "Pemasukan duplikat terdeteksi berdasarkan idempotency_hash dan tidak disimpan ulang."
                )

        period = self.period_repo.get_by_year_month(inc_date.year, inc_date.month)
        entry = IncomeEntry(
            id=None,
            period_id=period.id if period is not None else None,
            account_id=validated["account_id"],
            entry_date=inc_date,
            amount=validated["amount"],
            source=validated["source"],
            notes=validated["notes"],
            is_deleted=False,
            idempotency_hash=validated["idempotency_hash"],
        )
        created = income_repo.create(entry)
        self._recalculate_accounts(created.account_id)
        return created

    def soft_delete_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_period_is_open(
            existing.entry_date.year, existing.entry_date.month, "menghapus catatan pemasukan"
        )
        deleted = income_repo.soft_delete(income_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def restore_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=True)
        if existing is None or not existing.is_deleted:
            return False
        self._assert_period_is_open(
            existing.entry_date.year, existing.entry_date.month, "memulihkan catatan pemasukan"
        )
        restored = income_repo.restore(income_id)
        if restored:
            self._recalculate_accounts(existing.account_id)
        return restored

    def list_month_incomes(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        if self.income_repo is None:
            return []
        start_date, end_date = get_month_date_range(year, month)
        return self.income_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def _resolve_transfer_fee_category_id(self) -> int:
        for preferred in ("Tagihan & Utilitas", "Lainnya"):
            cat = self.category_repo.get_by_name(preferred)
            if cat is not None and cat.id is not None and cat.is_active:
                return int(cat.id)
        active = self.category_repo.list_all(active_only=True)
        if active and active[0].id is not None:
            return int(active[0].id)
        created = self.category_repo.create("Lainnya", transaction_type="expense")
        assert created.id is not None
        return int(created.id)

    def record_transfer(
        self,
        *,
        from_account_id: int,
        to_account_id: int,
        transfer_date: date | str,
        amount: int,
        fee_amount: int = 0,
        notes: str = "",
    ) -> AccountTransfer:
        """Memindahkan dana antar-akun secara atomik tanpa double-counting pokok transfer pada budget.

        Jika `fee_amount > 0`, biaya admin dicatat sebagai pengeluaran nyata (`transactions`)
        pada akun asal sehingga hanya biaya admin yang mengurangi budget, sedangkan pokok
        transfer hanya memindahkan saldo antar-akun.
        """
        account_repo, _, transfer_repo, _ = self._require_ledger_repos()
        validated = validate_transfer_input(
            from_account_id=from_account_id,
            to_account_id=to_account_id,
            transfer_date=transfer_date,
            amount=amount,
            fee_amount=fee_amount,
            notes=notes,
        )
        from_acc = account_repo.get_by_id(validated["from_account_id"])
        to_acc = account_repo.get_by_id(validated["to_account_id"])
        if from_acc is None or not from_acc.is_active:
            raise ValidationError("Akun asal transfer tidak ditemukan atau tidak aktif.")
        if to_acc is None or not to_acc.is_active:
            raise ValidationError("Akun tujuan transfer tidak ditemukan atau tidak aktif.")

        tr_date: date = validated["transfer_date"]
        fee_tx_id: int | None = None
        if validated["fee_amount"] > 0:
            self._assert_period_is_open(
                tr_date.year, tr_date.month, "mencatat biaya admin transfer"
            )
            fee_cat_id = self._resolve_transfer_fee_category_id()
            fee_desc = f"Biaya admin transfer {from_acc.name} ke {to_acc.name}"
            if validated["notes"]:
                fee_desc = f"{fee_desc} ({validated['notes']})"
            fee_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tr_date,
                    transaction_type="expense",
                    amount=validated["fee_amount"],
                    category_id=fee_cat_id,
                    description=fee_desc[:200],
                    is_reward=False,
                    is_complete=True,
                    account_id=validated["from_account_id"],
                )
            )
            fee_tx_id = fee_tx.id

        transfer = AccountTransfer(
            id=None,
            from_account_id=validated["from_account_id"],
            to_account_id=validated["to_account_id"],
            transfer_date=tr_date,
            amount=validated["amount"],
            fee_amount=validated["fee_amount"],
            notes=validated["notes"],
            fee_transaction_id=fee_tx_id,
        )
        created = transfer_repo.create(transfer)
        self._recalculate_accounts(created.from_account_id, created.to_account_id)
        return created

    def list_transfers(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[AccountTransfer]:
        if self.transfer_repo is None:
            return []
        return self.transfer_repo.list_all(start_date=start_date, end_date=end_date)

    def reconcile_account_balance(
        self,
        *,
        account_id: int,
        actual_balance: int,
        reconciliation_date: date | str | None = None,
        notes: str = "",
    ) -> BalanceReconciliation:
        """Merekonsiliasi saldo sistem akun terhadap saldo aktual serta mencatat selisihnya."""
        account_repo, _, _, recon_repo = self._require_ledger_repos()
        validated = validate_reconciliation_input(
            account_id=account_id,
            reconciliation_date=reconciliation_date or date.today(),
            actual_balance=actual_balance,
            notes=notes,
        )
        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None:
            raise ValidationError("Akun untuk rekonsiliasi tidak ditemukan.")

        refreshed = account_repo.recalculate_balance(validated["account_id"])
        system_bal = refreshed.current_balance
        actual_bal = validated["actual_balance"]
        discrepancy = actual_bal - system_bal

        record = BalanceReconciliation(
            id=None,
            account_id=validated["account_id"],
            reconciliation_date=validated["reconciliation_date"],
            system_balance=system_bal,
            actual_balance=actual_bal,
            discrepancy_amount=discrepancy,
            notes=validated["notes"],
        )
        created = recon_repo.create(record)
        self._recalculate_accounts(validated["account_id"])
        return created

    def list_reconciliations(self, *, account_id: int | None = None) -> list[BalanceReconciliation]:
        if self.reconciliation_repo is None:
            return []
        return self.reconciliation_repo.list_all(account_id=account_id)

    def disburse_period_reward_and_savings(
        self,
        year: int,
        month: int,
        *,
        source_account_id: int | None = None,
        savings_account_id: int | None = None,
        reward_account_id: int | None = None,
        disbursement_date: date | None = None,
        as_of_date: date | None = None,
    ) -> RewardDisbursementResult:
        """Menyalurkan alokasi tabungan & reward periode tertutup ke akun `savings` dan `reward_wallet`.

        Aturan ketat:
        - Periode wajib sudah ditutup (`period_closed = True`) dan reward berstatus `is_unlocked = True`.
        - Penyaluran hanya dapat dilakukan satu kali per periode (`reward_disbursed_at IS NULL`).
        - Menggunakan transfer antar-akun tanpa biaya admin (`fee_amount = 0`) agar tidak mengubah
          pengeluaran periode tertutup dan menjaga konservasi net worth.
        """
        account_repo, _, _, _ = self._require_ledger_repos()
        period = self.period_repo.get_by_year_month(year, month)
        if period is None or not period.period_closed:
            raise ValidationError(
                f"Periode {format_month_year(year, month)} belum ditutup dan dikonfirmasi. "
                "Tutup periode terlebih dahulu sebelum menyalurkan tabungan & reward."
            )
        if period.reward_disbursed_at is not None:
            raise ValidationError(
                f"Alokasi tabungan & reward untuk {format_month_year(year, month)} sudah pernah disalurkan."
            )

        ref_date = as_of_date or date.today()
        snapshot = self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        rw = snapshot.reward_evaluation
        if not rw.is_unlocked:
            reason = rw.lock_reasons[0] if rw.lock_reasons else "Syarat kelayakan reward belum terpenuhi."
            raise ValidationError(f"Penyaluran ditolak karena reward masih terkunci: {reason}")

        active_accounts = account_repo.list_all(active_only=True)
        if source_account_id is not None:
            source_acc = account_repo.get_by_id(source_account_id)
        else:
            source_acc = next(
                (a for a in active_accounts if a.account_type in ("bank", "ewallet", "cash")),
                None,
            )
        if source_acc is None or not source_acc.is_active or source_acc.id is None:
            raise ValidationError(
                "Akun sumber penyaluran (rekening bank/e-wallet/tunai aktif) tidak ditemukan."
            )

        savings_acc = (
            account_repo.get_by_id(savings_account_id)
            if savings_account_id is not None
            else next((a for a in active_accounts if a.account_type == "savings"), None)
        )
        reward_acc = (
            account_repo.get_by_id(reward_account_id)
            if reward_account_id is not None
            else next((a for a in active_accounts if a.account_type == "reward_wallet"), None)
        )

        if rw.savings_allocation > 0:
            if savings_acc is None or not savings_acc.is_active or savings_acc.id is None:
                raise ValidationError(
                    "Akun Tabungan (tipe 'savings') aktif tidak ditemukan. Buat akun tabungan terlebih dahulu."
                )
            if savings_acc.id == source_acc.id:
                raise ValidationError("Akun sumber penyaluran tidak boleh sama dengan akun Tabungan tujuan.")

        if rw.reward_allowance > 0:
            if reward_acc is None or not reward_acc.is_active or reward_acc.id is None:
                raise ValidationError(
                    "Akun Dompet Reward (tipe 'reward_wallet') aktif tidak ditemukan. Buat akun Dompet Reward terlebih dahulu."
                )
            if reward_acc.id == source_acc.id:
                raise ValidationError("Akun sumber penyaluran tidak boleh sama dengan akun Dompet Reward.")

        transfer_dt = disbursement_date or ref_date
        period_label = format_month_year(year, month)

        savings_tr: AccountTransfer | None = None
        reward_tr: AccountTransfer | None = None

        if rw.savings_allocation > 0 and savings_acc is not None and savings_acc.id is not None:
            savings_tr = self.record_transfer(
                from_account_id=source_acc.id,
                to_account_id=savings_acc.id,
                transfer_date=transfer_dt,
                amount=rw.savings_allocation,
                fee_amount=0,
                notes=f"Penyaluran alokasi tabungan periode {period_label}",
            )

        if rw.reward_allowance > 0 and reward_acc is not None and reward_acc.id is not None:
            reward_tr = self.record_transfer(
                from_account_id=source_acc.id,
                to_account_id=reward_acc.id,
                transfer_date=transfer_dt,
                amount=rw.reward_allowance,
                fee_amount=0,
                notes=f"Penyaluran reward allowance periode {period_label}",
            )

        updated_period = self.period_repo.set_reward_disbursed(
            year, month, disbursed_at=datetime.now(timezone.utc)
        )
        return RewardDisbursementResult(
            period=updated_period,
            savings_amount=rw.savings_allocation,
            reward_amount=rw.reward_allowance,
            savings_transfer=savings_tr,
            reward_transfer=reward_tr,
        )

    # ------------------------------------------------------------------
    # Dashboard Snapshot & Deterministic Aggregation
    # ------------------------------------------------------------------
    def get_dashboard_snapshot(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> DashboardSnapshot:
        """Menghitung snapshot lengkap satu bulan secara deterministik dari source transactions & ledger."""
        ref_date = as_of_date or date.today()
        period, _ = self.get_or_default_budget_period(year, month)
        transactions = self.list_month_transactions(year, month, include_deleted=False)
        incomes = self.list_month_incomes(year, month, include_deleted=False)

        _, period_status = resolve_elapsed_days(year, month, ref_date)
        if period_status == "past":
            total_cash_inflow = sum(inc.amount for inc in incomes)
        elif period_status == "current":
            total_cash_inflow = sum(inc.amount for inc in incomes if inc.entry_date <= ref_date)
        else:
            total_cash_inflow = 0

        pacing_thresholds = self.get_pacing_thresholds()
        adherence_thresholds = self.get_adherence_thresholds()
        reward_policy = self.get_reward_policy()

        daily_summaries = calculate_daily_summaries(period, transactions, ref_date)
        weekly_summaries = calculate_weekly_summaries(
            year, month, daily_summaries, adherence_thresholds
        )
        forecast = calculate_forecast(period, daily_summaries, ref_date)
        monthly_summary = calculate_monthly_summary(
            period=period,
            daily_summaries=daily_summaries,
            weekly_summaries=weekly_summaries,
            forecast=forecast,
            active_transaction_count=len(transactions),
            as_of_date=ref_date,
            pacing_thresholds=pacing_thresholds,
            adherence_thresholds=adherence_thresholds,
            total_cash_inflow=total_cash_inflow,
        )
        kpi_report = build_kpi_report(monthly_summary, forecast)
        reward_eval = evaluate_reward(
            period=period,
            monthly_summary=monthly_summary,
            transactions=transactions,
            as_of_date=ref_date,
            reward_policy=reward_policy,
        )
        category_breakdown = calculate_category_breakdown(
            transactions, year, month, ref_date
        )

        # Tentukan fokus hari untuk ringkasan "Hari Ini / Hari Referensi"
        focus_day = None
        if daily_summaries:
            if period_status == "current":
                focus_day = next(
                    (d for d in daily_summaries if d.target_date == ref_date),
                    daily_summaries[-1],
                )
            elif period_status == "past":
                focus_day = daily_summaries[-1]
            else:
                focus_day = daily_summaries[0]

        ledger_summary = self.get_ledger_summary() if self.account_repo is not None else None

        return DashboardSnapshot(
            budget_period=period,
            reference_date=ref_date,
            focus_day=focus_day,
            daily_summaries=daily_summaries,
            weekly_summaries=weekly_summaries,
            monthly_summary=monthly_summary,
            forecast=forecast,
            kpi_report=kpi_report,
            reward_evaluation=reward_eval,
            category_breakdown=category_breakdown,
            transactions=transactions,
            incomes=incomes,
            ledger_summary=ledger_summary,
        )
