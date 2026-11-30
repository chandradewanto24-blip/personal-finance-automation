"""Layanan orkestrasi utama aplikasi Budget Control Phase 1.

Lapisan ini menjembatani UI (Streamlit) dan repository (SQLite/PostgreSQL),
menjalankan validasi input, membaca konfigurasi threshold terpusat, serta
menghitung seluruh metrik secara deterministik dari source transactions.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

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
    ApplicationSetting,
    BudgetPeriod,
    Category,
    DashboardSnapshot,
    Transaction,
)
from models.validators import (
    ValidationError,
    validate_allocation_percentages,
    validate_budget_period_input,
    validate_category_name,
    validate_rupiah_amount,
    validate_transaction_input,
)
from repositories.interfaces import (
    BudgetPeriodRepository,
    CategoryRepository,
    SettingsRepository,
    TransactionRepository,
)
from repositories.sqlite_repositories import (
    SQLiteBudgetPeriodRepository,
    SQLiteCategoryRepository,
    SQLiteSettingsRepository,
    SQLiteTransactionRepository,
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


class BudgetControlService:
    """Service utama yang tidak bergantung pada Streamlit maupun SQLite secara langsung."""

    def __init__(
        self,
        period_repo: BudgetPeriodRepository,
        category_repo: CategoryRepository,
        transaction_repo: TransactionRepository,
        settings_repo: SettingsRepository,
    ) -> None:
        self.period_repo = period_repo
        self.category_repo = category_repo
        self.transaction_repo = transaction_repo
        self.settings_repo = settings_repo

    @classmethod
    def from_sqlite(cls, db_path: str | Path | None = None) -> BudgetControlService:
        """Composition root untuk merakit service dengan implementasi SQLite Phase 1."""
        resolved_path = initialize_database(db_path, seed_defaults=True)
        cm = SQLiteConnectionManager(resolved_path)
        return cls(
            period_repo=SQLiteBudgetPeriodRepository(cm),
            category_repo=SQLiteCategoryRepository(cm),
            transaction_repo=SQLiteTransactionRepository(cm),
            settings_repo=SQLiteSettingsRepository(cm),
        )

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

        updates = {
            "default_monthly_budget": str(clean_monthly),
            "default_daily_budget": str(clean_daily),
            "default_savings_percentage": str(sav),
            "default_reward_percentage": str(rew),
            "default_next_month_buffer_percentage": str(buf),
            "default_maximum_reward": str(clean_max_reward),
            "reward_min_adherence_pct": str(min_adh_dec),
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
    ) -> BudgetPeriod:
        """Memvalidasi dan menyimpan (insert/update) konfigurasi budget bulanan."""
        validated = validate_budget_period_input(
            year=year,
            month=month,
            monthly_budget=monthly_budget,
            default_daily_budget=default_daily_budget,
            savings_percentage=savings_percentage,
            reward_percentage=reward_percentage,
            next_month_buffer_percentage=next_month_buffer_percentage,
            maximum_reward=maximum_reward,
        )
        self._assert_period_is_open(
            validated["year"], validated["month"], "mengubah pengaturan budget periode"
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
    ) -> Transaction:
        """Memvalidasi dan mencatat transaksi pengeluaran baru."""
        validated = validate_transaction_input(
            transaction_date=transaction_date,
            amount=amount,
            category_id=category_id,
            description=description,
            is_reward=is_reward,
            is_complete=is_complete,
            transaction_type="expense",
            require_category=require_category,
        )
        tx_date: date = validated["transaction_date"]
        self._assert_period_is_open(
            tx_date.year, tx_date.month, "menambahkan transaksi baru"
        )
        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        tx = Transaction(id=None, **validated)
        return self.transaction_repo.create(tx)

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
    ) -> Transaction:
        """Memperbarui transaksi pengeluaran aktif.

        Perubahan pada transaksi masa lalu otomatis memicu perhitungan ulang
        deterministik untuk seluruh hari setelah tanggal transaksi tersebut.
        """
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "mengubah transaksi",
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

        updated = Transaction(id=transaction_id, **validated)
        return self.transaction_repo.update(updated)

    def soft_delete_transaction(self, transaction_id: int) -> bool:
        """Menghapus transaksi secara lembut (`deleted_at`) sehingga keluar dari perhitungan."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "menghapus transaksi",
        )
        return self.transaction_repo.soft_delete(transaction_id)

    def restore_transaction(self, transaction_id: int) -> bool:
        """Memulihkan transaksi yang sebelumnya di-soft-delete."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=True)
        if existing is None or existing.deleted_at is None:
            return False
        self._assert_period_is_open(
            existing.transaction_date.year,
            existing.transaction_date.month,
            "memulihkan transaksi",
        )
        return self.transaction_repo.restore(transaction_id)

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
    # Dashboard Snapshot & Deterministic Aggregation
    # ------------------------------------------------------------------
    def get_dashboard_snapshot(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> DashboardSnapshot:
        """Menghitung snapshot lengkap satu bulan secara deterministik dari source transactions."""
        ref_date = as_of_date or date.today()
        period, _ = self.get_or_default_budget_period(year, month)
        transactions = self.list_month_transactions(year, month, include_deleted=False)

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
        _, period_status = resolve_elapsed_days(year, month, ref_date)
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
        )
