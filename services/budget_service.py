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
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    DashboardSnapshot,
    FinancialGoal,
    IncomeEntry,
    LedgerSummary,
    MoneyAmount,
    NetWorthSnapshot,
    ProjectionInsights,
    ReimbursementEntry,
    RewardDisbursementResult,
    Transaction,
    WealthAsset,
    WealthLiability,
)
from models.validators import (
    ValidationError,
    validate_account_input,
    validate_allocation_percentages,
    validate_budget_period_input,
    validate_category_name,
    validate_financial_goal_input,
    validate_funding_mode,
    validate_income_input,
    validate_net_worth_snapshot_input,
    validate_reconciliation_input,
    validate_reimbursement_input,
    validate_rupiah_amount,
    validate_transaction_input,
    validate_transfer_input,
    validate_wealth_asset_input,
    validate_wealth_liability_input,
)
from repositories.interfaces import (
    AccountRepository,
    BudgetPeriodRepository,
    BudgetPlannerRepository,
    CategoryRepository,
    IncomeRepository,
    ReconciliationRepository,
    ReimbursementRepository,
    SettingsRepository,
    TransactionRepository,
    TransferRepository,
    WealthRepository,
)
from repositories.sqlite_repositories import (
    SQLiteAccountRepository,
    SQLiteBudgetPeriodRepository,
    SQLiteBudgetPlannerRepository,
    SQLiteCategoryRepository,
    SQLiteIncomeRepository,
    SQLiteReconciliationRepository,
    SQLiteReimbursementRepository,
    SQLiteSettingsRepository,
    SQLiteTransactionRepository,
    SQLiteTransferRepository,
    SQLiteWealthRepository,
)
from services.budget_engine import (
    build_allocation_presets,
    build_kpi_report,
    calculate_category_breakdown,
    calculate_daily_summaries,
    calculate_forecast,
    calculate_monthly_summary,
    calculate_projection_insights,
    calculate_weekly_summaries,
)
from services.reward_engine import evaluate_reward
from services.wealth_engine import (
    compute_asset_composition,
    compute_cash_flow_report,
    compute_net_worth_breakdown,
    compute_snapshot_growth_series,
    evaluate_financial_checkup,
    evaluate_financial_goals,
)
from utils.date_utils import get_days_in_month, get_month_date_range, resolve_elapsed_days, shift_year_month
from utils.formatting import (
    format_month_year,
    parse_nominal_decimal,
    sum_money,
    to_money_decimal,
    to_money_number,
)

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
        planner_repo: BudgetPlannerRepository | None = None,
        reimbursement_repo: ReimbursementRepository | None = None,
        wealth_repo: WealthRepository | None = None,
    ) -> None:
        self.period_repo = period_repo
        self.category_repo = category_repo
        self.transaction_repo = transaction_repo
        self.settings_repo = settings_repo
        self.account_repo = account_repo
        self.income_repo = income_repo
        self.transfer_repo = transfer_repo
        self.reconciliation_repo = reconciliation_repo
        self.planner_repo = planner_repo
        self.reimbursement_repo = reimbursement_repo
        self.wealth_repo = wealth_repo

    @classmethod
    def from_sqlite(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Composition root untuk merakit service dengan implementasi SQLite lengkap."""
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
            planner_repo=SQLiteBudgetPlannerRepository(cm),
            reimbursement_repo=SQLiteReimbursementRepository(cm),
            wealth_repo=SQLiteWealthRepository(cm),
        )

    @classmethod
    def from_database_url(cls, database_url: str) -> BudgetControlService:
        """Composition root untuk backend PostgreSQL / Supabase menggunakan `DATABASE_URL`."""
        from repositories.postgres_repositories import (
            PostgresAccountRepository,
            PostgresBudgetPeriodRepository,
            PostgresBudgetPlannerRepository,
            PostgresCategoryRepository,
            PostgresConnectionManager,
            PostgresIncomeRepository,
            PostgresReconciliationRepository,
            PostgresReimbursementRepository,
            PostgresSettingsRepository,
            PostgresTransactionRepository,
            PostgresTransferRepository,
            PostgresWealthRepository,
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
            planner_repo=PostgresBudgetPlannerRepository(cm),
            reimbursement_repo=PostgresReimbursementRepository(cm),
            wealth_repo=PostgresWealthRepository(cm),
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

    @staticmethod
    def _parse_money(raw: str | None, fallback: MoneyAmount) -> MoneyAmount:
        if raw is None or not raw.strip():
            return to_money_number(fallback)
        try:
            parsed = parse_nominal_decimal(
                raw,
                allow_zero=True,
                allow_negative=True,
                round_extra_decimals=True,
            )
            return to_money_number(parsed)
        except ValueError:
            return to_money_number(fallback)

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

        max_rew = self._parse_money(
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
        default_monthly_budget: MoneyAmount,
        default_daily_budget: MoneyAmount,
        default_savings_percentage: int,
        default_reward_percentage: int,
        default_next_month_buffer_percentage: int,
        default_maximum_reward: MoneyAmount,
        reward_min_adherence_pct: float,
        default_rollover_release_percentage: int = 100,
        default_max_daily_rollover_cap: MoneyAmount = 0,
        default_protected_savings_buffer: MoneyAmount = 0,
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
        raw_cap = self._parse_money(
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
            self._parse_money(
                smap.get("default_protected_savings_buffer"),
                DEFAULT_BUDGET_CONFIG.protected_savings_buffer,
            ),
        )
        default_period = BudgetPeriod(
            id=None,
            year=year,
            month=month,
            monthly_budget=self._parse_money(
                smap.get("default_monthly_budget"), DEFAULT_BUDGET_CONFIG.monthly_budget
            ),
            default_daily_budget=self._parse_money(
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
        funding_mode: str = "manual",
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
        clean_mode = validate_funding_mode(funding_mode)
        self._assert_period_is_open(
            int(validated["year"]), int(validated["month"]), "mengubah pengaturan budget periode"
        )
        period = BudgetPeriod(id=None, funding_mode=clean_mode, **validated)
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
        total_net_worth = sum_money(a.current_balance for a in accounts)
        liquid_balance = sum_money(
            a.current_balance for a in accounts if a.account_type in ("bank", "ewallet", "cash")
        )
        savings_balance = sum_money(
            a.current_balance for a in accounts if a.account_type == "savings"
        )
        reward_wallet_balance = sum_money(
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
        amount: MoneyAmount,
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
        amount: MoneyAmount,
        fee_amount: MoneyAmount = 0,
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
        actual_balance: MoneyAmount,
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
        system_bal = to_money_number(refreshed.current_balance)
        actual_bal = to_money_number(validated["actual_balance"])
        discrepancy = to_money_number(to_money_decimal(actual_bal) - to_money_decimal(system_bal))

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
            total_cash_inflow = sum_money(inc.amount for inc in incomes)
        elif period_status == "current":
            total_cash_inflow = sum_money(inc.amount for inc in incomes if inc.entry_date <= ref_date)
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

    def get_projection_insights(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        snapshot: DashboardSnapshot | None = None,
    ) -> ProjectionInsights:
        """Menghitung analitik proyeksi otomatis bulan berjalan (jatah adaptif, burn rate, estimasi habis/surplus)."""
        ref_date = as_of_date or date.today()
        snap = snapshot or self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        return calculate_projection_insights(
            snap.budget_period,
            snap.daily_summaries,
            snap.monthly_summary,
            snap.forecast,
            ref_date,
        )

    # ------------------------------------------------------------------
    # Visual Budget Planner (Sumber Akun + Alokasi Kategori + Preset)
    # ------------------------------------------------------------------
    def _require_planner_repo(self) -> BudgetPlannerRepository:
        if self.planner_repo is None:
            raise RuntimeError("Repository Budget Planner belum dikonfigurasi pada BudgetControlService.")
        return self.planner_repo

    def list_budget_allocations(self, year: int, month: int) -> list[BudgetAllocation]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_allocations(year, month)

    def list_all_budget_allocations(self) -> list[BudgetAllocation]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_allocations()

    def list_budget_funding_sources(self, year: int, month: int) -> list[BudgetFundingSource]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_funding_sources(year, month)

    def list_all_budget_funding_sources(self) -> list[BudgetFundingSource]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_funding_sources()

    def get_budget_planner_state(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menyusun data lengkap Visual Budget Planner untuk periode (year, month)."""
        ref_date = as_of_date or date.today()
        period, period_exists = self.get_or_default_budget_period(year, month)
        days_in_month = get_days_in_month(year, month)
        categories = self.list_categories(active_only=True)
        accounts = self.list_accounts(active_only=True)

        saved_allocs = self.list_budget_allocations(year, month)
        saved_sources = self.list_budget_funding_sources(year, month)
        alloc_by_cat = {a.category_id: a for a in saved_allocs}
        source_by_acc = {s.account_id: s for s in saved_sources}

        # Realisasi pengeluaran kategori bulan aktif
        curr_txs = self.list_month_transactions(year, month, include_deleted=False)
        spent_by_cat: dict[int, Decimal] = {}
        for tx in curr_txs:
            if tx.deleted_at is None and not tx.is_reward and tx.category_id is not None:
                spent_by_cat[tx.category_id] = (
                    spent_by_cat.get(tx.category_id, Decimal("0.00"))
                    + to_money_decimal(tx.amount)
                )

        # Riwayat 3 bulan ke belakang (plus bulan aktif) untuk preset rekomendasi otomatis
        hist_start_y, hist_start_m = shift_year_month(year, month, -3)
        hist_start, _ = get_month_date_range(hist_start_y, hist_start_m)
        _, hist_end = get_month_date_range(year, month)
        hist_txs = self.transaction_repo.list_by_date_range(hist_start, hist_end, include_deleted=False)
        hist_totals: dict[int, MoneyAmount] = {}
        hist_totals_dec: dict[int, Decimal] = {}
        for tx in hist_txs:
            if tx.deleted_at is None and not tx.is_reward and tx.category_id is not None:
                hist_totals_dec[tx.category_id] = (
                    hist_totals_dec.get(tx.category_id, Decimal("0.00"))
                    + to_money_decimal(tx.amount)
                )
        for cid, dec_tot in hist_totals_dec.items():
            hist_totals[cid] = to_money_number(dec_tot)

        presets = build_allocation_presets(categories, hist_totals)

        monthly_target_d = to_money_decimal(period.monthly_budget)
        is_whole_target = monthly_target_d == monthly_target_d.to_integral_value()
        category_rows: list[dict[str, Any]] = []
        for cat in categories:
            if cat.id is None:
                continue
            al = alloc_by_cat.get(cat.id)
            pct = int(al.percentage) if al is not None else 0
            if al is not None and to_money_decimal(al.allocated_amount) > Decimal("0.00"):
                alloc_amt_d = to_money_decimal(al.allocated_amount)
            elif is_whole_target:
                alloc_amt_d = Decimal((int(monthly_target_d) * pct) // 100)
            else:
                alloc_amt_d = (monthly_target_d * Decimal(pct)) / Decimal(100)
            alloc_amt = to_money_number(alloc_amt_d)
            if is_whole_target and alloc_amt_d == alloc_amt_d.to_integral_value():
                daily_amt = to_money_number(int(alloc_amt_d) // max(1, days_in_month))
            else:
                daily_amt = to_money_number(alloc_amt_d / Decimal(max(1, days_in_month)))
            spent_d = spent_by_cat.get(cat.id, Decimal("0.00"))
            spent_amt = to_money_number(spent_d)
            category_rows.append(
                {
                    "category_id": int(cat.id),
                    "category_name": cat.name,
                    "percentage": pct,
                    "allocated_amount": alloc_amt,
                    "daily_amount": daily_amt,
                    "spent_amount": spent_amt,
                    "remaining_amount": to_money_number(to_money_decimal(alloc_amt) - spent_d),
                }
            )

        account_rows: list[dict[str, Any]] = []
        for acc in accounts:
            if acc.id is None:
                continue
            src = source_by_acc.get(acc.id)
            pct = int(src.percentage) if src is not None else 0
            bal_d = to_money_decimal(acc.current_balance)
            pos_bal_d = max(Decimal("0.00"), bal_d)
            if pos_bal_d == pos_bal_d.to_integral_value():
                drawn_d = Decimal((int(pos_bal_d) * pct) // 100)
            else:
                drawn_d = (pos_bal_d * Decimal(pct)) / Decimal(100)
            drawn = to_money_number(drawn_d)
            safe_rem = to_money_number(bal_d - to_money_decimal(drawn))
            account_rows.append(
                {
                    "account_id": int(acc.id),
                    "account_name": acc.name,
                    "account_type": acc.account_type,
                    "current_balance": to_money_number(bal_d),
                    "percentage": pct,
                    "drawn_amount": drawn,
                    "remaining_safe_balance": safe_rem,
                }
            )

        return {
            "year": year,
            "month": month,
            "days_in_month": days_in_month,
            "period": period,
            "period_exists": period_exists,
            "funding_mode": period.funding_mode if period_exists else "manual",
            "category_allocations": category_rows,
            "funding_sources": account_rows,
            "presets": presets,
            "total_allocated_pct": sum(r["percentage"] for r in category_rows),
            "reference_date": ref_date,
        }

    def save_budget_planner(
        self,
        *,
        year: int,
        month: int,
        funding_mode: str = "manual",
        monthly_budget: MoneyAmount | None = None,
        default_daily_budget: MoneyAmount | None = None,
        funding_sources: list[dict[str, int]] | None = None,
        category_allocations: list[dict[str, int]] | None = None,
        savings_percentage: int | None = None,
        reward_percentage: int | None = None,
        next_month_buffer_percentage: int | None = None,
        maximum_reward: MoneyAmount | None = None,
        rollover_release_percentage: int | None = None,
        max_daily_rollover_cap: MoneyAmount | None = _KEEP_EXISTING,
        protected_savings_buffer: MoneyAmount | None = None,
    ) -> dict[str, Any]:
        """Menyimpan pengaturan Visual Budget Planner (target bulanan, sumber akun, dan alokasi kategori)."""
        planner_repo = self._require_planner_repo()
        clean_mode = validate_funding_mode(funding_mode)
        self._assert_period_is_open(year, month, "mengubah pengaturan budget planner")

        existing_period, _ = self.get_or_default_budget_period(year, month)
        days_in_month = get_days_in_month(year, month)

        # Hitung sumber dana dari saldo akun bila mode == 'accounts'
        clean_sources: list[BudgetFundingSource] = []
        computed_from_accounts_d = Decimal("0.00")
        if funding_sources is not None:
            for item in funding_sources:
                acc_id = int(item["account_id"])
                pct = int(item.get("percentage", 0))
                if pct < 0 or pct > 100:
                    raise ValidationError("Persentase penarikan saldo akun harus antara 0% sampai 100%.")
                if pct == 0:
                    continue
                if self.account_repo is None:
                    raise ValidationError("Repository akun belum tersedia.")
                acc = self.account_repo.get_by_id(acc_id)
                if acc is None:
                    raise ValidationError(f"Akun ID {acc_id} tidak ditemukan.")
                pos_bal_d = max(Decimal("0.00"), to_money_decimal(acc.current_balance))
                if pos_bal_d == pos_bal_d.to_integral_value():
                    drawn = (int(pos_bal_d) * pct) // 100
                else:
                    drawn = to_money_number((pos_bal_d * Decimal(pct)) / Decimal(100))
                computed_from_accounts_d += to_money_decimal(drawn)
                clean_sources.append(
                    BudgetFundingSource(
                        id=None,
                        year=year,
                        month=month,
                        account_id=acc_id,
                        percentage=pct,
                        drawn_amount=drawn,
                    )
                )

        if clean_mode == "accounts":
            if computed_from_accounts_d <= Decimal("0.00"):
                if monthly_budget is not None and to_money_decimal(monthly_budget) > Decimal("0.00"):
                    resolved_monthly_d = to_money_decimal(monthly_budget)
                else:
                    raise ValidationError(
                        "Geser minimal satu slider akun dengan saldo positif agar total budget terbentuk (> Rp0)."
                    )
            else:
                resolved_monthly_d = computed_from_accounts_d
        else:
            resolved_monthly_d = (
                to_money_decimal(monthly_budget)
                if monthly_budget is not None
                else to_money_decimal(existing_period.monthly_budget)
            )
        resolved_monthly = to_money_number(resolved_monthly_d)
        is_whole_monthly = resolved_monthly_d == resolved_monthly_d.to_integral_value()

        if default_daily_budget is not None and to_money_decimal(default_daily_budget) > Decimal("0.00"):
            resolved_daily_d = to_money_decimal(default_daily_budget)
        elif is_whole_monthly:
            resolved_daily_d = Decimal(max(1, int(resolved_monthly_d) // max(1, days_in_month)))
        else:
            resolved_daily_d = max(Decimal("0.01"), to_money_decimal(resolved_monthly_d / Decimal(max(1, days_in_month))))
        if resolved_daily_d > resolved_monthly_d:
            resolved_daily_d = resolved_monthly_d
        resolved_daily = to_money_number(resolved_daily_d)

        resolved_cap = (
            existing_period.max_daily_rollover_cap
            if max_daily_rollover_cap is _KEEP_EXISTING
            else max_daily_rollover_cap
        )

        # Validasi alokasi kategori sebelum menyimpan
        clean_allocs: list[BudgetAllocation] | None = None
        if category_allocations is not None:
            clean_allocs = []
            total_pct = 0
            seen_cats: set[int] = set()
            for item in category_allocations:
                cat_id = int(item["category_id"])
                if cat_id in seen_cats:
                    continue
                seen_cats.add(cat_id)
                pct = int(item.get("percentage", 0))
                if pct < 0 or pct > 100:
                    raise ValidationError("Persentase alokasi kategori harus antara 0% sampai 100%.")
                if pct == 0:
                    continue
                cat = self.category_repo.get_by_id(cat_id)
                if cat is None:
                    raise ValidationError(f"Kategori ID {cat_id} tidak ditemukan.")
                total_pct += pct
                if is_whole_monthly:
                    alloc_amt = (int(resolved_monthly_d) * pct) // 100
                else:
                    alloc_amt = to_money_number((resolved_monthly_d * Decimal(pct)) / Decimal(100))
                clean_allocs.append(
                    BudgetAllocation(
                        id=None,
                        year=year,
                        month=month,
                        category_id=cat_id,
                        percentage=pct,
                        allocated_amount=alloc_amt,
                    )
                )
            if total_pct > 100:
                raise ValidationError(
                    f"Total alokasi kategori tidak boleh melebihi 100% (saat ini {total_pct}%)."
                )
            # Distribusikan sisa pembulatan ke kategori terbesar bila total tepat 100%
            if total_pct == 100 and clean_allocs:
                alloc_sum_d = sum(
                    (to_money_decimal(a.allocated_amount) for a in clean_allocs),
                    Decimal("0.00"),
                )
                diff_d = resolved_monthly_d - alloc_sum_d
                if diff_d > Decimal("0.00"):
                    largest = max(clean_allocs, key=lambda a: a.percentage)
                    largest.allocated_amount = to_money_number(
                        to_money_decimal(largest.allocated_amount) + diff_d
                    )

        saved_period = self.save_budget_period(
            year=year,
            month=month,
            monthly_budget=resolved_monthly,
            default_daily_budget=resolved_daily,
            savings_percentage=(
                int(savings_percentage)
                if savings_percentage is not None
                else int(existing_period.savings_percentage)
            ),
            reward_percentage=(
                int(reward_percentage)
                if reward_percentage is not None
                else int(existing_period.reward_percentage)
            ),
            next_month_buffer_percentage=(
                int(next_month_buffer_percentage)
                if next_month_buffer_percentage is not None
                else int(existing_period.next_month_buffer_percentage)
            ),
            maximum_reward=(
                to_money_number(maximum_reward)
                if maximum_reward is not None
                else to_money_number(existing_period.maximum_reward)
            ),
            rollover_release_percentage=(
                int(rollover_release_percentage)
                if rollover_release_percentage is not None
                else int(existing_period.rollover_release_percentage)
            ),
            max_daily_rollover_cap=resolved_cap,
            protected_savings_buffer=(
                to_money_number(protected_savings_buffer)
                if protected_savings_buffer is not None
                else to_money_number(existing_period.protected_savings_buffer)
            ),
            funding_mode=clean_mode,
        )

        if clean_mode == "accounts":
            planner_repo.replace_funding_sources(year, month, clean_sources)
        elif funding_sources is not None:
            planner_repo.replace_funding_sources(year, month, [])

        if clean_allocs is not None:
            planner_repo.replace_allocations(year, month, clean_allocs)

        return self.get_budget_planner_state(year, month)

    # ------------------------------------------------------------------
    # Talangan, Reimburse & Split Bill (Akuntansi Bersih 2 Arah)
    # ------------------------------------------------------------------
    def _require_reimbursement_repo(self) -> ReimbursementRepository:
        if self.reimbursement_repo is None:
            raise RuntimeError("Repository Talangan belum dikonfigurasi pada BudgetControlService.")
        return self.reimbursement_repo

    def list_reimbursements(
        self,
        *,
        status: str | None = None,
        direction: str | None = None,
        include_deleted: bool = False,
    ) -> list[ReimbursementEntry]:
        if self.reimbursement_repo is None:
            return []
        return self.reimbursement_repo.list_all(
            status=status,
            direction=direction,
            include_deleted=include_deleted,
        )

    def get_reimbursement(self, reimb_id: int) -> ReimbursementEntry | None:
        if self.reimbursement_repo is None:
            return None
        return self.reimbursement_repo.get_by_id(reimb_id)

    def _resolve_default_expense_category_id(self) -> int:
        for preferred in ("Makanan & Minuman", "Lainnya"):
            cat = self.category_repo.get_by_name(preferred)
            if cat is not None and cat.id is not None and cat.is_active:
                return int(cat.id)
        active = self.category_repo.list_all(active_only=True)
        if active and active[0].id is not None:
            return int(active[0].id)
        created = self.category_repo.create("Lainnya", transaction_type="expense")
        assert created.id is not None
        return int(created.id)

    def create_reimbursement(
        self,
        *,
        direction: str,
        transaction_date: date | str,
        counterparty: str,
        description: str = "",
        category_id: int | None = None,
        total_amount: int,
        personal_share: int = 0,
        reimbursable_amount: int | None = None,
        split_count: int = 1,
        account_id: int | None = None,
        status: str = "open",
        settlement_account_id: int | None = None,
        settlement_date: date | str | None = None,
    ) -> ReimbursementEntry:
        """Mencatat transaksi talangan / reimburse / split bill dengan akuntansi bersih 2 arah.

        - Saya Talangin ('receivable'): saldo `account_id` turun sesuai `total_amount`
          (`personal_share` lewat `transactions` + `reimbursable_amount` lewat `reimbursements`),
          sedangkan budget harian hanya terpotong sebesar `personal_share` (Rp0 jika murni talangan).
        - Ditalangin Teman ('payable'): budget harian terpotong sebesar `personal_share`
          (dengan `account_id = NULL` pada `transactions`), saldo rekening belum berubah sampai dilunasi.
        """
        reimb_repo = self._require_reimbursement_repo()
        validated = validate_reimbursement_input(
            direction=direction,
            transaction_date=transaction_date,
            counterparty=counterparty,
            description=description,
            category_id=category_id,
            total_amount=total_amount,
            personal_share=personal_share,
            reimbursable_amount=reimbursable_amount,
            split_count=split_count,
            account_id=account_id,
        )
        tx_date: date = validated["transaction_date"]
        if validated["personal_share"] > 0:
            self._assert_period_is_open(
                tx_date.year, tx_date.month, "mencatat porsi pribadi transaksi split bill"
            )

        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["direction"] == "receivable" and validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                raise ValidationError("Akun sumber dana tidak ditemukan atau tidak aktif.")

        linked_tx_id: int | None = None
        if validated["personal_share"] > 0:
            tx_cat_id = validated["category_id"] or self._resolve_default_expense_category_id()
            base_desc = validated["description"] or f"Split bill ({validated['counterparty']})"
            tx_desc = f"[Porsi Split] {base_desc}"[:200]
            linked_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tx_date,
                    transaction_type="expense",
                    amount=validated["personal_share"],
                    category_id=tx_cat_id,
                    description=tx_desc,
                    is_reward=False,
                    is_complete=True,
                    account_id=validated["account_id"] if validated["direction"] == "receivable" else None,
                )
            )
            linked_tx_id = linked_tx.id

        clean_status = "settled" if status == "settled" and settlement_account_id is not None else "open"
        clean_settle_dt = (
            validate_reimbursement_input.__globals__["validate_date_value"](settlement_date, "Tanggal pelunasan")
            if (clean_status == "settled" and settlement_date is not None)
            else (tx_date if clean_status == "settled" else None)
        )
        if clean_status == "settled" and settlement_account_id is not None:
            if self.account_repo is None or self.account_repo.get_by_id(settlement_account_id) is None:
                raise ValidationError("Akun pelunasan tidak ditemukan.")

        entry = ReimbursementEntry(
            id=None,
            direction=validated["direction"],
            transaction_date=tx_date,
            counterparty=validated["counterparty"],
            description=validated["description"],
            category_id=validated["category_id"],
            total_amount=validated["total_amount"],
            personal_share=validated["personal_share"],
            reimbursable_amount=validated["reimbursable_amount"],
            split_count=validated["split_count"],
            account_id=validated["account_id"],
            linked_transaction_id=linked_tx_id,
            status=clean_status,
            settlement_account_id=settlement_account_id if clean_status == "settled" else None,
            settlement_date=clean_settle_dt,
            settled_at=datetime.now(timezone.utc) if clean_status == "settled" else None,
        )
        created = reimb_repo.create(entry)
        self._recalculate_accounts(created.account_id, created.settlement_account_id)
        return created

    def update_reimbursement(
        self,
        reimb_id: int,
        *,
        direction: str,
        transaction_date: date | str,
        counterparty: str,
        description: str = "",
        category_id: int | None = None,
        total_amount: int,
        personal_share: int = 0,
        reimbursable_amount: int | None = None,
        split_count: int = 1,
        account_id: int | None = None,
    ) -> ReimbursementEntry:
        """Memperbarui catatan talangan/split bill beserta transaksi porsi pribadi dan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")

        validated = validate_reimbursement_input(
            direction=direction,
            transaction_date=transaction_date,
            counterparty=counterparty,
            description=description,
            category_id=category_id,
            total_amount=total_amount,
            personal_share=personal_share,
            reimbursable_amount=reimbursable_amount,
            split_count=split_count,
            account_id=account_id,
        )
        tx_date: date = validated["transaction_date"]
        if validated["personal_share"] > 0 or existing.linked_transaction_id is not None:
            self._assert_period_is_open(tx_date.year, tx_date.month, "mengubah transaksi split bill")

        linked_tx_id = existing.linked_transaction_id
        tx_account_id = validated["account_id"] if validated["direction"] == "receivable" else None

        if validated["personal_share"] > 0:
            tx_cat_id = validated["category_id"] or self._resolve_default_expense_category_id()
            base_desc = validated["description"] or f"Split bill ({validated['counterparty']})"
            tx_desc = f"[Porsi Split] {base_desc}"[:200]
            if linked_tx_id is not None and self.transaction_repo.get_by_id(linked_tx_id) is not None:
                self.transaction_repo.update(
                    Transaction(
                        id=linked_tx_id,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=validated["personal_share"],
                        category_id=tx_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=tx_account_id,
                    )
                )
            else:
                new_tx = self.transaction_repo.create(
                    Transaction(
                        id=None,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=validated["personal_share"],
                        category_id=tx_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=tx_account_id,
                    )
                )
                linked_tx_id = new_tx.id
        elif linked_tx_id is not None:
            self.transaction_repo.soft_delete(linked_tx_id)
            linked_tx_id = None

        updated = reimb_repo.update(
            ReimbursementEntry(
                id=reimb_id,
                direction=validated["direction"],
                transaction_date=tx_date,
                counterparty=validated["counterparty"],
                description=validated["description"],
                category_id=validated["category_id"],
                total_amount=validated["total_amount"],
                personal_share=validated["personal_share"],
                reimbursable_amount=validated["reimbursable_amount"],
                split_count=validated["split_count"],
                account_id=validated["account_id"],
                linked_transaction_id=linked_tx_id,
                status=existing.status,
                settlement_account_id=existing.settlement_account_id,
                settlement_date=existing.settlement_date,
                settled_at=existing.settled_at,
            )
        )
        self._recalculate_accounts(
            existing.account_id,
            existing.settlement_account_id,
            updated.account_id,
            updated.settlement_account_id,
        )
        return updated

    def settle_reimbursement(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int,
        settlement_date: date | str | None = None,
    ) -> ReimbursementEntry:
        """Pelunasan 1 klik: memperbarui saldo akun tanpa dihitung sebagai pemasukan/gaji baru."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan talangan ini sudah berstatus Lunas.")

        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(settlement_account_id)
        if acc is None or not acc.is_active:
            raise ValidationError("Akun penerima/pembayar pelunasan tidak ditemukan atau tidak aktif.")

        clean_date = (
            validate_reimbursement_input.__globals__["validate_date_value"](settlement_date, "Tanggal pelunasan")
            if settlement_date is not None
            else date.today()
        )
        settled = reimb_repo.mark_settled(
            reimb_id,
            settlement_account_id=settlement_account_id,
            settlement_date=clean_date,
            settled_at=datetime.now(timezone.utc),
        )
        self._recalculate_accounts(existing.account_id, settled.settlement_account_id)
        return settled

    def unsettle_reimbursement(self, reimb_id: int) -> ReimbursementEntry:
        """Mengembalikan talangan yang sudah Lunas ke Belum Lunas dan memulihkan saldo akun pelunasan."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")
        old_settle_acc = existing.settlement_account_id
        reopened = reimb_repo.mark_open(reimb_id)
        self._recalculate_accounts(existing.account_id, old_settle_acc)
        return reopened

    def delete_reimbursement(self, reimb_id: int) -> bool:
        """Menghapus catatan talangan beserta transaksi porsi pribadinya dan memulihkan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            return False
        if existing.linked_transaction_id is not None:
            linked = self.transaction_repo.get_by_id(existing.linked_transaction_id)
            if linked is not None:
                self._assert_period_is_open(
                    linked.transaction_date.year,
                    linked.transaction_date.month,
                    "menghapus transaksi split bill",
                )
                self.transaction_repo.soft_delete(existing.linked_transaction_id)
        deleted = reimb_repo.soft_delete(reimb_id)
        if deleted:
            self._recalculate_accounts(existing.account_id, existing.settlement_account_id)
        return deleted

    # ------------------------------------------------------------------
    # Mode Kekayaan: Aset, Utang, Snapshot Net Worth & Financial Checkup
    # ------------------------------------------------------------------
    def _require_wealth_repo(self) -> WealthRepository:
        if self.wealth_repo is None:
            raise RuntimeError("Repository Kekayaan belum dikonfigurasi pada BudgetControlService.")
        return self.wealth_repo

    def list_wealth_assets(self, *, asset_group: str | None = None) -> list[WealthAsset]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_assets(asset_group=asset_group)

    def create_wealth_asset(
        self,
        *,
        asset_group: str,
        category: str,
        name: str,
        current_value: MoneyAmount,
        acquisition_value: MoneyAmount = 0,
        updated_date: date | str | None = None,
        notes: str = "",
    ) -> WealthAsset:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_asset_input(
            asset_group=asset_group,
            category=category,
            name=name,
            current_value=current_value,
            acquisition_value=acquisition_value,
            updated_date=updated_date,
            notes=notes,
        )
        return wealth_repo.create_asset(WealthAsset(id=None, **validated))

    def update_wealth_asset(
        self,
        asset_id: int,
        *,
        asset_group: str,
        category: str,
        name: str,
        current_value: MoneyAmount,
        acquisition_value: MoneyAmount = 0,
        updated_date: date | str | None = None,
        notes: str = "",
    ) -> WealthAsset:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_asset_input(
            asset_group=asset_group,
            category=category,
            name=name,
            current_value=current_value,
            acquisition_value=acquisition_value,
            updated_date=updated_date,
            notes=notes,
        )
        return wealth_repo.update_asset(WealthAsset(id=asset_id, **validated))

    def delete_wealth_asset(self, asset_id: int) -> bool:
        return self._require_wealth_repo().delete_asset(asset_id)

    def list_wealth_liabilities(self, *, liability_group: str | None = None) -> list[WealthLiability]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_liabilities(liability_group=liability_group)

    def create_wealth_liability(
        self,
        *,
        liability_group: str,
        category: str,
        name: str,
        remaining_amount: MoneyAmount,
        monthly_installment: MoneyAmount = 0,
        due_date: date | str | None = None,
        notes: str = "",
    ) -> WealthLiability:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_liability_input(
            liability_group=liability_group,
            category=category,
            name=name,
            remaining_amount=remaining_amount,
            monthly_installment=monthly_installment,
            due_date=due_date,
            notes=notes,
        )
        return wealth_repo.create_liability(WealthLiability(id=None, **validated))

    def update_wealth_liability(
        self,
        liability_id: int,
        *,
        liability_group: str,
        category: str,
        name: str,
        remaining_amount: MoneyAmount,
        monthly_installment: MoneyAmount = 0,
        due_date: date | str | None = None,
        notes: str = "",
    ) -> WealthLiability:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_liability_input(
            liability_group=liability_group,
            category=category,
            name=name,
            remaining_amount=remaining_amount,
            monthly_installment=monthly_installment,
            due_date=due_date,
            notes=notes,
        )
        return wealth_repo.update_liability(WealthLiability(id=liability_id, **validated))

    def delete_wealth_liability(self, liability_id: int) -> bool:
        return self._require_wealth_repo().delete_liability(liability_id)

    def list_net_worth_snapshots(self) -> list[NetWorthSnapshot]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_snapshots()

    def save_net_worth_snapshot(
        self,
        *,
        year: int,
        month: int,
        snapshot_date: date | str,
        cash_assets: MoneyAmount,
        investment_assets: MoneyAmount,
        fixed_assets: MoneyAmount,
        short_term_liabilities: MoneyAmount,
        long_term_liabilities: MoneyAmount,
        notes: str = "",
    ) -> NetWorthSnapshot:
        wealth_repo = self._require_wealth_repo()
        validated = validate_net_worth_snapshot_input(
            year=year,
            month=month,
            snapshot_date=snapshot_date,
            cash_assets=cash_assets,
            investment_assets=investment_assets,
            fixed_assets=fixed_assets,
            short_term_liabilities=short_term_liabilities,
            long_term_liabilities=long_term_liabilities,
            notes=notes,
        )
        return wealth_repo.upsert_snapshot(NetWorthSnapshot(id=None, **validated))

    def capture_net_worth_snapshot(
        self,
        year: int,
        month: int,
        *,
        snapshot_date: date | None = None,
        notes: str = "",
    ) -> NetWorthSnapshot:
        """Menangkap kondisi Net Worth saat ini dan menyimpannya sebagai snapshot bulan (year, month)."""
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
        )
        snap_dt = snapshot_date or date.today()
        return self.save_net_worth_snapshot(
            year=year,
            month=month,
            snapshot_date=snap_dt,
            cash_assets=nw["cash_assets"],
            investment_assets=nw["investment_assets"],
            fixed_assets=nw["fixed_assets"],
            short_term_liabilities=nw["short_term_liabilities"],
            long_term_liabilities=nw["long_term_liabilities"],
            notes=notes or f"Snapshot otomatis {format_month_year(year, month)}",
        )

    def delete_net_worth_snapshot(self, year: int, month: int) -> bool:
        return self._require_wealth_repo().delete_snapshot(year, month)

    # ------------------------------------------------------------------
    # Target Finansial (Financial Goals)
    # ------------------------------------------------------------------
    def list_financial_goals(self) -> list[FinancialGoal]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_goals()

    def get_financial_goal(self, goal_id: int) -> FinancialGoal | None:
        if self.wealth_repo is None:
            return None
        return self.wealth_repo.get_goal(goal_id)

    def create_financial_goal(
        self,
        *,
        name: str,
        category: str = "Tabungan Khusus",
        target_amount: MoneyAmount,
        current_amount: MoneyAmount = 0,
        monthly_contribution: MoneyAmount = 0,
        target_date: date | str | None = None,
        notes: str = "",
    ) -> FinancialGoal:
        wealth_repo = self._require_wealth_repo()
        validated = validate_financial_goal_input(
            name=name,
            category=category,
            target_amount=target_amount,
            current_amount=current_amount,
            monthly_contribution=monthly_contribution,
            target_date=target_date,
            notes=notes,
        )
        return wealth_repo.create_goal(FinancialGoal(id=None, **validated))

    def update_financial_goal(
        self,
        goal_id: int,
        *,
        name: str,
        category: str = "Tabungan Khusus",
        target_amount: MoneyAmount,
        current_amount: MoneyAmount = 0,
        monthly_contribution: MoneyAmount = 0,
        target_date: date | str | None = None,
        notes: str = "",
    ) -> FinancialGoal:
        wealth_repo = self._require_wealth_repo()
        validated = validate_financial_goal_input(
            name=name,
            category=category,
            target_amount=target_amount,
            current_amount=current_amount,
            monthly_contribution=monthly_contribution,
            target_date=target_date,
            notes=notes,
        )
        return wealth_repo.update_goal(FinancialGoal(id=goal_id, **validated))

    def delete_financial_goal(self, goal_id: int) -> bool:
        return self._require_wealth_repo().delete_goal(goal_id)

    def get_checkup_assumptions(self) -> dict[str, MoneyAmount | None]:
        """Membaca override asumsi Financial Checkup (Dana Darurat, Pendapatan, Tabungan/Investasi, Biaya Hidup)."""
        smap = self._get_settings_map()

        def _parse_opt(key: str) -> MoneyAmount | None:
            raw = smap.get(key, "").strip()
            if not raw:
                return None
            try:
                dec = parse_nominal_decimal(
                    raw,
                    allow_zero=True,
                    allow_negative=False,
                    round_extra_decimals=True,
                )
                return to_money_number(dec)
            except ValueError:
                return None

        return {
            "emergency_fund_override": _parse_opt("checkup_emergency_fund_override"),
            "monthly_income_override": _parse_opt("checkup_monthly_income_override"),
            "monthly_saving_override": _parse_opt("checkup_monthly_saving_override"),
            "monthly_expense_override": _parse_opt("checkup_monthly_expense_override"),
        }

    def save_checkup_assumptions(
        self,
        *,
        emergency_fund_override: MoneyAmount | None = None,
        monthly_income_override: MoneyAmount | None = None,
        monthly_saving_override: MoneyAmount | None = None,
        monthly_expense_override: MoneyAmount | None = None,
    ) -> dict[str, MoneyAmount | None]:
        """Menyimpan atau mengosongkan (None -> otomatis) override asumsi Financial Checkup."""
        fields = (
            ("checkup_emergency_fund_override", emergency_fund_override, "Override Dana Darurat untuk Financial Checkup."),
            ("checkup_monthly_income_override", monthly_income_override, "Override Pendapatan Bulanan untuk Financial Checkup."),
            ("checkup_monthly_saving_override", monthly_saving_override, "Override Setoran Investasi & Tabungan Bulanan."),
            ("checkup_monthly_expense_override", monthly_expense_override, "Override Biaya Hidup Bulanan untuk Financial Checkup."),
        )
        for key, raw_val, desc in fields:
            if raw_val is None:
                self.settings_repo.upsert(key, "", description=desc)
            else:
                clean = validate_rupiah_amount(raw_val, key, allow_zero=True)
                self.settings_repo.upsert(key, str(clean), description=desc)
        return self.get_checkup_assumptions()

    def get_wealth_overview(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menghitung seluruh data Mode Kekayaan: Net Worth, Komposisi Aset, Arus Kas, Progress Bulanan, Target Finansial, dan 6 Rasio Checkup."""
        ref_date = as_of_date or date.today()
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        snapshots = self.list_net_worth_snapshots()
        goals = self.list_financial_goals()

        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
        )
        asset_composition = compute_asset_composition(
            cash_assets=nw["cash_assets"],
            investment_assets=nw["investment_assets"],
            fixed_assets=nw["fixed_assets"],
            total_liabilities=nw["total_liabilities"],
        )
        growth_series = compute_snapshot_growth_series(snapshots)

        # Data arus kas bulan aktif untuk Laporan Arus Kas & 6 Rasio Financial Checkup
        saved_period = self.get_budget_period(year, month)
        period_exists = saved_period is not None
        dash_snap = self.get_dashboard_snapshot(year, month, as_of_date=ref_date)
        ms = dash_snap.monthly_summary

        # Hitung transfer menuju akun bertipe 'savings' di bulan aktif
        month_start, month_end = get_month_date_range(year, month)
        savings_acc_ids = {a.id for a in ledger.accounts if a.account_type == "savings" and a.id is not None}
        month_transfers = self.list_transfers(start_date=month_start, end_date=month_end)
        saving_transfers = sum_money(
            tr.amount for tr in month_transfers if tr.to_account_id in savings_acc_ids
        )

        # Basis pengeluaran bulanan untuk dana darurat: bila bulan sedang berjalan dan budget sudah diatur,
        # pakai max(actual_outflow, monthly_budget) agar awal bulan tidak membuat rasio dana darurat tampak semu tinggi.
        outflow_d = to_money_decimal(ms.total_cash_outflow)
        monthly_bgt_d = to_money_decimal(ms.monthly_budget)
        if ms.period_status == "current" and period_exists:
            expense_basis = to_money_number(max(outflow_d, monthly_bgt_d))
        elif outflow_d > Decimal("0.00"):
            expense_basis = to_money_number(outflow_d)
        elif period_exists:
            expense_basis = to_money_number(monthly_bgt_d)
        else:
            expense_basis = 0

        assumptions = self.get_checkup_assumptions()
        auto_emergency = sum_money((ledger.liquid_balance, ledger.savings_balance))
        auto_income = to_money_number(ms.total_cash_inflow)
        auto_living = to_money_number(outflow_d)

        checkup = evaluate_financial_checkup(
            auto_monthly_income=auto_income,
            auto_monthly_living_expense=auto_living,
            auto_monthly_expense_basis=expense_basis,
            auto_monthly_debt_payment=nw["monthly_installments_total"],
            auto_monthly_saving_transfer=saving_transfers,
            auto_emergency_fund_balance=auto_emergency,
            total_assets=nw["total_assets"],
            total_liabilities=nw["total_liabilities"],
            emergency_fund_override=assumptions["emergency_fund_override"],
            monthly_income_override=assumptions["monthly_income_override"],
            monthly_saving_override=assumptions["monthly_saving_override"],
            monthly_expense_override=assumptions["monthly_expense_override"],
        )

        explicit_saving = (
            assumptions["monthly_saving_override"]
            if assumptions["monthly_saving_override"] is not None
            else saving_transfers
        )
        cash_flow = compute_cash_flow_report(
            monthly_income=checkup.monthly_income,
            monthly_debt_payment=checkup.monthly_debt_payment,
            explicit_monthly_saving=explicit_saving,
            effective_monthly_saving=checkup.monthly_saving_investment,
            monthly_living_expense=checkup.monthly_living_expense,
            income_source_note=checkup.income_source_note,
            saving_source_note=checkup.saving_source_note,
        )
        evaluated_goals = evaluate_financial_goals(
            goals,
            avg_monthly_savings=checkup.monthly_saving_investment,
            reference_date=ref_date,
        )

        return {
            "year": year,
            "month": month,
            "reference_date": ref_date,
            "net_worth": nw,
            "asset_composition": asset_composition,
            "cash_flow": cash_flow,
            "goals": evaluated_goals,
            "raw_goals": goals,
            "ledger_summary": ledger,
            "assets": assets,
            "liabilities": liabilities,
            "open_receivables": [
                r for r in reimbs if r.status == "open" and r.direction == "receivable"
            ],
            "open_payables": [
                r for r in reimbs if r.status == "open" and r.direction == "payable"
            ],
            "snapshots": growth_series,
            "assumptions": assumptions,
            "auto_values": {
                "emergency_fund": auto_emergency,
                "monthly_income": auto_income,
                "monthly_saving_transfer": saving_transfers,
                "monthly_living_expense": auto_living,
                "monthly_expense_basis": expense_basis,
                "monthly_debt_payment": nw["monthly_installments_total"],
            },
            "checkup": checkup,
        }

