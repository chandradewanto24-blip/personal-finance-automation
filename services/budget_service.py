"""Layanan orkestrasi utama aplikasi Catatan Keuangan (Budget Harian & Mode Kekayaan).

Lapisan ini menjembatani UI/API dan repository (SQLite/PostgreSQL),
menjalankan validasi input, membaca konfigurasi threshold terpusat, mengelola
multi-account personal ledger, Pos Terkunci, Split Bill, Utang/Piutang,
serta menghitung seluruh metrik secara deterministik.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from config.settings import (
    ADHERENCE_THRESHOLDS,
    DEFAULT_BUDGET_CONFIG,
    LOCKED_POCKET_TYPE_LABELS,
    PACING_THRESHOLDS,
    REWARD_POLICY,
    AdherenceThresholds,
    PacingThresholds,
    RewardPolicyConfig,
    get_gemini_model,
)
from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database
from models.domain import (
    Account,
    AccountAutomationLog,
    AccountTransfer,
    ApplicationSetting,
    BalanceReconciliation,
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    CategoryKeyword,
    DailyBudgetOverride,
    DashboardSnapshot,
    FinancialGoal,
    FinancialGoalContribution,
    IncomeEntry,
    LedgerSummary,
    LockedPocket,
    MoneyAmount,
    NetWorthSnapshot,
    PersonProfile,
    ProjectionInsights,
    RecurringOccurrence,
    RecurringTransaction,
    ReimbursementEntry,
    ReimbursementPayment,
    RewardDisbursementResult,
    SplitBill,
    SplitBillItem,
    Transaction,
    WealthAsset,
    WealthAssetMovement,
    WealthCustomCategory,
    WealthLiability,
)
from models.validators import (
    ValidationError,
    validate_account_automation_rules,
    validate_account_input,
    validate_allocation_percentages,
    validate_budget_period_input,
    validate_category_budget_scope,
    validate_category_name,
    validate_date_value,
    validate_description,
    validate_financial_goal_input,
    validate_funding_mode,
    validate_income_input,
    validate_locked_pocket_input,
    validate_net_worth_snapshot_input,
    validate_person_profile_input,
    validate_reconciliation_input,
    validate_recurring_transaction_input,
    validate_reimbursement_input,
    validate_reimbursement_payment_input,
    validate_rupiah_amount,
    validate_transaction_input,
    validate_transfer_input,
    validate_wealth_asset_input,
    validate_wealth_custom_category_input,
    validate_wealth_liability_input,
)
from repositories.interfaces import (
    AccountAutomationRepository,
    AccountRepository,
    BudgetPeriodRepository,
    BudgetPlannerRepository,
    CategoryKeywordRepository,
    CategoryRepository,
    IncomeRepository,
    LockedPocketRepository,
    PersonProfileRepository,
    ReconciliationRepository,
    RecurringTransactionRepository,
    ReimbursementRepository,
    SettingsRepository,
    SplitBillRepository,
    TransactionRepository,
    TransferRepository,
    WealthRepository,
)
from repositories.sqlite_repositories import (
    SQLiteAccountAutomationRepository,
    SQLiteAccountRepository,
    SQLiteBudgetPeriodRepository,
    SQLiteBudgetPlannerRepository,
    SQLiteCategoryKeywordRepository,
    SQLiteCategoryRepository,
    SQLiteIncomeRepository,
    SQLiteLockedPocketRepository,
    SQLitePersonProfileRepository,
    SQLiteReconciliationRepository,
    SQLiteRecurringTransactionRepository,
    SQLiteReimbursementRepository,
    SQLiteSettingsRepository,
    SQLiteSplitBillRepository,
    SQLiteTransactionRepository,
    SQLiteTransferRepository,
    SQLiteWealthRepository,
)
from services.account_automation import (
    estimate_daily_interest_summary,
    process_account_automation,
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
    resolve_dynamic_daily_budget_plan,
)
from services.person_ledger import (
    build_person_ledger,
    clean_person_label,
    format_neat_person_name,
    normalize_person_key,
    reimbursement_remaining_decimal,
    resolve_person_identity,
)
from services.receipt_scanner import calculate_split_bill_shares
from services.reward_engine import evaluate_reward
from services.wealth_engine import (
    compute_asset_composition,
    compute_cash_flow_report,
    compute_net_worth_breakdown,
    compute_snapshot_growth_series,
    evaluate_financial_checkup,
    evaluate_financial_goals,
)
from utils.date_utils import (
    compute_default_cycle_end_date,
    get_days_in_month,
    get_month_date_range,
    get_month_dates,
    get_now_wib,
    get_period_dates,
    get_period_weeks,
    get_today_wib,
    resolve_active_days_count,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
    resolve_period_date_range,
    shift_year_month,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_period_range_full,
    format_period_range_short,
    format_rupiah,
    format_signed_rupiah,
    parse_nominal_decimal,
    sum_money,
    to_money_decimal,
    to_money_number,
)

_KEEP_EXISTING: Any = object()


class BudgetControlService:
    """Service utama yang mengorkestrasi logika bisnis, ledger, dan perhitungan deterministik."""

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
        locked_pocket_repo: LockedPocketRepository | None = None,
        split_bill_repo: SplitBillRepository | None = None,
        person_profile_repo: PersonProfileRepository | None = None,
        automation_repo: AccountAutomationRepository | None = None,
        recurring_repo: RecurringTransactionRepository | None = None,
        keyword_repo: CategoryKeywordRepository | None = None,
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
        self.locked_pocket_repo = locked_pocket_repo
        self.split_bill_repo = split_bill_repo
        self.person_profile_repo = person_profile_repo
        self.automation_repo = automation_repo
        self.recurring_repo = recurring_repo
        self.keyword_repo = keyword_repo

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
            locked_pocket_repo=SQLiteLockedPocketRepository(cm),
            split_bill_repo=SQLiteSplitBillRepository(cm),
            person_profile_repo=SQLitePersonProfileRepository(cm),
            automation_repo=SQLiteAccountAutomationRepository(cm),
            recurring_repo=SQLiteRecurringTransactionRepository(cm),
            keyword_repo=SQLiteCategoryKeywordRepository(cm),
        )

    @classmethod
    def from_database_url(cls, database_url: str) -> BudgetControlService:
        """Composition root untuk backend PostgreSQL / Supabase menggunakan `DATABASE_URL`."""
        from repositories.postgres_repositories import (
            PostgresAccountAutomationRepository,
            PostgresAccountRepository,
            PostgresBudgetPeriodRepository,
            PostgresBudgetPlannerRepository,
            PostgresCategoryKeywordRepository,
            PostgresCategoryRepository,
            PostgresConnectionManager,
            PostgresIncomeRepository,
            PostgresLockedPocketRepository,
            PostgresPersonProfileRepository,
            PostgresReconciliationRepository,
            PostgresRecurringTransactionRepository,
            PostgresReimbursementRepository,
            PostgresSettingsRepository,
            PostgresSplitBillRepository,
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
            locked_pocket_repo=PostgresLockedPocketRepository(cm),
            split_bill_repo=PostgresSplitBillRepository(cm),
            person_profile_repo=PostgresPersonProfileRepository(cm),
            automation_repo=PostgresAccountAutomationRepository(cm),
            recurring_repo=PostgresRecurringTransactionRepository(cm),
            keyword_repo=PostgresCategoryKeywordRepository(cm),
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

    def get_ai_model_override(self) -> str:
        """Membaca override model AI Gemini opsional yang disimpan pengguna."""
        smap = self._get_settings_map()
        return str(smap.get("gemini_model_override", "")).strip()

    def get_active_ai_model(self) -> str:
        """Mengembalikan nama model Gemini aktif (override -> env GEMINI_MODEL -> default)."""
        override = self.get_ai_model_override()
        return get_gemini_model(override or None)

    def set_ai_model_override(self, model_override: str | None) -> dict[str, str]:
        """Menyimpan atau mereset override model Gemini AI di pengaturan."""
        clean = str(model_override or "").strip()[:80]
        if any(ch in clean for ch in (" ", "\n", "\r", "\t")):
            raise ValidationError("Nama model AI tidak boleh mengandung spasi.")
        self.settings_repo.upsert(
            "gemini_model_override",
            clean,
            description="Override model Gemini AI opsional untuk Scan Struk & Split Bill.",
        )
        return {
            "model_override": clean,
            "active_model": self.get_active_ai_model(),
        }

    def get_wealth_integration_settings(self) -> dict[str, bool]:
        """Mengembalikan preferensi penggabungan Piutang & Utang aktif ke Mode Kekayaan."""
        smap = self._get_settings_map()

        def _parse_bool(key: str, default: bool = True) -> bool:
            raw = str(smap.get(key, "")).strip().lower()
            if not raw:
                return default
            return raw in ("1", "true", "ya", "yes", "on")

        return {
            "include_receivables": _parse_bool("wealth_include_receivables", True),
            "include_payables": _parse_bool("wealth_include_payables", True),
        }

    def save_wealth_integration_settings(
        self,
        *,
        include_receivables: bool,
        include_payables: bool,
    ) -> dict[str, bool]:
        """Menyimpan preferensi sinkronisasi Piutang & Utang aktif ke Mode Kekayaan."""
        self.settings_repo.upsert(
            "wealth_include_receivables",
            "true" if bool(include_receivables) else "false",
            description="Sertakan Piutang aktif dari Buku Utang & Piutang ke total Aset Mode Kekayaan.",
        )
        self.settings_repo.upsert(
            "wealth_include_payables",
            "true" if bool(include_payables) else "false",
            description="Gabungkan Utang aktif dari Buku Utang & Piutang ke total Kewajiban Mode Kekayaan.",
        )
        return self.get_wealth_integration_settings()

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

    def get_period_date_range(self, year: int, month: int) -> tuple[date, date]:
        """Mengembalikan rentang tanggal aktual (start, end) untuk slot periode (year, month)."""
        period = self.period_repo.get_by_year_month(year, month)
        if period is None:
            return get_month_date_range(year, month)
        return resolve_period_date_range(
            year, month, period.effective_start_date, period.effective_end_date
        )

    def find_period_for_date(self, target_date: date) -> BudgetPeriod | None:
        """Mencari periode tersimpan yang rentang tanggal aktualnya memuat target_date."""
        matches: list[BudgetPeriod] = []
        for p in self.period_repo.list_all():
            start, end = resolve_period_date_range(
                p.year, p.month, p.effective_start_date, p.effective_end_date
            )
            if start <= target_date <= end:
                matches.append(p)
        if not matches:
            return None
        matches.sort(key=lambda p: (not p.period_closed, p.year, p.month), reverse=True)
        return matches[0]

    def _assert_period_is_open(self, year: int, month: int, action_label: str) -> None:
        """Menolak mutasi data apabila periode bulan terkait berstatus sudah ditutup."""
        period = self.period_repo.get_by_year_month(year, month)
        if period is not None and period.period_closed:
            p_start, p_end = resolve_period_date_range(
                period.year, period.month, period.effective_start_date, period.effective_end_date
            )
            raise ValidationError(
                f"Periode {format_period_range_short(p_start, p_end)} "
                f"sudah ditutup dan dikonfirmasi. Buka kembali periode terlebih dahulu sebelum {action_label}."
            )

    def _assert_date_period_is_open(self, target_date: date, action_label: str) -> None:
        """Menolak mutasi apabila periode yang memuat target_date berstatus sudah ditutup."""
        period = self.find_period_for_date(target_date)
        if period is not None:
            if period.period_closed:
                p_start, p_end = resolve_period_date_range(
                    period.year, period.month, period.effective_start_date, period.effective_end_date
                )
                raise ValidationError(
                    f"Periode {format_period_range_short(p_start, p_end)} "
                    f"sudah ditutup dan dikonfirmasi. Buka kembali periode terlebih dahulu sebelum {action_label}."
                )
            return
        self._assert_period_is_open(target_date.year, target_date.month, action_label)

    def _assert_no_period_overlap(
        self,
        year: int,
        month: int,
        start_date: date,
        end_date: date,
    ) -> None:
        """Menolak rentang tanggal yang beririsan dengan periode tersimpan lainnya."""
        for other in self.period_repo.list_all():
            if other.year == year and other.month == month:
                continue
            other_start, other_end = resolve_period_date_range(
                other.year,
                other.month,
                other.effective_start_date,
                other.effective_end_date,
            )
            if start_date <= other_end and end_date >= other_start:
                other_label = format_period_range_full(other_start, other_end)
                raise ValidationError(
                    f"Rentang tanggal {start_date.isoformat()} - {end_date.isoformat()} "
                    f"bertumpuk dengan periode {other_label} ({other_start.isoformat()} - {other_end.isoformat()}). "
                    "Geser tanggal mulai atau akhir agar tidak tumpang tindih."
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
        effective_start_date: date | str | None = _KEEP_EXISTING,
        effective_end_date: date | str | None = _KEEP_EXISTING,
        skip_overlap_check: bool = False,
    ) -> BudgetPeriod:
        """Memvalidasi dan menyimpan (insert/update) konfigurasi budget periode & rentang tanggal."""
        existing = self.period_repo.get_by_year_month(year, month)
        resolved_effective_start: date | str | None
        if effective_start_date is _KEEP_EXISTING:
            resolved_effective_start = existing.effective_start_date if existing is not None else None
        else:
            resolved_effective_start = effective_start_date

        resolved_effective_end: date | str | None
        if effective_end_date is _KEEP_EXISTING:
            resolved_effective_end = existing.effective_end_date if existing is not None else None
        else:
            resolved_effective_end = effective_end_date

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
            effective_start_date=resolved_effective_start,
            effective_end_date=resolved_effective_end,
        )
        clean_mode = validate_funding_mode(funding_mode)
        target_year = int(validated["year"])
        target_month = int(validated["month"])
        self._assert_period_is_open(
            target_year, target_month, "mengubah pengaturan budget periode"
        )
        if not skip_overlap_check:
            p_start, p_end = resolve_period_date_range(
                target_year,
                target_month,
                validated.get("effective_start_date"),
                validated.get("effective_end_date"),
            )
            self._assert_no_period_overlap(target_year, target_month, p_start, p_end)
        period = BudgetPeriod(id=None, funding_mode=clean_mode, **validated)
        return self.period_repo.upsert(period)

    def start_new_period(
        self,
        *,
        start_date: date | str,
        end_date: date | str | None = None,
        monthly_budget: MoneyAmount | None = None,
        copy_previous_plan: bool = True,
    ) -> dict[str, Any]:
        """Membuat periode berantai baru, otomatis memotong akhir periode sebelumnya bila beririsan."""
        clean_start = (
            start_date
            if isinstance(start_date, date)
            else validate_date_value(start_date, "Tanggal mulai periode")
        )
        if end_date is None or (isinstance(end_date, str) and not end_date.strip()):
            clean_end = compute_default_cycle_end_date(clean_start)
        else:
            clean_end = (
                end_date
                if isinstance(end_date, date)
                else validate_date_value(end_date, "Tanggal selesai periode")
            )

        if clean_end < clean_start:
            raise ValidationError(
                "Tanggal selesai periode tidak boleh lebih awal dari tanggal mulai."
            )
        active_days = (clean_end - clean_start).days + 1
        if active_days < 1 or active_days > 62:
            raise ValidationError(
                f"Durasi periode harus antara 1 sampai 62 hari (saat ini {active_days} hari)."
            )

        all_periods = self.period_repo.list_all()
        used_slots = {(p.year, p.month) for p in all_periods}

        prev_candidates: list[tuple[date, int, int, BudgetPeriod, date]] = []
        for p in all_periods:
            p_start, p_end = resolve_period_date_range(
                p.year, p.month, p.effective_start_date, p.effective_end_date
            )
            if p_start < clean_start:
                prev_candidates.append((p_start, p.year, p.month, p, p_end))
        prev_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        prev_entry = prev_candidates[-1] if prev_candidates else None
        prev_period = prev_entry[3] if prev_entry is not None else None
        prev_start = prev_entry[0] if prev_entry is not None else None
        prev_end = prev_entry[4] if prev_entry is not None else None

        trim_prev = False
        prev_new_end: date | None = None
        if prev_period is not None and prev_start is not None and prev_end is not None:
            if prev_end >= clean_start:
                if prev_period.period_closed:
                    prev_label = format_period_range_short(prev_start, prev_end)
                    raise ValidationError(
                        f"Periode sebelumnya ({prev_label}) sudah ditutup sehingga tidak bisa dipotong otomatis. "
                        "Pilih tanggal mulai setelah periode tersebut atau buka kembali periode lama."
                    )
                trim_prev = True
                prev_new_end = clean_start - timedelta(days=1)

        # Pastikan tidak bertumpuk dengan periode tersimpan lain selain periode sebelumnya yang akan dipotong
        for other in all_periods:
            if prev_period is not None and other.year == prev_period.year and other.month == prev_period.month:
                continue
            o_start, o_end = resolve_period_date_range(
                other.year, other.month, other.effective_start_date, other.effective_end_date
            )
            if clean_start <= o_end and clean_end >= o_start:
                o_label = format_period_range_full(o_start, o_end)
                raise ValidationError(
                    f"Rentang tanggal {clean_start.isoformat()} - {clean_end.isoformat()} "
                    f"bertumpuk dengan periode {o_label} ({o_start.isoformat()} - {o_end.isoformat()})."
                )

        slot_candidates: list[tuple[int, int]] = [(clean_end.year, clean_end.month)]
        if prev_period is not None:
            slot_candidates.append(shift_year_month(prev_period.year, prev_period.month, 1))
        slot_candidates.append((clean_start.year, clean_start.month))
        slot_candidates.append(shift_year_month(clean_end.year, clean_end.month, 1))
        slot_candidates.append(shift_year_month(clean_start.year, clean_start.month, -1))

        chosen_slot: tuple[int, int] | None = None
        for cand in slot_candidates:
            if cand not in used_slots:
                chosen_slot = cand
                break
        if chosen_slot is None:
            raise ValidationError(
                "Tidak ada slot bulan tersedia di sekitar rentang tanggal tersebut. "
                "Sesuaikan tanggal mulai atau selesai periode."
            )
        target_year, target_month = chosen_slot

        if monthly_budget is not None and str(monthly_budget).strip() != "":
            resolved_monthly_d = to_money_decimal(
                validate_rupiah_amount(monthly_budget, "Budget harian periode")
            )
        elif prev_period is not None:
            resolved_monthly_d = to_money_decimal(prev_period.monthly_budget)
        else:
            default_p, _ = self.get_or_default_budget_period(target_year, target_month)
            resolved_monthly_d = to_money_decimal(default_p.monthly_budget)

        if resolved_monthly_d <= Decimal("0.00"):
            raise ValidationError("Budget harian periode harus lebih besar dari 0.")

        is_whole_monthly = resolved_monthly_d == resolved_monthly_d.to_integral_value()
        if is_whole_monthly:
            resolved_daily_d = Decimal(max(1, int(resolved_monthly_d) // max(1, active_days)))
        else:
            resolved_daily_d = max(
                Decimal("0.01"),
                to_money_decimal(resolved_monthly_d / Decimal(max(1, active_days))),
            )
        if resolved_daily_d > resolved_monthly_d:
            resolved_daily_d = resolved_monthly_d

        # Potong periode sebelumnya terlebih dahulu bila beririsan
        trimmed_prev_payload: dict[str, Any] | None = None
        if trim_prev and prev_period is not None and prev_start is not None and prev_new_end is not None:
            prev_active_days = max(1, (prev_new_end - prev_start).days + 1)
            prev_monthly_d = to_money_decimal(prev_period.monthly_budget)
            prev_is_whole = prev_monthly_d == prev_monthly_d.to_integral_value()
            if prev_is_whole:
                prev_daily_d = Decimal(max(1, int(prev_monthly_d) // prev_active_days))
            else:
                prev_daily_d = max(
                    Decimal("0.01"),
                    to_money_decimal(prev_monthly_d / Decimal(prev_active_days)),
                )
            if prev_daily_d > prev_monthly_d:
                prev_daily_d = prev_monthly_d

            trimmed_prev = self.save_budget_period(
                year=prev_period.year,
                month=prev_period.month,
                monthly_budget=to_money_number(prev_monthly_d),
                default_daily_budget=to_money_number(prev_daily_d),
                savings_percentage=prev_period.savings_percentage,
                reward_percentage=prev_period.reward_percentage,
                next_month_buffer_percentage=prev_period.next_month_buffer_percentage,
                maximum_reward=to_money_number(prev_period.maximum_reward),
                rollover_release_percentage=prev_period.rollover_release_percentage,
                max_daily_rollover_cap=prev_period.max_daily_rollover_cap,
                protected_savings_buffer=to_money_number(prev_period.protected_savings_buffer),
                funding_mode=prev_period.funding_mode,
                effective_start_date=prev_start,
                effective_end_date=prev_new_end,
                skip_overlap_check=True,
            )
            if self.planner_repo is not None:
                stale_override_dates = [
                    ov.target_date
                    for ov in self.planner_repo.list_daily_overrides(
                        prev_period.year, prev_period.month
                    )
                    if ov.target_date > prev_new_end
                ]
                if stale_override_dates:
                    self.planner_repo.delete_daily_overrides(
                        prev_period.year, prev_period.month, stale_override_dates
                    )
            trimmed_prev_payload = {
                "year": trimmed_prev.year,
                "month": trimmed_prev.month,
                "value": f"{trimmed_prev.year:04d}-{trimmed_prev.month:02d}",
                "start_date": prev_start.isoformat(),
                "end_date": prev_new_end.isoformat(),
                "active_days": prev_active_days,
                "label": format_period_range_short(prev_start, prev_new_end),
            }

        base_cfg = prev_period if (copy_previous_plan and prev_period is not None) else None
        new_period = self.save_budget_period(
            year=target_year,
            month=target_month,
            monthly_budget=to_money_number(resolved_monthly_d),
            default_daily_budget=to_money_number(resolved_daily_d),
            savings_percentage=base_cfg.savings_percentage if base_cfg is not None else 80,
            reward_percentage=base_cfg.reward_percentage if base_cfg is not None else 10,
            next_month_buffer_percentage=(
                base_cfg.next_month_buffer_percentage if base_cfg is not None else 10
            ),
            maximum_reward=(
                to_money_number(base_cfg.maximum_reward) if base_cfg is not None else 100_000
            ),
            rollover_release_percentage=(
                base_cfg.rollover_release_percentage if base_cfg is not None else 100
            ),
            max_daily_rollover_cap=(
                base_cfg.max_daily_rollover_cap if base_cfg is not None else None
            ),
            protected_savings_buffer=(
                to_money_number(base_cfg.protected_savings_buffer) if base_cfg is not None else 0
            ),
            funding_mode=base_cfg.funding_mode if base_cfg is not None else "manual",
            effective_start_date=clean_start,
            effective_end_date=clean_end,
            skip_overlap_check=True,
        )

        if copy_previous_plan and prev_period is not None and self.planner_repo is not None:
            prev_allocs = self.planner_repo.list_allocations(prev_period.year, prev_period.month)
            new_allocs: list[BudgetAllocation] = []
            daily_allocs: list[BudgetAllocation] = []
            total_pct = 0
            for al in prev_allocs:
                cat = self.category_repo.get_by_id(al.category_id)
                if cat is None or not cat.is_active:
                    continue
                cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
                if cat_scope == "special":
                    amt_d = to_money_decimal(al.allocated_amount)
                    if amt_d > Decimal("0.00"):
                        new_allocs.append(
                            BudgetAllocation(
                                id=None,
                                year=target_year,
                                month=target_month,
                                category_id=al.category_id,
                                percentage=0,
                                allocated_amount=to_money_number(amt_d),
                            )
                        )
                else:
                    pct = int(al.percentage)
                    if pct <= 0:
                        continue
                    total_pct += pct
                    if is_whole_monthly:
                        alloc_amt: MoneyAmount = (int(resolved_monthly_d) * pct) // 100
                    else:
                        alloc_amt = to_money_number(
                            (resolved_monthly_d * Decimal(pct)) / Decimal(100)
                        )
                    obj = BudgetAllocation(
                        id=None,
                        year=target_year,
                        month=target_month,
                        category_id=al.category_id,
                        percentage=pct,
                        allocated_amount=alloc_amt,
                    )
                    daily_allocs.append(obj)
                    new_allocs.append(obj)

            if total_pct == 100 and daily_allocs:
                alloc_sum_d = sum(
                    (to_money_decimal(a.allocated_amount) for a in daily_allocs),
                    Decimal("0.00"),
                )
                diff_d = resolved_monthly_d - alloc_sum_d
                if diff_d > Decimal("0.00"):
                    largest = max(daily_allocs, key=lambda a: a.percentage)
                    largest.allocated_amount = to_money_number(
                        to_money_decimal(largest.allocated_amount) + diff_d
                    )
            if new_allocs:
                self.planner_repo.replace_allocations(target_year, target_month, new_allocs)

            prev_sources = self.planner_repo.list_funding_sources(
                prev_period.year, prev_period.month
            )
            new_sources: list[BudgetFundingSource] = []
            for src in prev_sources:
                if src.percentage <= 0:
                    continue
                if self.account_repo is not None:
                    acc = self.account_repo.get_by_id(src.account_id)
                    if acc is None or not acc.is_active:
                        continue
                new_sources.append(
                    BudgetFundingSource(
                        id=None,
                        year=target_year,
                        month=target_month,
                        account_id=src.account_id,
                        percentage=src.percentage,
                        drawn_amount=src.drawn_amount,
                    )
                )
            if new_sources:
                self.planner_repo.replace_funding_sources(target_year, target_month, new_sources)

        return {
            "period": new_period,
            "trimmed_previous_period": trimmed_prev_payload,
            "year": target_year,
            "month": target_month,
            "value": f"{target_year:04d}-{target_month:02d}",
            "label": format_period_range_short(clean_start, clean_end),
            "range_label": format_period_range_full(clean_start, clean_end),
            "start_date": clean_start.isoformat(),
            "end_date": clean_end.isoformat(),
            "active_days": active_days,
        }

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
        - Hanya periode yang sudah selesai (`period_status == "past"`) yang boleh ditutup.
        - Periode berjalan dan masa depan ditolak.
        - Pengguna wajib memberikan konfirmasi eksplisit bahwa seluruh transaksi sudah dicatat.
        """
        if not confirmed:
            raise ValidationError(
                'Konfirmasi wajib dicentang: "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."'
            )

        existing = self.period_repo.get_by_year_month(year, month)
        ref_date = as_of_date or get_today_wib()
        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=existing.effective_start_date if existing is not None else None,
            effective_end_date=existing.effective_end_date if existing is not None else None,
        )
        if period_status == "current":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} masih berjalan dan belum dapat ditutup sebelum bulan berakhir."
            )
        if period_status == "future":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} berada di masa depan dan tidak dapat ditutup."
            )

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

    def create_category(self, name: str, *, budget_scope: str = "daily") -> Category:
        clean_name = validate_category_name(name)
        clean_scope = validate_category_budget_scope(budget_scope)
        existing = self.category_repo.get_by_name(clean_name)
        if existing is not None:
            raise ValidationError(f"Kategori '{clean_name}' sudah terdaftar.")
        return self.category_repo.create(
            clean_name,
            transaction_type="expense",
            budget_scope=clean_scope,
        )

    def update_category(
        self,
        category_id: int,
        *,
        name: str | None = None,
        is_active: bool | None = None,
        budget_scope: str | None = None,
    ) -> Category:
        """Memperbarui nama, status aktif, dan tipe budget kategori pengeluaran."""
        existing = self.category_repo.get_by_id(category_id)
        if existing is None:
            raise ValidationError("Kategori tidak ditemukan.")
        clean_name = existing.name if name is None else validate_category_name(name)
        by_name = self.category_repo.get_by_name(clean_name)
        if by_name is not None and by_name.id != category_id:
            raise ValidationError(f"Nama kategori '{clean_name}' sudah dipakai kategori lain.")
        resolved_active = existing.is_active if is_active is None else bool(is_active)
        resolved_scope = (
            existing.budget_scope
            if budget_scope is None
            else validate_category_budget_scope(budget_scope)
        )
        return self.category_repo.update(
            category_id,
            name=clean_name,
            is_active=resolved_active,
            budget_scope=resolved_scope,
        )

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
    # Pos Terkunci Non-Operasional (Tabungan/Buffer, Kewajiban, Lainnya)
    # ------------------------------------------------------------------
    def _require_locked_pocket_repo(self) -> LockedPocketRepository:
        if self.locked_pocket_repo is None:
            raise RuntimeError("Repository Pos Terkunci belum dikonfigurasi pada BudgetControlService.")
        return self.locked_pocket_repo

    def list_locked_pockets(self, *, active_only: bool = True) -> list[LockedPocket]:
        if self.locked_pocket_repo is None:
            return []
        return self.locked_pocket_repo.list_all(active_only=active_only)

    def get_locked_pocket(self, pocket_id: int) -> LockedPocket | None:
        if self.locked_pocket_repo is None:
            return None
        return self.locked_pocket_repo.get_by_id(pocket_id)

    def create_locked_pocket(
        self,
        *,
        name: str,
        pocket_type: str = "savings_buffer",
        allocated_amount: MoneyAmount = 0,
        account_id: int | None = None,
        notes: str = "",
        is_active: bool = True,
    ) -> LockedPocket:
        """Membuat Pos Terkunci baru tanpa mengubah saldo asli rekening m-Banking."""
        repo = self._require_locked_pocket_repo()
        validated = validate_locked_pocket_input(
            name=name,
            pocket_type=pocket_type,
            allocated_amount=allocated_amount,
            account_id=account_id,
            notes=notes,
            is_active=is_active,
        )
        if validated["account_id"] is not None:
            if self.account_repo is None or self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Rekening acuan Pos Terkunci tidak ditemukan.")
        return repo.create(LockedPocket(id=None, **validated))

    def update_locked_pocket(
        self,
        pocket_id: int,
        *,
        name: str,
        pocket_type: str = "savings_buffer",
        allocated_amount: MoneyAmount = 0,
        account_id: int | None = None,
        notes: str = "",
        is_active: bool = True,
    ) -> LockedPocket:
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        validated = validate_locked_pocket_input(
            name=name,
            pocket_type=pocket_type,
            allocated_amount=allocated_amount,
            account_id=account_id,
            notes=notes,
            is_active=is_active,
        )
        if validated["account_id"] is not None:
            if self.account_repo is None or self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Rekening acuan Pos Terkunci tidak ditemukan.")
        return repo.update(LockedPocket(id=pocket_id, **validated))

    def delete_locked_pocket(self, pocket_id: int) -> bool:
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        if to_money_decimal(existing.spent_amount) > Decimal("0.00"):
            raise ValidationError(
                f"Pos Terkunci '{existing.name}' masih terhubung ke transaksi aktif. "
                "Nonaktifkan saja agar histori transaksi tetap rapi."
            )
        return repo.delete(pocket_id)

    def use_locked_pocket(
        self,
        pocket_id: int,
        *,
        amount: MoneyAmount,
        transaction_date: date | str | None = None,
        account_id: int | None = None,
        category_id: int | None = None,
        description: str = "",
    ) -> tuple[Transaction, LockedPocket]:
        """Mencatat pemakaian dana Pos Terkunci: memotong saldo dompet + sisa pos tanpa menyentuh budget harian."""
        repo = self._require_locked_pocket_repo()
        pocket = repo.get_by_id(pocket_id)
        if pocket is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        target_account_id = account_id if account_id is not None else pocket.account_id
        if target_account_id is None:
            raise ValidationError("Pilih dompet/rekening sumber dana untuk mencatat pemakaian Pos Terkunci.")
        cat_id = category_id if category_id is not None else self._resolve_default_expense_category_id()
        tx_date = (
            validate_date_value(transaction_date, "Tanggal pemakaian pos")
            if transaction_date is not None and str(transaction_date).strip()
            else get_today_wib()
        )
        desc = validate_description(description) or f"Pakai Pos Terkunci: {pocket.name}"
        tx = self.record_expense(
            transaction_date=tx_date,
            amount=amount,
            category_id=cat_id,
            description=desc[:200],
            is_reward=False,
            is_complete=True,
            account_id=target_account_id,
            locked_pocket_id=pocket_id,
        )
        updated_pocket = repo.get_by_id(pocket_id) or pocket
        return tx, updated_pocket

    def release_locked_pocket(self, pocket_id: int) -> dict[str, Any]:
        """Menutup Pos Terkunci dan mengembalikan sisa alokasi yang belum terpakai ke Dana Bebas Murni."""
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        released_d = max(Decimal("0.00"), to_money_decimal(existing.remaining_amount))
        spent_d = max(Decimal("0.00"), to_money_decimal(existing.spent_amount))
        updated = repo.update(
            LockedPocket(
                id=pocket_id,
                name=existing.name,
                pocket_type=existing.pocket_type,
                allocated_amount=to_money_number(spent_d),
                account_id=existing.account_id,
                notes=existing.notes,
                is_active=False,
            )
        )
        return {
            "pocket": updated,
            "released_amount": to_money_number(released_d),
        }

    # ------------------------------------------------------------------
    # Transactions (Create, Read, Update, Soft Delete, Restore)
    # ------------------------------------------------------------------
    def record_expense(
        self,
        *,
        transaction_date: date | str,
        amount: MoneyAmount,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = None,
        idempotency_hash: str | None = None,
        locked_pocket_id: int | None = None,
        split_bill_id: int | None = None,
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
            locked_pocket_id=locked_pocket_id,
            split_bill_id=split_bill_id,
        )
        tx_date: date = validated["transaction_date"]
        self._assert_date_period_is_open(tx_date, "menambahkan transaksi baru")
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

        if validated["locked_pocket_id"] is not None:
            if self.locked_pocket_repo is None:
                raise ValidationError("Repository Pos Terkunci belum tersedia.")
            pocket = self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"])
            if pocket is None or not pocket.is_active:
                raise ValidationError("Pos Terkunci yang dipilih tidak ditemukan atau tidak aktif.")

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
        amount: MoneyAmount,
        category_id: int | None,
        description: str = "",
        is_reward: bool = False,
        is_complete: bool = True,
        require_category: bool = True,
        account_id: int | None = _KEEP_EXISTING,
        locked_pocket_id: int | None = _KEEP_EXISTING,
        split_bill_id: int | None = _KEEP_EXISTING,
    ) -> Transaction:
        """Memperbarui transaksi pengeluaran aktif.

        Perubahan pada transaksi masa lalu otomatis memicu perhitungan ulang
        deterministik untuk seluruh hari setelah tanggal transaksi tersebut dan
        memperbarui saldo akun sumber dana lama maupun baru.
        """
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_date_period_is_open(existing.transaction_date, "mengubah transaksi")

        resolved_account_id = (
            existing.account_id if account_id is _KEEP_EXISTING else account_id
        )
        resolved_pocket_id = (
            existing.locked_pocket_id if locked_pocket_id is _KEEP_EXISTING else locked_pocket_id
        )
        resolved_split_id = (
            existing.split_bill_id if split_bill_id is _KEEP_EXISTING else split_bill_id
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
            locked_pocket_id=resolved_pocket_id,
            split_bill_id=resolved_split_id,
        )
        new_date: date = validated["transaction_date"]
        if (new_date.year, new_date.month) != (
            existing.transaction_date.year,
            existing.transaction_date.month,
        ):
            self._assert_date_period_is_open(
                new_date, "memindahkan transaksi ke periode tersebut"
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

        if validated["locked_pocket_id"] is not None:
            if self.locked_pocket_repo is None:
                raise ValidationError("Repository Pos Terkunci belum tersedia.")
            pocket = self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"])
            if pocket is None:
                raise ValidationError("Pos Terkunci yang dipilih tidak ditemukan.")

        # Cek keterkaitan Split Bill sebelum menyimpan agar validasi pembayar wajib berdompet dijalankan lebih dulu
        linked_sb: SplitBill | None = None
        if self.split_bill_repo is not None:
            if existing.split_bill_id is not None:
                linked_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
            if linked_sb is None:
                for cand_sb in self.split_bill_repo.list_all(include_deleted=False):
                    if cand_sb.linked_transaction_id == transaction_id:
                        linked_sb = cand_sb
                        break
        if linked_sb is not None and linked_sb.payer_type == "self" and validated["account_id"] is None:
            raise ValidationError("Split Bill yang dibayar sendiri wajib memiliki dompet/rekening pembayar.")
        if linked_sb is not None and linked_sb.id is not None and validated["split_bill_id"] is None:
            validated["split_bill_id"] = linked_sb.id

        updated = Transaction(id=transaction_id, **validated)
        saved = self.transaction_repo.update(updated)
        touched_acc_ids: list[int | None] = [existing.account_id, saved.account_id]

        # 1. Propagasi atomik ke induk Split Bill & seluruh anak Talangan/Piutang/Utang
        if linked_sb is not None and linked_sb.id is not None and self.split_bill_repo is not None:
            amt_delta_d = to_money_decimal(saved.amount) - to_money_decimal(existing.amount)
            next_personal_d = to_money_decimal(saved.amount)
            next_grand_d = max(Decimal("0.00"), to_money_decimal(linked_sb.grand_total) + amt_delta_d)
            next_shares = []
            for sh in linked_sb.shares:
                sh_copy = dict(sh)
                if str(sh_copy.get("participant") or "").strip().lower() == "saya":
                    sh_copy["total"] = to_money_number(next_personal_d)
                    if "total_share" in sh_copy:
                        sh_copy["total_share"] = to_money_number(next_personal_d)
                next_shares.append(sh_copy)
            next_sb_acc = (
                saved.account_id if linked_sb.payer_type == "self" else linked_sb.account_id
            )
            touched_acc_ids.append(linked_sb.account_id)
            touched_acc_ids.append(next_sb_acc)
            self.split_bill_repo.update(
                SplitBill(
                    id=linked_sb.id,
                    transaction_date=saved.transaction_date,
                    merchant=linked_sb.merchant,
                    category_id=saved.category_id,
                    payer_type=linked_sb.payer_type,
                    payer_name=linked_sb.payer_name,
                    account_id=next_sb_acc,
                    subtotal=linked_sb.subtotal,
                    tax_amount=linked_sb.tax_amount,
                    service_amount=linked_sb.service_amount,
                    fee_amount=linked_sb.fee_amount,
                    discount_amount=linked_sb.discount_amount,
                    grand_total=to_money_number(next_grand_d),
                    personal_share=to_money_number(next_personal_d),
                    distribution_mode=linked_sb.distribution_mode,
                    participants=list(linked_sb.participants),
                    shares=next_shares,
                    linked_transaction_id=saved.id,
                    destination_account_info=linked_sb.destination_account_info,
                    notes=linked_sb.notes,
                    items=list(linked_sb.items),
                )
            )
            if self.reimbursement_repo is not None:
                for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                    if reimb.id is None:
                        continue
                    is_child = reimb.split_bill_id == linked_sb.id or (
                        reimb.linked_transaction_id is not None
                        and reimb.linked_transaction_id == transaction_id
                    )
                    if not is_child:
                        continue
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    next_reimb_acc = (
                        saved.account_id if reimb.direction == "receivable" and linked_sb.payer_type == "self" else reimb.account_id
                    )
                    touched_acc_ids.append(next_reimb_acc)
                    self.reimbursement_repo.update(
                        ReimbursementEntry(
                            id=reimb.id,
                            direction=reimb.direction,
                            transaction_date=saved.transaction_date,
                            counterparty=reimb.counterparty,
                            description=reimb.description,
                            category_id=saved.category_id,
                            total_amount=reimb.total_amount,
                            personal_share=reimb.personal_share,
                            reimbursable_amount=reimb.reimbursable_amount,
                            split_count=reimb.split_count,
                            account_id=next_reimb_acc,
                            linked_transaction_id=saved.id,
                            status=reimb.status,
                            settlement_account_id=reimb.settlement_account_id,
                            settlement_date=reimb.settlement_date,
                            settled_at=reimb.settled_at,
                            paid_amount=reimb.paid_amount,
                            due_date=reimb.due_date,
                            debt_category=reimb.debt_category,
                            split_bill_id=linked_sb.id,
                        )
                    )
        # 2. Propagasi ke Utang/Piutang mandiri (bukan Split Bill) yang tertaut ke transaksi ini
        elif self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None or reimb.linked_transaction_id != transaction_id:
                    continue
                touched_acc_ids.append(reimb.account_id)
                touched_acc_ids.append(reimb.settlement_account_id)
                touched_acc_ids.extend(
                    p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                )
                next_reimb_acc = (
                    saved.account_id if reimb.direction == "receivable" else reimb.account_id
                )
                touched_acc_ids.append(next_reimb_acc)
                next_personal = (
                    to_money_number(saved.amount)
                    if reimb.split_bill_id is None
                    else reimb.personal_share
                )
                next_total = (
                    to_money_number(to_money_decimal(saved.amount) + to_money_decimal(reimb.reimbursable_amount))
                    if reimb.split_bill_id is None
                    else reimb.total_amount
                )
                self.reimbursement_repo.update(
                    ReimbursementEntry(
                        id=reimb.id,
                        direction=reimb.direction,
                        transaction_date=saved.transaction_date,
                        counterparty=reimb.counterparty,
                        description=reimb.description,
                        category_id=saved.category_id,
                        total_amount=next_total,
                        personal_share=next_personal,
                        reimbursable_amount=reimb.reimbursable_amount,
                        split_count=reimb.split_count,
                        account_id=next_reimb_acc,
                        linked_transaction_id=saved.id,
                        status=reimb.status,
                        settlement_account_id=reimb.settlement_account_id,
                        settlement_date=reimb.settlement_date,
                        settled_at=reimb.settled_at,
                        paid_amount=reimb.paid_amount,
                        due_date=reimb.due_date,
                        debt_category=reimb.debt_category,
                        split_bill_id=reimb.split_bill_id,
                    )
                )

        # 3. Propagasi jika transaksi ini adalah biaya admin transfer
        if self.transfer_repo is not None:
            for tr in self.transfer_repo.list_all():
                if tr.id is not None and tr.fee_transaction_id == transaction_id:
                    touched_acc_ids.extend([tr.from_account_id, tr.to_account_id])
                    self.transfer_repo.update(
                        AccountTransfer(
                            id=tr.id,
                            from_account_id=tr.from_account_id,
                            to_account_id=tr.to_account_id,
                            transfer_date=saved.transaction_date,
                            amount=tr.amount,
                            fee_amount=saved.amount,
                            notes=tr.notes,
                            fee_transaction_id=tr.fee_transaction_id,
                        )
                    )
                    break

        # 4. Propagasi jika transaksi ini adalah biaya admin otomatisasi rekening
        if self.automation_repo is not None:
            for lg in self.automation_repo.list_logs(include_skipped=False):
                if lg.id is not None and lg.linked_transaction_id == transaction_id:
                    touched_acc_ids.append(lg.account_id)
                    amt_d = to_money_decimal(saved.amount)
                    self.automation_repo.update_log(
                        lg.id,
                        gross_amount=to_money_number(amt_d),
                        tax_amount=0,
                        net_amount=to_money_number(-amt_d),
                        notes=saved.description or lg.notes,
                        status="applied",
                    )
                    break

        self._recalculate_accounts(*touched_acc_ids)
        return saved

    def soft_delete_transaction(self, transaction_id: int) -> bool:
        """Menghapus transaksi secara lembut beserta entitas tertaut (Split Bill/Talangan/Biaya Admin)."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_date_period_is_open(existing.transaction_date, "menghapus transaksi")

        # 1. Jika terhubung ke Split Bill aktif -> hapus tuntas satu kesatuan Split Bill
        linked_sb: SplitBill | None = None
        if self.split_bill_repo is not None:
            if existing.split_bill_id is not None:
                linked_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
            if linked_sb is None:
                for cand_sb in self.split_bill_repo.list_all(include_deleted=False):
                    if cand_sb.linked_transaction_id == transaction_id:
                        linked_sb = cand_sb
                        break
        if linked_sb is not None and linked_sb.id is not None:
            return self.delete_split_bill(linked_sb.id)

        touched_acc_ids: list[int | None] = [existing.account_id]

        # 2. Hapus catatan Talangan/Piutang yang menunjuk transaksi ini (orphan maupun mandiri)
        if self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None:
                    continue
                is_linked = (
                    (existing.split_bill_id is not None and reimb.split_bill_id == existing.split_bill_id)
                    or reimb.linked_transaction_id == transaction_id
                )
                if is_linked:
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    self.reimbursement_repo.soft_delete(reimb.id)

        # 3. Jika transaksi adalah biaya admin transfer -> nolkan fee pada transfer induk
        if self.transfer_repo is not None:
            for tr in self.transfer_repo.list_all():
                if tr.id is not None and tr.fee_transaction_id == transaction_id:
                    touched_acc_ids.extend([tr.from_account_id, tr.to_account_id])
                    self.transfer_repo.update(
                        AccountTransfer(
                            id=tr.id,
                            from_account_id=tr.from_account_id,
                            to_account_id=tr.to_account_id,
                            transfer_date=tr.transfer_date,
                            amount=tr.amount,
                            fee_amount=0,
                            notes=tr.notes,
                            fee_transaction_id=None,
                        )
                    )
                    break

        # 4. Jika transaksi adalah biaya admin otomatisasi -> tandai log sebagai skipped
        if self.automation_repo is not None:
            for lg in self.automation_repo.list_logs(include_skipped=False):
                if lg.id is not None and lg.linked_transaction_id == transaction_id:
                    touched_acc_ids.append(lg.account_id)
                    self.automation_repo.mark_skipped(lg.id)
                    break

        deleted = self.transaction_repo.soft_delete(transaction_id)
        if deleted:
            self._recalculate_accounts(*touched_acc_ids)
        return deleted

    @staticmethod
    def _deleted_close_together(
        dt_a: datetime | None,
        dt_b: datetime | None,
        max_seconds: float = 10.0,
    ) -> bool:
        if dt_a is None or dt_b is None:
            return False
        a = dt_a if dt_a.tzinfo is not None else dt_a.replace(tzinfo=timezone.utc)
        b = dt_b if dt_b.tzinfo is not None else dt_b.replace(tzinfo=timezone.utc)
        return abs((a - b).total_seconds()) <= max_seconds

    def restore_transaction(self, transaction_id: int) -> bool:
        """Memulihkan transaksi (beserta Split Bill/Talangan yang dihapus bersamaan) dan menghitung ulang saldo."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=True)
        if existing is None or existing.deleted_at is None:
            return False
        self._assert_date_period_is_open(existing.transaction_date, "memulihkan transaksi")
        restored = self.transaction_repo.restore(transaction_id)
        if not restored:
            return False

        touched_acc_ids: list[int | None] = [existing.account_id]
        anchor_deleted_at = existing.deleted_at

        if existing.split_bill_id is not None and self.split_bill_repo is not None:
            sb = self.split_bill_repo.get_by_id(existing.split_bill_id, include_deleted=True)
            if sb is not None and sb.deleted_at is not None:
                anchor_deleted_at = sb.deleted_at
                self.split_bill_repo.restore(existing.split_bill_id)
                touched_acc_ids.append(sb.account_id)
            if self.reimbursement_repo is not None:
                for reimb in self.reimbursement_repo.list_all(include_deleted=True):
                    if reimb.id is None or reimb.deleted_at is None:
                        continue
                    if reimb.split_bill_id == existing.split_bill_id and self._deleted_close_together(
                        reimb.deleted_at, anchor_deleted_at
                    ):
                        self.reimbursement_repo.restore(reimb.id)
                        touched_acc_ids.append(reimb.account_id)
                        touched_acc_ids.append(reimb.settlement_account_id)
                        touched_acc_ids.extend(
                            p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                        )
        elif self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=True):
                if reimb.id is None or reimb.deleted_at is None or reimb.split_bill_id is not None:
                    continue
                if reimb.linked_transaction_id == transaction_id and self._deleted_close_together(
                    reimb.deleted_at, anchor_deleted_at
                ):
                    self.reimbursement_repo.restore(reimb.id)
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )

        self._recalculate_accounts(*touched_acc_ids)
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

    def list_period_transactions(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[Transaction]:
        """Mengambil transaksi dalam rentang aktual [period_start, period_end] slot (year, month)."""
        start_date, end_date = self.get_period_date_range(year, month)
        return self.transaction_repo.list_by_date_range(
            start_date, end_date, include_deleted=include_deleted
        )

    def list_recent_transactions(self, *, limit: int = 20) -> list[Transaction]:
        """Mengambil transaksi aktif terbaru untuk konteks kebiasaan kategori AI."""
        return self.transaction_repo.list_recent(limit=limit)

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
        """Menghitung total kekayaan bersih, saldo likuid, dana bebas, pos terkunci, dan utang/piutang aktif."""
        pockets = self.list_locked_pockets(active_only=True)
        locked_sav_d = sum(
            (to_money_decimal(p.remaining_amount) for p in pockets if p.pocket_type == "savings_buffer"),
            Decimal("0.00"),
        )
        locked_obl_d = sum(
            (to_money_decimal(p.remaining_amount) for p in pockets if p.pocket_type == "routine_obligation"),
            Decimal("0.00"),
        )
        locked_oth_d = sum(
            (
                to_money_decimal(p.remaining_amount)
                for p in pockets
                if p.pocket_type not in ("savings_buffer", "routine_obligation")
            ),
            Decimal("0.00"),
        )
        locked_total_d = locked_sav_d + locked_obl_d + locked_oth_d

        reimbs = self.list_reimbursements()
        person_ledger = self.get_person_ledger(reimbursements=reimbs)
        active_rec_d = to_money_decimal(person_ledger["summary"]["receivable_open_total"])
        active_pay_d = to_money_decimal(person_ledger["summary"]["payable_open_total"])

        if self.account_repo is None:
            return LedgerSummary(
                total_net_worth=0,
                liquid_balance=0,
                savings_balance=0,
                reward_wallet_balance=0,
                active_account_count=0,
                accounts=[],
                locked_savings_buffer_total=to_money_number(locked_sav_d),
                locked_obligation_total=to_money_number(locked_obl_d),
                locked_other_total=to_money_number(locked_oth_d),
                locked_pocket_total=to_money_number(locked_total_d),
                free_liquid_balance=0,
                active_receivables_total=to_money_number(active_rec_d),
                active_payables_total=to_money_number(active_pay_d),
            )
        accounts = self.account_repo.list_all(active_only=True)
        total_net_worth = sum_money(a.current_balance for a in accounts)
        liquid_d = sum(
            (to_money_decimal(a.current_balance) for a in accounts if a.account_type in ("bank", "ewallet", "cash")),
            Decimal("0.00"),
        )
        savings_balance = sum_money(
            a.current_balance for a in accounts if a.account_type == "savings"
        )
        reward_wallet_balance = sum_money(
            a.current_balance for a in accounts if a.account_type == "reward_wallet"
        )
        free_liquid_d = max(Decimal("0.00"), liquid_d - locked_total_d)
        return LedgerSummary(
            total_net_worth=total_net_worth,
            liquid_balance=to_money_number(liquid_d),
            savings_balance=savings_balance,
            reward_wallet_balance=reward_wallet_balance,
            active_account_count=len(accounts),
            accounts=accounts,
            locked_savings_buffer_total=to_money_number(locked_sav_d),
            locked_obligation_total=to_money_number(locked_obl_d),
            locked_other_total=to_money_number(locked_oth_d),
            locked_pocket_total=to_money_number(locked_total_d),
            free_liquid_balance=to_money_number(free_liquid_d),
            active_receivables_total=to_money_number(active_rec_d),
            active_payables_total=to_money_number(active_pay_d),
        )

    def get_cash_three_layers_summary(
        self,
        year: int | None = None,
        month: int | None = None,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Sumber kebenaran tunggal Kas 3 Lapis:
        total_saldo_kas = sisa_budget_operasional + sisa_pos_terkunci + dana_bebas_murni.
        """
        ref_date = as_of_date or get_today_wib()
        y = year if year is not None else ref_date.year
        m = month if month is not None else ref_date.month

        ledger = self.get_ledger_summary()
        active_pockets = self.list_locked_pockets(active_only=True)
        total_saldo_kas_d = to_money_decimal(ledger.total_net_worth)
        sisa_pos_terkunci_d = sum(
            (to_money_decimal(p.remaining_amount) for p in active_pockets),
            Decimal("0.00"),
        )

        period_obj = self.get_budget_period(y, m)
        period_exists = period_obj is not None
        if period_obj is not None:
            cutoff = resolve_effective_start_date(y, m, period_obj.effective_start_date)
            cutoff_end = resolve_effective_end_date(
                y, m, period_obj.effective_end_date, effective_start_date=cutoff
            )
            _, p_status = resolve_elapsed_days(
                y, m, ref_date, effective_start_date=cutoff, effective_end_date=cutoff_end
            )
            txs = self.list_period_transactions(y, m, include_deleted=False)
            eligible_spent_d = Decimal("0.00")
            if p_status != "future":
                for tx in txs:
                    if (
                        tx.deleted_at is None
                        and tx.transaction_type == "expense"
                        and not tx.is_reward
                        and getattr(tx, "locked_pocket_id", None) is None
                        and getattr(tx, "category_budget_scope", "daily") != "special"
                        and cutoff <= tx.transaction_date <= cutoff_end
                        and (p_status == "past" or tx.transaction_date <= ref_date)
                    ):
                        eligible_spent_d += to_money_decimal(tx.amount)
            monthly_target_d = max(Decimal("0.00"), to_money_decimal(period_obj.monthly_budget))
            sisa_budget_operasional_d = max(Decimal("0.00"), monthly_target_d - eligible_spent_d)
        else:
            sisa_budget_operasional_d = Decimal("0.00")

        dana_bebas_murni_d = total_saldo_kas_d - sisa_budget_operasional_d - sisa_pos_terkunci_d
        is_cash_deficit = dana_bebas_murni_d < Decimal("0.00")

        # Persentase 3 lapis untuk Stacked Progress Bar
        pos_budget_d = max(Decimal("0.00"), sisa_budget_operasional_d)
        pos_locked_d = max(Decimal("0.00"), sisa_pos_terkunci_d)
        pos_free_d = max(Decimal("0.00"), dana_bebas_murni_d)
        stack_denom_d = pos_budget_d + pos_locked_d + pos_free_d
        if stack_denom_d > Decimal("0.00"):
            sisa_budget_pct = round(float((pos_budget_d * Decimal("100")) / stack_denom_d), 1)
            sisa_pos_terkunci_pct = round(float((pos_locked_d * Decimal("100")) / stack_denom_d), 1)
            dana_bebas_pct = max(0.0, round(100.0 - sisa_budget_pct - sisa_pos_terkunci_pct, 1))
        else:
            sisa_budget_pct = 0.0
            sisa_pos_terkunci_pct = 0.0
            dana_bebas_pct = 0.0

        # Ringkasan progress Pos Terkunci aktif
        locked_pockets_summary: list[dict[str, Any]] = []
        total_locked_target_d = Decimal("0.00")
        for p in active_pockets:
            target_d = max(Decimal("0.00"), to_money_decimal(p.allocated_amount))
            used_d = max(Decimal("0.00"), to_money_decimal(p.spent_amount))
            rem_d = max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
            total_locked_target_d += target_d
            pct_remaining = round(float((rem_d * Decimal("100")) / target_d), 1) if target_d > Decimal("0.00") else 0.0
            pct_used = round(float((used_d * Decimal("100")) / target_d), 1) if target_d > Decimal("0.00") else 0.0
            locked_pockets_summary.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "pocket_type": p.pocket_type,
                    "pocket_type_label": LOCKED_POCKET_TYPE_LABELS.get(p.pocket_type, p.pocket_type),
                    "target_amount": to_money_number(target_d),
                    "target_amount_formatted": format_rupiah(target_d),
                    "used_amount": to_money_number(used_d),
                    "used_amount_formatted": format_rupiah(used_d),
                    "remaining_amount": to_money_number(rem_d),
                    "remaining_amount_formatted": format_rupiah(rem_d),
                    "pct_remaining": pct_remaining,
                    "pct_used": min(100.0, pct_used),
                    "account_id": p.account_id,
                    "account_name": p.account_name or "",
                }
            )

        # Saldo Efektif (+Piutang / -Utang)
        if self.reimbursement_repo is not None:
            person_summary = self.get_person_ledger()["summary"]
            piutang_aktif_d = to_money_decimal(person_summary.get("receivable_open_total", 0))
            utang_aktif_d = to_money_decimal(person_summary.get("payable_open_total", 0))
            net_piutang_utang_d = to_money_decimal(person_summary.get("net_open_total", 0))
        else:
            piutang_aktif_d = Decimal("0.00")
            utang_aktif_d = Decimal("0.00")
            net_piutang_utang_d = Decimal("0.00")
        saldo_efektif_d = total_saldo_kas_d + net_piutang_utang_d

        # Arus Kas Bersih Bulan Ini (Net Cashflow) + Burn Rate + Cash Runway + Proyeksi Saldo Nyata EOM
        cutoff_eff = resolve_effective_start_date(
            y, m, period_obj.effective_start_date if period_obj is not None else None
        )
        cutoff_end_eff = resolve_effective_end_date(
            y,
            m,
            period_obj.effective_end_date if period_obj is not None else None,
            effective_start_date=cutoff_eff,
        )
        elapsed_days_cash, period_status_cash = resolve_elapsed_days(
            y,
            m,
            ref_date,
            effective_start_date=cutoff_eff,
            effective_end_date=cutoff_end_eff,
        )
        active_days_cash = resolve_active_days_count(y, m, cutoff_eff, cutoff_end_eff)
        remaining_days_cash = max(0, active_days_cash - elapsed_days_cash)

        month_incomes = self.list_month_incomes(y, m, include_deleted=False)
        month_txs = self.list_month_transactions(y, m, include_deleted=False)
        total_masuk_d = Decimal("0.00")
        keluar_operasional_d = Decimal("0.00")
        keluar_pos_terkunci_d = Decimal("0.00")
        keluar_reward_d = Decimal("0.00")

        if period_status_cash != "future":
            for inc in month_incomes:
                if inc.is_deleted:
                    continue
                if period_status_cash == "current" and inc.entry_date > ref_date:
                    continue
                total_masuk_d += to_money_decimal(inc.amount)

            for tx in month_txs:
                if tx.deleted_at is not None or tx.transaction_type != "expense":
                    continue
                if period_status_cash == "current" and tx.transaction_date > ref_date:
                    continue
                amt_d = to_money_decimal(tx.amount)
                if (
                    getattr(tx, "locked_pocket_id", None) is not None
                    or getattr(tx, "category_budget_scope", "daily") == "special"
                ):
                    keluar_pos_terkunci_d += amt_d
                elif tx.is_reward:
                    keluar_reward_d += amt_d
                else:
                    keluar_operasional_d += amt_d

        total_keluar_riil_d = keluar_operasional_d + keluar_pos_terkunci_d + keluar_reward_d
        net_cashflow_d = total_masuk_d - total_keluar_riil_d
        if net_cashflow_d > Decimal("0.00"):
            net_cashflow_status = "surplus"
        elif net_cashflow_d < Decimal("0.00"):
            net_cashflow_status = "defisit"
        else:
            net_cashflow_status = "impas"

        # Burn rate operasional & budget dasar untuk Runway + Proyeksi Saldo Nyata EOM
        if period_status_cash != "future" and elapsed_days_cash > 0:
            op_spent_since_cutoff_d = Decimal("0.00")
            for tx in month_txs:
                if (
                    tx.deleted_at is None
                    and tx.transaction_type == "expense"
                    and not tx.is_reward
                    and getattr(tx, "locked_pocket_id", None) is None
                    and getattr(tx, "category_budget_scope", "daily") != "special"
                    and tx.transaction_date >= cutoff_eff
                    and (period_status_cash == "past" or tx.transaction_date <= ref_date)
                ):
                    op_spent_since_cutoff_d += to_money_decimal(tx.amount)
            burn_rate_daily_d = (op_spent_since_cutoff_d / Decimal(elapsed_days_cash)).quantize(
                Decimal("0.01")
            )
        else:
            burn_rate_daily_d = Decimal("0.00")

        base_daily_d = (
            to_money_decimal(period_obj.default_daily_budget)
            if period_obj is not None
            else to_money_decimal(DEFAULT_BUDGET_CONFIG.default_daily_budget)
        )

        kas_cair_d = max(Decimal("0.00"), total_saldo_kas_d)
        kas_operasional_d = max(Decimal("0.00"), total_saldo_kas_d - sisa_pos_terkunci_d)
        runway_burn_days = (
            round(float(kas_cair_d / burn_rate_daily_d), 1)
            if burn_rate_daily_d > Decimal("0.00")
            else None
        )
        runway_budget_days = (
            round(float(kas_cair_d / base_daily_d), 1)
            if base_daily_d > Decimal("0.00")
            else None
        )
        op_runway_burn_days = (
            round(float(kas_operasional_d / burn_rate_daily_d), 1)
            if burn_rate_daily_d > Decimal("0.00")
            else None
        )
        op_runway_budget_days = (
            round(float(kas_operasional_d / base_daily_d), 1)
            if base_daily_d > Decimal("0.00")
            else None
        )

        # Proyeksi Saldo Kas Nyata Akhir Bulan (2 Skenario)
        if period_status_cash == "past" or remaining_days_cash == 0:
            proj_spend_patuh_d = Decimal("0.00")
            proj_spend_burn_d = Decimal("0.00")
        elif period_status_cash == "future":
            proj_spend_patuh_d = (
                max(Decimal("0.00"), to_money_decimal(period_obj.monthly_budget))
                if period_obj is not None
                else Decimal("0.00")
            )
            proj_spend_burn_d = Decimal("0.00")
        else:
            proj_spend_patuh_d = sisa_budget_operasional_d
            proj_spend_burn_d = burn_rate_daily_d * Decimal(remaining_days_cash)

        projected_cash_patuh_d = total_saldo_kas_d - proj_spend_patuh_d
        projected_cash_burn_d = total_saldo_kas_d - proj_spend_burn_d
        delta_patuh_vs_burn_d = projected_cash_patuh_d - projected_cash_burn_d

        # Perincian per dompet untuk badge `Terkunci RpX | Bebas RpY`
        locked_by_acc: dict[int, Decimal] = {}
        count_by_acc: dict[int, int] = {}
        for p in active_pockets:
            if p.account_id is not None:
                aid = int(p.account_id)
                locked_by_acc[aid] = locked_by_acc.get(aid, Decimal("0.00")) + max(
                    Decimal("0.00"), to_money_decimal(p.remaining_amount)
                )
                count_by_acc[aid] = count_by_acc.get(aid, 0) + 1

        account_breakdown: dict[int, dict[str, Any]] = {}
        for acc in ledger.accounts:
            if acc.id is None:
                continue
            aid = int(acc.id)
            bal_d = to_money_decimal(acc.current_balance)
            l_d = locked_by_acc.get(aid, Decimal("0.00"))
            f_d = bal_d - l_d
            account_breakdown[aid] = {
                "locked_amount": to_money_number(l_d),
                "locked_amount_formatted": format_rupiah(l_d),
                "free_amount": to_money_number(f_d),
                "free_amount_formatted": format_signed_rupiah(f_d) if f_d < Decimal("0.00") else format_rupiah(f_d),
                "linked_pocket_count": count_by_acc.get(aid, 0),
                "is_deficit": f_d < Decimal("0.00"),
            }

        return {
            "year": y,
            "month": m,
            "reference_date": ref_date.isoformat(),
            "period_exists": period_exists,
            "total_saldo_kas": to_money_number(total_saldo_kas_d),
            "total_saldo_kas_formatted": format_rupiah(total_saldo_kas_d),
            "sisa_budget_operasional": to_money_number(sisa_budget_operasional_d),
            "sisa_budget_operasional_formatted": format_rupiah(sisa_budget_operasional_d),
            "sisa_budget_pct": sisa_budget_pct,
            "sisa_pos_terkunci": to_money_number(sisa_pos_terkunci_d),
            "sisa_pos_terkunci_formatted": format_rupiah(sisa_pos_terkunci_d),
            "sisa_pos_terkunci_pct": sisa_pos_terkunci_pct,
            "dana_bebas_murni": to_money_number(dana_bebas_murni_d),
            "dana_bebas_murni_formatted": (
                format_signed_rupiah(dana_bebas_murni_d)
                if is_cash_deficit
                else format_rupiah(dana_bebas_murni_d)
            ),
            "dana_bebas_pct": dana_bebas_pct,
            "is_cash_deficit": is_cash_deficit,
            "deficit_amount": to_money_number(abs(dana_bebas_murni_d)) if is_cash_deficit else 0,
            "deficit_amount_formatted": (
                format_rupiah(abs(dana_bebas_murni_d)) if is_cash_deficit else format_rupiah(0)
            ),
            "active_locked_pockets_count": len(locked_pockets_summary),
            "total_locked_target": to_money_number(total_locked_target_d),
            "total_locked_target_formatted": format_rupiah(total_locked_target_d),
            "locked_pockets_summary": locked_pockets_summary,
            "piutang_aktif": to_money_number(piutang_aktif_d),
            "piutang_aktif_formatted": format_rupiah(piutang_aktif_d),
            "utang_aktif": to_money_number(utang_aktif_d),
            "utang_aktif_formatted": format_rupiah(utang_aktif_d),
            "piutang_utang_bersih": to_money_number(net_piutang_utang_d),
            "piutang_utang_bersih_formatted": format_signed_rupiah(net_piutang_utang_d),
            "saldo_efektif": to_money_number(saldo_efektif_d),
            "saldo_efektif_formatted": (
                format_signed_rupiah(saldo_efektif_d)
                if saldo_efektif_d < Decimal("0.00")
                else format_rupiah(saldo_efektif_d)
            ),
            "net_cashflow": {
                "total_masuk": to_money_number(total_masuk_d),
                "total_masuk_formatted": format_rupiah(total_masuk_d),
                "total_keluar_riil": to_money_number(total_keluar_riil_d),
                "total_keluar_riil_formatted": format_rupiah(total_keluar_riil_d),
                "keluar_operasional": to_money_number(keluar_operasional_d),
                "keluar_pos_terkunci": to_money_number(keluar_pos_terkunci_d),
                "keluar_reward": to_money_number(keluar_reward_d),
                "net_amount": to_money_number(net_cashflow_d),
                "net_amount_formatted": format_signed_rupiah(net_cashflow_d),
                "status": net_cashflow_status,
            },
            "cash_runway": {
                "liquid_cash": to_money_number(kas_cair_d),
                "liquid_cash_formatted": format_rupiah(kas_cair_d),
                "operational_cash": to_money_number(kas_operasional_d),
                "operational_cash_formatted": format_rupiah(kas_operasional_d),
                "burn_rate_daily": to_money_number(burn_rate_daily_d),
                "burn_rate_daily_formatted": format_rupiah(burn_rate_daily_d),
                "base_daily_budget": to_money_number(base_daily_d),
                "base_daily_budget_formatted": format_rupiah(base_daily_d),
                "days_on_burn_rate": runway_burn_days,
                "days_on_base_budget": runway_budget_days,
                "op_days_on_burn_rate": op_runway_burn_days,
                "op_days_on_base_budget": op_runway_budget_days,
            },
            "cash_projection": {
                "current_cash": to_money_number(total_saldo_kas_d),
                "current_cash_formatted": format_rupiah(total_saldo_kas_d),
                "remaining_days": remaining_days_cash,
                "projected_spend_patuh_budget": to_money_number(proj_spend_patuh_d),
                "projected_spend_patuh_budget_formatted": format_rupiah(proj_spend_patuh_d),
                "projected_spend_burn_rate": to_money_number(proj_spend_burn_d),
                "projected_spend_burn_rate_formatted": format_rupiah(proj_spend_burn_d),
                "projected_end_patuh_budget": to_money_number(projected_cash_patuh_d),
                "projected_end_patuh_budget_formatted": (
                    format_signed_rupiah(projected_cash_patuh_d)
                    if projected_cash_patuh_d < Decimal("0.00")
                    else format_rupiah(projected_cash_patuh_d)
                ),
                "projected_end_burn_rate": to_money_number(projected_cash_burn_d),
                "projected_end_burn_rate_formatted": (
                    format_signed_rupiah(projected_cash_burn_d)
                    if projected_cash_burn_d < Decimal("0.00")
                    else format_rupiah(projected_cash_burn_d)
                ),
                "delta_patuh_vs_burn": to_money_number(delta_patuh_vs_burn_d),
                "delta_patuh_vs_burn_formatted": format_signed_rupiah(delta_patuh_vs_burn_d),
            },
            "account_breakdown": account_breakdown,
        }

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
        self._assert_date_period_is_open(inc_date, "mencatat pemasukan baru")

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

    def update_income(
        self,
        income_id: int,
        *,
        account_id: int,
        entry_date: date | str,
        amount: MoneyAmount,
        source: str,
        notes: str = "",
    ) -> IncomeEntry:
        """Memperbarui catatan pemasukan beserta pindah dompet/tanggal dan hitung ulang kedua rekening."""
        account_repo, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=False)
        if existing is None:
            raise LookupError("Catatan pemasukan tidak ditemukan.")

        validated = validate_income_input(
            account_id=account_id,
            entry_date=entry_date,
            amount=amount,
            source=source,
            notes=notes,
            idempotency_hash=existing.idempotency_hash,
        )
        inc_date: date = validated["entry_date"]
        self._assert_date_period_is_open(existing.entry_date, "mengubah catatan pemasukan")
        self._assert_date_period_is_open(inc_date, "mengubah catatan pemasukan")

        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None or (not acc.is_active and acc.id != existing.account_id):
            raise ValidationError("Akun tujuan pemasukan tidak ditemukan atau tidak aktif.")

        period = self.period_repo.get_by_year_month(inc_date.year, inc_date.month)
        updated = income_repo.update(
            IncomeEntry(
                id=income_id,
                period_id=period.id if period is not None else None,
                account_id=validated["account_id"],
                entry_date=inc_date,
                amount=validated["amount"],
                source=validated["source"],
                notes=validated["notes"],
                is_deleted=False,
                idempotency_hash=existing.idempotency_hash,
            )
        )
        self._recalculate_accounts(existing.account_id, updated.account_id)
        return updated

    def soft_delete_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=False)
        if existing is None:
            return False
        self._assert_date_period_is_open(existing.entry_date, "menghapus catatan pemasukan")
        deleted = income_repo.soft_delete(income_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def restore_income(self, income_id: int) -> bool:
        _, income_repo, _, _ = self._require_ledger_repos()
        existing = income_repo.get_by_id(income_id, include_deleted=True)
        if existing is None or not existing.is_deleted:
            return False
        self._assert_date_period_is_open(existing.entry_date, "memulihkan catatan pemasukan")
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

    def list_period_incomes(
        self,
        year: int,
        month: int,
        *,
        include_deleted: bool = False,
    ) -> list[IncomeEntry]:
        """Mengambil pemasukan dalam rentang aktual [period_start, period_end] slot (year, month)."""
        if self.income_repo is None:
            return []
        start_date, end_date = self.get_period_date_range(year, month)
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
            self._assert_date_period_is_open(tr_date, "mencatat biaya admin transfer")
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
        """Merekonsiliasi saldo sistem akun terhadap saldo aktual pada tanggal acuan serta mencatat selisihnya."""
        account_repo, _, _, recon_repo = self._require_ledger_repos()
        validated = validate_reconciliation_input(
            account_id=account_id,
            reconciliation_date=reconciliation_date or get_today_wib(),
            actual_balance=actual_balance,
            notes=notes,
        )
        acc = account_repo.get_by_id(validated["account_id"])
        if acc is None:
            raise ValidationError("Akun untuk rekonsiliasi tidak ditemukan.")

        refreshed, events, _ = self._collect_account_mutation_events(validated["account_id"])
        rec_date: date = validated["reconciliation_date"]
        # Hitung saldo sistem sampai akhir tanggal rekonsiliasi agar pencocokan mundur tetap presisi.
        system_bal_d = to_money_decimal(refreshed.initial_balance) + sum(
            (to_money_decimal(ev["delta_amount"]) for ev in events if ev["date"] <= rec_date),
            Decimal("0.00"),
        )
        system_bal = to_money_number(system_bal_d)
        actual_bal = to_money_number(validated["actual_balance"])
        discrepancy = to_money_number(to_money_decimal(actual_bal) - system_bal_d)

        record = BalanceReconciliation(
            id=None,
            account_id=validated["account_id"],
            reconciliation_date=rec_date,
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

    def delete_transfer(self, transfer_id: int) -> bool:
        """Menghapus catatan transfer antar-akun beserta transaksi biaya admin tertaut dan menghitung ulang saldo."""
        _, _, transfer_repo, _ = self._require_ledger_repos()
        existing = transfer_repo.get_by_id(transfer_id)
        if existing is None:
            return False
        fee_tx_acc_id: int | None = None
        if existing.fee_transaction_id is not None:
            fee_tx = self.transaction_repo.get_by_id(existing.fee_transaction_id, include_deleted=False)
            if fee_tx is not None:
                self._assert_date_period_is_open(
                    fee_tx.transaction_date, "menghapus biaya admin transfer"
                )
                fee_tx_acc_id = fee_tx.account_id
                self.transaction_repo.soft_delete(existing.fee_transaction_id)
        deleted = transfer_repo.delete(transfer_id)
        if deleted:
            self._recalculate_accounts(existing.from_account_id, existing.to_account_id, fee_tx_acc_id)
        return deleted

    def update_transfer(
        self,
        transfer_id: int,
        *,
        from_account_id: int,
        to_account_id: int,
        transfer_date: date | str,
        amount: MoneyAmount,
        fee_amount: MoneyAmount = 0,
        notes: str = "",
    ) -> AccountTransfer:
        """Memperbarui transfer antar-akun beserta biaya admin dan menghitung ulang kedua rekening."""
        account_repo, _, transfer_repo, _ = self._require_ledger_repos()
        existing = transfer_repo.get_by_id(transfer_id)
        if existing is None:
            raise LookupError("Catatan transfer tidak ditemukan.")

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
        fee_tx_id = existing.fee_transaction_id
        existing_fee_tx = (
            self.transaction_repo.get_by_id(fee_tx_id, include_deleted=False)
            if fee_tx_id is not None
            else None
        )
        old_fee_tx_acc_id = existing_fee_tx.account_id if existing_fee_tx is not None else None

        if validated["fee_amount"] > 0:
            self._assert_date_period_is_open(tr_date, "mengubah biaya admin transfer")
            fee_cat_id = self._resolve_transfer_fee_category_id()
            fee_desc = f"Biaya admin transfer {from_acc.name} ke {to_acc.name}"
            if validated["notes"]:
                fee_desc = f"{fee_desc} ({validated['notes']})"
            if existing_fee_tx is not None and existing_fee_tx.id is not None:
                self._assert_date_period_is_open(
                    existing_fee_tx.transaction_date, "mengubah biaya admin transfer"
                )
                self.transaction_repo.update(
                    Transaction(
                        id=existing_fee_tx.id,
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
            else:
                new_fee_tx = self.transaction_repo.create(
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
                fee_tx_id = new_fee_tx.id
        elif existing_fee_tx is not None and existing_fee_tx.id is not None:
            self._assert_date_period_is_open(
                existing_fee_tx.transaction_date, "menghapus biaya admin transfer"
            )
            self.transaction_repo.soft_delete(existing_fee_tx.id)
            fee_tx_id = None

        updated = transfer_repo.update(
            AccountTransfer(
                id=transfer_id,
                from_account_id=validated["from_account_id"],
                to_account_id=validated["to_account_id"],
                transfer_date=tr_date,
                amount=validated["amount"],
                fee_amount=validated["fee_amount"],
                notes=validated["notes"],
                fee_transaction_id=fee_tx_id,
            )
        )
        self._recalculate_accounts(
            existing.from_account_id,
            existing.to_account_id,
            old_fee_tx_acc_id,
            updated.from_account_id,
            updated.to_account_id,
        )
        return updated

    @staticmethod
    def _same_day_ts_key(event_date: date, created_at: datetime | None) -> str:
        if created_at is None:
            return ""
        aware = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
        if get_now_wib(aware).date() == event_date:
            return aware.astimezone(timezone.utc).isoformat(timespec="microseconds")
        return ""

    def _collect_account_mutation_events(
        self,
        account_id: int,
    ) -> tuple[Account, list[dict[str, Any]], dict[str, Any]]:
        """Satu sumber kebenaran seluruh mutasi yang memengaruhi saldo satu rekening."""
        account_repo, income_repo, transfer_repo, recon_repo = self._require_ledger_repos()
        account = account_repo.recalculate_balance(account_id)
        orphan_info = self.find_orphan_split_bill_records(account_id=account_id)
        orphan_reimb_ids = {
            r.id for r in orphan_info["orphan_reimbursements"] if r.id is not None
        }

        raw_events: list[dict[str, Any]] = []

        # 1. Pengeluaran (`transactions` expense yang terhubung ke rekening ini)
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1), date(2100, 12, 31), include_deleted=False
        )
        for tx in all_txs:
            if tx.account_id != account_id or tx.deleted_at is not None or tx.transaction_type != "expense":
                continue
            is_locked = getattr(tx, "locked_pocket_id", None) is not None
            if is_locked:
                kind = "locked"
                badge = f"Pos: {getattr(tx, 'locked_pocket_name', '') or 'Terkunci'}"
            elif tx.is_reward:
                kind = "reward"
                badge = "Reward"
            else:
                kind = "expense"
                badge = tx.category_name or "Pengeluaran"
            amt = to_money_number(tx.amount)
            raw_events.append(
                {
                    "date": tx.transaction_date,
                    "sort_order": 40,
                    "same_day_ts": self._same_day_ts_key(tx.transaction_date, tx.created_at),
                    "entity_type": "transaction",
                    "entity_id": tx.id,
                    "parent_id": None,
                    "split_bill_id": getattr(tx, "split_bill_id", None),
                    "is_orphan": False,
                    "kind": kind,
                    "badge": badge,
                    "category_id": tx.category_id,
                    "category_name": tx.category_name or "Tanpa Kategori",
                    "account_id": tx.account_id,
                    "amount": amt,
                    "locked_pocket_id": getattr(tx, "locked_pocket_id", None),
                    "locked_pocket_name": getattr(tx, "locked_pocket_name", None) or "",
                    "is_reward": bool(tx.is_reward),
                    "is_complete": bool(tx.is_complete),
                    "description": tx.description or "",
                    "title": tx.description or tx.category_name or "Pengeluaran",
                    "subtitle": f"{tx.category_name or 'Tanpa Kategori'}",
                    "delta_amount": -amt,
                    "editable": True,
                    "deletable": True,
                }
            )

        # 2. Pemasukan (`income_entries`)
        all_incomes = income_repo.list_by_date_range(date(2000, 1, 1), date(2100, 12, 31), include_deleted=False)
        for inc in all_incomes:
            if inc.account_id != account_id or inc.is_deleted:
                continue
            amt = to_money_number(inc.amount)
            raw_events.append(
                {
                    "date": inc.entry_date,
                    "sort_order": 10,
                    "same_day_ts": self._same_day_ts_key(inc.entry_date, inc.created_at),
                    "entity_type": "income",
                    "entity_id": inc.id,
                    "parent_id": None,
                    "split_bill_id": None,
                    "is_orphan": False,
                    "kind": "income",
                    "badge": "Pemasukan",
                    "account_id": inc.account_id,
                    "entry_date": inc.entry_date.isoformat(),
                    "amount": amt,
                    "source": inc.source or "Lainnya",
                    "notes": inc.notes or "",
                    "title": inc.source or "Pemasukan",
                    "subtitle": inc.notes or "Kas masuk rekening",
                    "delta_amount": amt,
                    "editable": True,
                    "deletable": True,
                }
            )

        # 3. Transfer Masuk, Keluar & Biaya Admin non-transaksi (`account_transfers`)
        all_transfers = transfer_repo.list_all()
        for tr in all_transfers:
            if tr.from_account_id != account_id and tr.to_account_id != account_id:
                continue
            amt = to_money_number(tr.amount)
            from_name = tr.from_account_name or f"Akun #{tr.from_account_id}"
            to_name = tr.to_account_name or f"Akun #{tr.to_account_id}"
            fee_v = to_money_number(tr.fee_amount)
            fee_note = f" | Admin {format_rupiah(fee_v)}" if fee_v > 0 else ""
            tr_ts = self._same_day_ts_key(tr.transfer_date, tr.created_at)
            if tr.from_account_id == account_id:
                raw_events.append(
                    {
                        "date": tr.transfer_date,
                        "sort_order": 30,
                        "same_day_ts": tr_ts,
                        "entity_type": "transfer",
                        "entity_id": tr.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "transfer",
                        "badge": "Transfer Keluar",
                        "title": f"{from_name} -> {to_name}",
                        "subtitle": (tr.notes or "Pindah dana antar rekening") + fee_note,
                        "delta_amount": -amt,
                        "editable": True,
                        "deletable": True,
                    }
                )
                if tr.fee_transaction_id is None and to_money_decimal(tr.fee_amount) > Decimal("0.00"):
                    raw_events.append(
                        {
                            "date": tr.transfer_date,
                            "sort_order": 35,
                            "same_day_ts": tr_ts,
                            "entity_type": "transfer",
                            "entity_id": tr.id,
                            "parent_id": None,
                            "split_bill_id": None,
                            "is_orphan": False,
                            "kind": "transfer",
                            "badge": "Biaya Admin Transfer",
                            "title": f"Biaya admin {from_name} -> {to_name}",
                            "subtitle": tr.notes or "Biaya admin transfer",
                            "delta_amount": -fee_v,
                            "editable": True,
                            "deletable": True,
                        }
                    )
            if tr.to_account_id == account_id:
                raw_events.append(
                    {
                        "date": tr.transfer_date,
                        "sort_order": 20,
                        "same_day_ts": tr_ts,
                        "entity_type": "transfer",
                        "entity_id": tr.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "transfer",
                        "badge": "Transfer Masuk",
                        "title": f"{from_name} -> {to_name}",
                        "subtitle": (tr.notes or "Terima transfer antar rekening") + fee_note,
                        "delta_amount": amt,
                        "editable": True,
                        "deletable": True,
                    }
                )

        # 4. Cocokkan Saldo (`balance_reconciliations`)
        for rec in recon_repo.list_all(account_id=account_id):
            disc = to_money_number(rec.discrepancy_amount)
            raw_events.append(
                {
                    "date": rec.reconciliation_date,
                    "sort_order": 90,
                    "same_day_ts": self._same_day_ts_key(rec.reconciliation_date, rec.created_at),
                    "entity_type": "reconciliation",
                    "entity_id": rec.id,
                    "parent_id": None,
                    "split_bill_id": None,
                    "is_orphan": False,
                    "kind": "reconciliation",
                    "badge": "Cocokkan Saldo",
                    "title": f"Penyesuaian saldo aktual {format_rupiah(rec.actual_balance)}",
                    "subtitle": rec.notes or f"Selisih sistem {format_signed_rupiah(disc)}",
                    "delta_amount": disc,
                    "editable": False,
                    "deletable": True,
                }
            )

        # 5. Otomatisasi Bunga / Admin Non-Budget (`account_automation_logs`)
        if self.automation_repo is not None:
            for log in self.automation_repo.list_logs(account_id=account_id, include_skipped=False):
                if log.status != "applied" or log.linked_transaction_id is not None:
                    continue
                net_v = to_money_number(log.net_amount)
                is_interest = log.rule_type == "interest"
                raw_events.append(
                    {
                        "date": log.effective_date,
                        "sort_order": 80,
                        "same_day_ts": self._same_day_ts_key(log.effective_date, log.created_at),
                        "entity_type": "automation_log",
                        "entity_id": log.id,
                        "parent_id": None,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "automation",
                        "badge": "Bunga Otomatis" if is_interest else "Biaya Admin",
                        "title": (
                            f"Bunga rekening (gross {format_rupiah(log.gross_amount)}, pajak {format_rupiah(log.tax_amount)})"
                            if is_interest
                            else "Potongan biaya admin bulanan"
                        ),
                        "subtitle": log.notes or "Otomatisasi aturan rekening",
                        "delta_amount": net_v,
                        "editable": False,
                        "deletable": True,
                    }
                )

        # 6. Utang/Piutang & Cicilan (`reimbursements`)
        if self.reimbursement_repo is not None:
            for r in self.reimbursement_repo.list_all(include_deleted=False):
                if (
                    r.direction == "receivable"
                    and r.account_id == account_id
                    and to_money_decimal(r.reimbursable_amount) > Decimal("0.00")
                ):
                    out_amt = to_money_number(r.reimbursable_amount)
                    is_orphan = r.id in orphan_reimb_ids
                    raw_events.append(
                        {
                            "date": r.transaction_date,
                            "sort_order": 50,
                            "same_day_ts": self._same_day_ts_key(r.transaction_date, r.created_at),
                            "entity_type": "reimbursement",
                            "entity_id": r.id,
                            "parent_id": r.split_bill_id,
                            "split_bill_id": r.split_bill_id,
                            "is_orphan": is_orphan,
                            "kind": "debt",
                            "badge": "Talangan Sisa (Orphan)" if is_orphan else "Talangan / Piutang",
                            "title": f"Talangan ke {r.counterparty}",
                            "subtitle": (
                                f"{r.description or 'Split Bill'} (data sisa yang bisa dibersihkan)"
                                if is_orphan
                                else (r.description or "Dana keluar sementara untuk piutang")
                            ),
                            "delta_amount": -out_amt,
                            "editable": not is_orphan,
                            "deletable": True,
                        }
                    )
                elif (
                    r.direction == "payable"
                    and r.split_bill_id is None
                    and r.account_id == account_id
                    and to_money_decimal(r.reimbursable_amount) > Decimal("0.00")
                ):
                    in_amt = to_money_number(r.reimbursable_amount)
                    raw_events.append(
                        {
                            "date": r.transaction_date,
                            "sort_order": 50,
                            "same_day_ts": self._same_day_ts_key(r.transaction_date, r.created_at),
                            "entity_type": "reimbursement",
                            "entity_id": r.id,
                            "parent_id": None,
                            "split_bill_id": None,
                            "is_orphan": False,
                            "kind": "debt",
                            "badge": "Pencairan Utang",
                            "title": f"Pencairan utang dari {r.counterparty}",
                            "subtitle": r.description or "Pinjaman masuk ke dompet (utang aktif)",
                            "delta_amount": in_amt,
                            "editable": True,
                            "deletable": True,
                        }
                    )
                for pay in getattr(r, "payments", []) or []:
                    if pay.account_id != account_id:
                        continue
                    p_amt = to_money_number(pay.amount)
                    is_in = r.direction == "receivable"
                    raw_events.append(
                        {
                            "date": pay.payment_date,
                            "sort_order": 55,
                            "same_day_ts": self._same_day_ts_key(pay.payment_date, pay.created_at),
                            "entity_type": "reimbursement_payment",
                            "entity_id": pay.id,
                            "parent_id": r.id,
                            "split_bill_id": r.split_bill_id,
                            "is_orphan": False,
                            "kind": "settlement",
                            "badge": "Pelunasan Masuk" if is_in else "Bayar Utang",
                            "title": (
                                f"Pelunasan dari {r.counterparty}"
                                if is_in
                                else f"Pembayaran utang ke {r.counterparty}"
                            ),
                            "subtitle": pay.notes or r.description or "Cicilan / pelunasan",
                            "delta_amount": p_amt if is_in else -p_amt,
                            "editable": False,
                            "deletable": True,
                        }
                    )

        # 7. Mutasi Aset Kekayaan & Kontribusi Target (`wealth_repo`)
        if self.wealth_repo is not None:
            for mv in self.wealth_repo.list_asset_movements():
                if mv.account_id != account_id:
                    continue
                m_amt = to_money_number(mv.amount)
                if mv.movement_type == "topup":
                    delta = -m_amt
                    badge = "Top-Up Aset"
                elif mv.movement_type == "withdraw":
                    delta = m_amt
                    badge = "Tarik Aset"
                else:
                    continue
                mv_dt = mv.movement_date or get_today_wib()
                raw_events.append(
                    {
                        "date": mv_dt,
                        "sort_order": 60,
                        "same_day_ts": self._same_day_ts_key(mv_dt, mv.created_at),
                        "entity_type": "wealth_movement",
                        "entity_id": mv.id,
                        "parent_id": mv.asset_id,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "wealth",
                        "badge": badge,
                        "title": mv.notes or badge,
                        "subtitle": "Integrasi aset kekayaan",
                        "delta_amount": delta,
                        "editable": False,
                        "deletable": False,
                    }
                )
            for gc in self.wealth_repo.list_goal_contributions():
                if gc.account_id != account_id:
                    continue
                g_amt = to_money_number(gc.amount)
                gc_dt = gc.contribution_date or get_today_wib()
                raw_events.append(
                    {
                        "date": gc_dt,
                        "sort_order": 65,
                        "same_day_ts": self._same_day_ts_key(gc_dt, gc.created_at),
                        "entity_type": "goal_contribution",
                        "entity_id": gc.id,
                        "parent_id": gc.goal_id,
                        "split_bill_id": None,
                        "is_orphan": False,
                        "kind": "wealth",
                        "badge": "Target Finansial",
                        "title": gc.notes or "Setor dana target finansial",
                        "subtitle": "Alokasi target kekayaan",
                        "delta_amount": -g_amt,
                        "editable": False,
                        "deletable": False,
                    }
                )

        # Urutkan kronologis dari terlama untuk running_balance yang 100% akurat
        raw_events.sort(
            key=lambda e: (e["date"], e["same_day_ts"], e["sort_order"], int(e["entity_id"] or 0))
        )
        return account, raw_events, orphan_info

    def get_account_mutation_counts(self) -> dict[int, int]:
        """Mengembalikan jumlah baris mutasi aktif persis sama dengan Drawer Mutasi per rekening."""
        if self.account_repo is None:
            return {}
        counts: dict[int, int] = {}
        for acc in self.account_repo.list_all(active_only=False):
            if acc.id is None:
                continue
            _, events, _ = self._collect_account_mutation_events(acc.id)
            counts[acc.id] = len(events)
        return counts

    def get_account_mutations(
        self,
        account_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        mutation_type: str = "all",
    ) -> dict[str, Any]:
        """Menghasilkan mutasi kronologis bergaya m-Banking lengkap untuk satu rekening."""
        account_repo, _, _, _ = self._require_ledger_repos()
        if account_repo.get_by_id(account_id) is None:
            raise LookupError("Rekening/dompet tidak ditemukan.")

        account, raw_events, orphan_info = self._collect_account_mutation_events(account_id)
        running_d = to_money_decimal(account.initial_balance)
        enriched_events: list[dict[str, Any]] = []
        opening_d = to_money_decimal(account.initial_balance)
        period_start = date(year, month, 1) if (year is not None and month is not None) else None
        for idx, ev in enumerate(raw_events, start=1):
            delta_d = to_money_decimal(ev["delta_amount"])
            if period_start is not None and ev["date"] < period_start:
                opening_d += delta_d
            running_d += delta_d
            clean_ev = {k: v for k, v in ev.items() if k != "same_day_ts"}
            enriched_events.append(
                {
                    **clean_ev,
                    "seq": idx,
                    "date": ev["date"].isoformat(),
                    "date_label": format_indonesian_date(ev["date"]),
                    "delta_amount": to_money_number(delta_d),
                    "delta_formatted": format_signed_rupiah(delta_d),
                    "running_balance": to_money_number(running_d),
                    "running_balance_formatted": format_rupiah(running_d),
                }
            )

        # Filter periode & jenis mutasi
        clean_type = (mutation_type or "all").strip().lower()
        filtered: list[dict[str, Any]] = []
        for item in enriched_events:
            item_date = date.fromisoformat(item["date"])
            if year is not None and item_date.year != year:
                continue
            if month is not None and item_date.month != month:
                continue
            if clean_type == "settlement":
                if item["kind"] not in ("debt", "settlement"):
                    continue
            elif clean_type != "all" and item["kind"] != clean_type:
                continue
            filtered.append(item)

        # Tampilkan terbaru di atas bergaya m-Banking
        filtered.sort(key=lambda item: (item["date"], item["seq"]), reverse=True)

        total_in_d = sum(
            (to_money_decimal(i["delta_amount"]) for i in filtered if to_money_decimal(i["delta_amount"]) > Decimal("0.00")),
            Decimal("0.00"),
        )
        total_out_d = sum(
            (abs(to_money_decimal(i["delta_amount"])) for i in filtered if to_money_decimal(i["delta_amount"]) < Decimal("0.00")),
            Decimal("0.00"),
        )
        net_d = total_in_d - total_out_d
        closing_d = opening_d + net_d if clean_type == "all" else running_d

        linked_pockets = [
            p for p in self.list_locked_pockets(active_only=True) if p.account_id == account_id
        ]
        locked_acc_d = sum(
            (max(Decimal("0.00"), to_money_decimal(p.remaining_amount)) for p in linked_pockets),
            Decimal("0.00"),
        )
        free_acc_d = to_money_decimal(account.current_balance) - locked_acc_d

        return {
            "account": account,
            "locked_amount": to_money_number(locked_acc_d),
            "locked_amount_formatted": format_rupiah(locked_acc_d),
            "free_amount": to_money_number(free_acc_d),
            "free_amount_formatted": (
                format_signed_rupiah(free_acc_d) if free_acc_d < Decimal("0.00") else format_rupiah(free_acc_d)
            ),
            "linked_pockets": linked_pockets,
            "orphan_count": int(orphan_info["count"]),
            "orphan_total": to_money_number(orphan_info["total_amount"]),
            "orphan_total_formatted": format_rupiah(orphan_info["total_amount"]),
            "orphans": orphan_info["orphan_reimbursements"],
            "summary": {
                "count": len(filtered),
                "total_count_all": len(enriched_events),
                "opening_balance": to_money_number(opening_d),
                "opening_balance_formatted": format_rupiah(opening_d),
                "closing_balance": to_money_number(closing_d),
                "closing_balance_formatted": format_rupiah(closing_d),
                "total_in": to_money_number(total_in_d),
                "total_in_formatted": format_rupiah(total_in_d),
                "total_out": to_money_number(total_out_d),
                "total_out_formatted": format_rupiah(total_out_d),
                "net_change": to_money_number(net_d),
                "net_change_formatted": format_signed_rupiah(net_d),
            },
            "mutations": filtered,
        }

    def delete_reconciliation(self, reconciliation_id: int) -> bool:
        """Menghapus satu entri Cocokkan Saldo dan menghitung ulang saldo rekening secara bersih."""
        _, _, _, recon_repo = self._require_ledger_repos()
        existing = recon_repo.get_by_id(reconciliation_id)
        if existing is None:
            return False
        deleted = recon_repo.delete(reconciliation_id)
        if deleted:
            self._recalculate_accounts(existing.account_id)
        return deleted

    def _require_automation_repo(self) -> AccountAutomationRepository:
        if self.automation_repo is None:
            raise RuntimeError("Repository otomatisasi rekening belum dikonfigurasi pada BudgetControlService.")
        return self.automation_repo

    def _require_recurring_repo(self) -> RecurringTransactionRepository:
        if self.recurring_repo is None:
            raise RuntimeError("Repository transaksi rutin belum dikonfigurasi pada BudgetControlService.")
        return self.recurring_repo

    def update_account_automation_rules(
        self,
        account_id: int,
        *,
        interest_enabled: bool = False,
        interest_rate_pa: Any = 0,
        interest_frequency: str = "daily",
        interest_day: int = 1,
        interest_day_count: int = 365,
        interest_rounding: str = "floor_rupiah",
        interest_start_date: date | str | None = None,
        interest_tax_mode: str = "auto_id_7_5m",
        interest_tax_rate: Any = 0,
        admin_fee_enabled: bool = False,
        monthly_admin_fee: MoneyAmount = 0,
        admin_fee_day: int = 1,
        admin_fee_affects_budget: bool = False,
    ) -> Account:
        """Menyimpan aturan dinamis bunga otomatis & biaya admin bulanan untuk satu akun."""
        account_repo, _, _, _ = self._require_ledger_repos()
        existing = account_repo.get_by_id(account_id)
        if existing is None:
            raise LookupError("Akun tidak ditemukan.")
        validated = validate_account_automation_rules(
            interest_enabled=interest_enabled,
            interest_rate_pa=interest_rate_pa,
            interest_frequency=interest_frequency,
            interest_day=interest_day,
            interest_day_count=interest_day_count,
            interest_rounding=interest_rounding,
            interest_start_date=interest_start_date,
            interest_tax_mode=interest_tax_mode,
            interest_tax_rate=interest_tax_rate,
            admin_fee_enabled=admin_fee_enabled,
            monthly_admin_fee=monthly_admin_fee,
            admin_fee_day=admin_fee_day,
            admin_fee_affects_budget=admin_fee_affects_budget,
        )
        return account_repo.update_automation_rules(account_id, **validated)

    def run_account_automation(
        self,
        *,
        as_of_date: date | None = None,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Menjalankan mesin bunga harian/bulanan & biaya admin bulanan secara idempoten (WIB)."""
        return process_account_automation(self, as_of_date=as_of_date, account_id=account_id)

    def list_account_automation_logs(
        self,
        *,
        account_id: int | None = None,
        rule_type: str | None = None,
        include_skipped: bool = False,
    ) -> list[AccountAutomationLog]:
        if self.automation_repo is None:
            return []
        return self.automation_repo.list_logs(
            account_id=account_id,
            rule_type=rule_type,
            include_skipped=include_skipped,
        )

    def update_account_automation_log(
        self,
        log_id: int,
        *,
        amount: MoneyAmount,
        tax_amount: MoneyAmount = 0,
        notes: str = "",
    ) -> AccountAutomationLog:
        """Memperbarui nominal/catatan log bunga atau biaya admin lalu menghitung ulang saldo."""
        auto_repo = self._require_automation_repo()
        existing = auto_repo.get_log(log_id)
        if existing is None:
            raise LookupError("Riwayat otomatisasi rekening tidak ditemukan.")

        clean_amt = validate_rupiah_amount(amount, "Nominal riwayat otomatis", allow_zero=False)
        clean_tax = validate_rupiah_amount(tax_amount, "Pajak bunga", allow_zero=True)
        clean_notes = validate_description(notes) or existing.notes

        if existing.rule_type == "admin_fee":
            net_d = -to_money_decimal(clean_amt)
            gross_d = to_money_decimal(clean_amt)
            tax_d = Decimal("0.00")
            if existing.linked_transaction_id is not None:
                tx = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
                if tx is not None:
                    self.transaction_repo.update(
                        Transaction(
                            id=tx.id,
                            transaction_date=tx.transaction_date,
                            amount=to_money_number(gross_d),
                            category_id=tx.category_id,
                            description=clean_notes or tx.description,
                            transaction_type=tx.transaction_type,
                            is_reward=tx.is_reward,
                            account_id=tx.account_id,
                            locked_pocket_id=tx.locked_pocket_id,
                        )
                    )
        else:
            net_d = to_money_decimal(clean_amt)
            tax_d = to_money_decimal(clean_tax)
            gross_d = net_d + tax_d

        updated = auto_repo.update_log(
            log_id,
            gross_amount=to_money_number(gross_d),
            tax_amount=to_money_number(tax_d),
            net_amount=to_money_number(net_d),
            notes=clean_notes,
            status="applied",
        )
        self._recalculate_accounts(existing.account_id)
        return updated

    def delete_account_automation_log(self, log_id: int) -> bool:
        """Menghapus entri bunga/biaya otomatis dengan rollback saldo dan penanda skip agar tidak digenerate ulang."""
        auto_repo = self._require_automation_repo()
        existing = auto_repo.get_log(log_id)
        if existing is None:
            return False
        if existing.linked_transaction_id is not None:
            tx = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
            if tx is not None:
                self.transaction_repo.soft_delete(existing.linked_transaction_id)
        marked = auto_repo.mark_skipped(log_id)
        if marked is not None:
            self._recalculate_accounts(existing.account_id)
            return True
        return False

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

        ref_date = as_of_date or get_today_wib()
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
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        transactions = self.list_period_transactions(year, month, include_deleted=False)
        incomes = self.list_period_incomes(year, month, include_deleted=False)

        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )
        if period_status == "past":
            total_cash_inflow = sum_money(inc.amount for inc in incomes)
        elif period_status == "current":
            total_cash_inflow = sum_money(inc.amount for inc in incomes if inc.entry_date <= ref_date)
        else:
            total_cash_inflow = 0

        pacing_thresholds = self.get_pacing_thresholds()
        adherence_thresholds = self.get_adherence_thresholds()
        reward_policy = self.get_reward_policy()

        daily_overrides = self.list_daily_overrides(year, month)
        daily_summaries = calculate_daily_summaries(
            period,
            transactions,
            ref_date,
            daily_overrides=daily_overrides,
        )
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
            transactions,
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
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
        ref_date = as_of_date or get_today_wib()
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

    def list_daily_overrides(self, year: int, month: int) -> list[DailyBudgetOverride]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_daily_overrides(year, month)

    def list_all_daily_overrides(self) -> list[DailyBudgetOverride]:
        if self.planner_repo is None:
            return []
        return self.planner_repo.list_all_daily_overrides()

    def get_dynamic_daily_plan(self, year: int, month: int) -> dict[str, Any]:
        """Mengembalikan ringkasan rencana jatah harian dinamis dan auto-rebalance untuk periode aktif."""
        period, period_exists = self.get_or_default_budget_period(year, month)
        overrides = self.list_daily_overrides(year, month)
        plan = resolve_dynamic_daily_budget_plan(period, overrides)
        plan["period_exists"] = period_exists
        plan["monthly_budget"] = to_money_number(period.monthly_budget)
        plan["default_daily_budget"] = to_money_number(period.default_daily_budget)
        plan["overrides"] = [
            {
                "date": ov.target_date.isoformat(),
                "custom_amount": to_money_number(ov.custom_amount),
                "custom_amount_formatted": format_rupiah(ov.custom_amount),
                "notes": ov.notes,
            }
            for ov in overrides
        ]
        return plan

    def save_daily_overrides(
        self,
        *,
        year: int,
        month: int,
        target_dates: list[date | str],
        custom_amount: MoneyAmount | None = None,
        reset_to_auto: bool = False,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menetapkan atau mereset jatah harian custom pada 1 atau beberapa tanggal sekaligus."""
        planner_repo = self._require_planner_repo()
        self._assert_period_is_open(year, month, "mengubah jatah harian kalender")
        if not target_dates:
            raise ValidationError("Pilih minimal 1 tanggal untuk diatur jatah hariannya.")

        period, _ = self.get_or_default_budget_period(year, month)
        cutoff = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff
        )

        parsed_dates: list[date] = []
        seen: set[date] = set()
        for raw_d in target_dates:
            d = raw_d if isinstance(raw_d, date) else validate_date_value(raw_d, "Tanggal target")
            if d < cutoff:
                raise ValidationError(
                    f"Tanggal {d.isoformat()} berada sebelum tanggal mulai efektif ({cutoff.isoformat()})."
                )
            if d > cutoff_end:
                raise ValidationError(
                    f"Tanggal {d.isoformat()} berada setelah tanggal akhir efektif ({cutoff_end.isoformat()})."
                )
            if d not in seen:
                seen.add(d)
                parsed_dates.append(d)

        if reset_to_auto or custom_amount is None:
            planner_repo.delete_daily_overrides(year, month, parsed_dates)
        else:
            clean_amt = validate_rupiah_amount(custom_amount, "Jatah harian custom", allow_zero=True)
            clean_note = validate_description(notes)
            items = [
                DailyBudgetOverride(
                    id=None,
                    year=year,
                    month=month,
                    target_date=d,
                    custom_amount=clean_amt,
                    notes=clean_note,
                )
                for d in parsed_dates
            ]
            planner_repo.upsert_daily_overrides(year, month, items)

        return self.get_dynamic_daily_plan(year, month)

    def apply_daily_override_preset(
        self,
        *,
        year: int,
        month: int,
        preset_type: str = "weekday_weekend",
        weekday_amount: MoneyAmount | None = None,
        weekend_amount: MoneyAmount | None = None,
    ) -> dict[str, Any]:
        """Menerapkan preset cepat pola Weekday vs Weekend (atau reset total) ke bulan aktif."""
        planner_repo = self._require_planner_repo()
        self._assert_period_is_open(year, month, "menerapkan preset jatah harian")
        clean_type = str(preset_type or "weekday_weekend").strip().lower()
        if clean_type == "reset_all":
            planner_repo.delete_daily_overrides(year, month, None)
            return self.get_dynamic_daily_plan(year, month)
        if clean_type != "weekday_weekend":
            raise ValidationError("Tipe preset harus 'weekday_weekend' atau 'reset_all'.")

        period, _ = self.get_or_default_budget_period(year, month)
        cutoff = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff
        )
        active_dates = get_period_dates(cutoff, cutoff_end)

        if weekday_amount is None and weekend_amount is None:
            raise ValidationError("Isi minimal nominal jatah Weekday atau Weekend.")

        clean_wd = (
            validate_rupiah_amount(weekday_amount, "Jatah Weekday", allow_zero=True)
            if weekday_amount is not None
            else None
        )
        clean_we = (
            validate_rupiah_amount(weekend_amount, "Jatah Weekend", allow_zero=True)
            if weekend_amount is not None
            else None
        )

        planner_repo.delete_daily_overrides(year, month, None)
        overrides: list[DailyBudgetOverride] = []
        for d in active_dates:
            is_weekend = d.weekday() >= 5
            if is_weekend and clean_we is not None:
                overrides.append(
                    DailyBudgetOverride(
                        id=None,
                        year=year,
                        month=month,
                        target_date=d,
                        custom_amount=clean_we,
                        notes="Preset Weekend",
                    )
                )
            elif not is_weekend and clean_wd is not None:
                overrides.append(
                    DailyBudgetOverride(
                        id=None,
                        year=year,
                        month=month,
                        target_date=d,
                        custom_amount=clean_wd,
                        notes="Preset Weekday",
                    )
                )

        if overrides:
            planner_repo.upsert_daily_overrides(year, month, overrides)
        return self.get_dynamic_daily_plan(year, month)

    def get_budget_planner_state(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Menyusun data lengkap Visual Budget Planner untuk periode (year, month)."""
        ref_date = as_of_date or get_today_wib()
        period, period_exists = self.get_or_default_budget_period(year, month)
        days_in_month = get_days_in_month(year, month)
        cutoff_date = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff_date
        )
        active_days_in_month = resolve_active_days_count(
            year, month, period.effective_start_date, period.effective_end_date
        )
        categories = self.list_categories(active_only=True)
        accounts = self.list_accounts(active_only=True)
        locked_pockets = self.list_locked_pockets(active_only=True)
        ledger = self.get_ledger_summary()

        saved_allocs = self.list_budget_allocations(year, month)
        saved_sources = self.list_budget_funding_sources(year, month)
        alloc_by_cat = {a.category_id: a for a in saved_allocs}
        source_by_acc = {s.account_id: s for s in saved_sources}

        # Realisasi pengeluaran kategori bulan aktif (abaikan di luar jendela cutoff; is_reward tetap masuk kategori)
        curr_txs = self.list_period_transactions(year, month, include_deleted=False)
        operational_spent_by_cat: dict[int, Decimal] = {}
        locked_spent_by_cat: dict[int, Decimal] = {}
        reward_spent_by_cat: dict[int, Decimal] = {}
        for tx in curr_txs:
            if (
                tx.deleted_at is None
                and tx.transaction_type == "expense"
                and tx.category_id is not None
                and cutoff_date <= tx.transaction_date <= cutoff_end
            ):
                amt_d = to_money_decimal(tx.amount)
                if tx.is_reward:
                    reward_spent_by_cat[tx.category_id] = (
                        reward_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )
                elif (
                    getattr(tx, "locked_pocket_id", None) is None
                    and getattr(tx, "category_budget_scope", "daily") != "special"
                ):
                    operational_spent_by_cat[tx.category_id] = (
                        operational_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )
                else:
                    locked_spent_by_cat[tx.category_id] = (
                        locked_spent_by_cat.get(tx.category_id, Decimal("0.00")) + amt_d
                    )

        # Riwayat 3 bulan ke belakang (plus bulan aktif) untuk preset rekomendasi otomatis
        hist_start_y, hist_start_m = shift_year_month(year, month, -3)
        hist_start, _ = get_month_date_range(hist_start_y, hist_start_m)
        _, hist_end = self.get_period_date_range(year, month)
        hist_txs = self.transaction_repo.list_by_date_range(hist_start, hist_end, include_deleted=False)
        hist_totals: dict[int, MoneyAmount] = {}
        hist_totals_dec: dict[int, Decimal] = {}
        for tx in hist_txs:
            if (
                tx.deleted_at is None
                and not tx.is_reward
                and getattr(tx, "locked_pocket_id", None) is None
                and getattr(tx, "category_budget_scope", "daily") != "special"
                and tx.category_id is not None
            ):
                hist_totals_dec[tx.category_id] = (
                    hist_totals_dec.get(tx.category_id, Decimal("0.00"))
                    + to_money_decimal(tx.amount)
                )
        for cid, dec_tot in hist_totals_dec.items():
            hist_totals[cid] = to_money_number(dec_tot)

        daily_categories = [
            c for c in categories if getattr(c, "budget_scope", "daily") != "special"
        ]
        presets = build_allocation_presets(daily_categories, hist_totals)

        monthly_target_d = to_money_decimal(period.monthly_budget)
        is_whole_target = monthly_target_d == monthly_target_d.to_integral_value()
        divisor_days = max(1, active_days_in_month)
        category_rows: list[dict[str, Any]] = []
        special_alloc_total_d = Decimal("0.00")
        special_spent_total_d = Decimal("0.00")
        for cat in categories:
            if cat.id is None:
                continue
            cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
            al = alloc_by_cat.get(cat.id)
            if cat_scope == "special":
                pct = 0
                alloc_amt_d = (
                    to_money_decimal(al.allocated_amount)
                    if al is not None
                    else Decimal("0.00")
                )
                alloc_amt = to_money_number(alloc_amt_d)
                daily_amt: MoneyAmount = 0
                op_spent_d = Decimal("0.00")
                lp_spent_d = locked_spent_by_cat.get(cat.id, Decimal("0.00"))
                rw_spent_d = reward_spent_by_cat.get(cat.id, Decimal("0.00"))
                spent_d = (
                    operational_spent_by_cat.get(cat.id, Decimal("0.00"))
                    + lp_spent_d
                    + rw_spent_d
                )
                special_alloc_total_d += alloc_amt_d
                special_spent_total_d += spent_d
            else:
                pct = int(al.percentage) if al is not None else 0
                if al is not None and to_money_decimal(al.allocated_amount) > Decimal("0.00"):
                    alloc_amt_d = to_money_decimal(al.allocated_amount)
                elif is_whole_target:
                    alloc_amt_d = Decimal((int(monthly_target_d) * pct) // 100)
                else:
                    alloc_amt_d = (monthly_target_d * Decimal(pct)) / Decimal(100)
                alloc_amt = to_money_number(alloc_amt_d)
                if is_whole_target and alloc_amt_d == alloc_amt_d.to_integral_value():
                    daily_amt = to_money_number(int(alloc_amt_d) // divisor_days)
                else:
                    daily_amt = to_money_number(alloc_amt_d / Decimal(divisor_days))
                op_spent_d = operational_spent_by_cat.get(cat.id, Decimal("0.00"))
                lp_spent_d = locked_spent_by_cat.get(cat.id, Decimal("0.00"))
                rw_spent_d = reward_spent_by_cat.get(cat.id, Decimal("0.00"))
                is_allocated = alloc_amt_d > Decimal("0.00")
                spent_d = (op_spent_d + lp_spent_d + rw_spent_d) if is_allocated else (op_spent_d + rw_spent_d)
                special_spent_total_d += rw_spent_d
            spent_amt = to_money_number(spent_d)
            category_rows.append(
                {
                    "category_id": int(cat.id),
                    "category_name": cat.name,
                    "budget_scope": cat_scope,
                    "budget_scope_label": "Budget Khusus" if cat_scope == "special" else "Harian",
                    "percentage": pct,
                    "allocated_amount": alloc_amt,
                    "daily_amount": daily_amt,
                    "operational_spent_amount": to_money_number(op_spent_d),
                    "locked_pocket_spent_amount": to_money_number(lp_spent_d),
                    "spent_amount": spent_amt,
                    "remaining_amount": to_money_number(to_money_decimal(alloc_amt) - spent_d),
                }
            )

        locked_by_acc: dict[int, Decimal] = {}
        for p in locked_pockets:
            if p.account_id is not None and p.is_active:
                locked_by_acc[p.account_id] = (
                    locked_by_acc.get(p.account_id, Decimal("0.00"))
                    + max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
                )

        account_rows: list[dict[str, Any]] = []
        for acc in accounts:
            if acc.id is None:
                continue
            src = source_by_acc.get(acc.id)
            pct = int(src.percentage) if src is not None else 0
            bal_d = to_money_decimal(acc.current_balance)
            locked_acc_d = locked_by_acc.get(acc.id, Decimal("0.00"))
            free_bal_d = max(Decimal("0.00"), bal_d - locked_acc_d)
            if free_bal_d == free_bal_d.to_integral_value():
                drawn_d = Decimal((int(free_bal_d) * pct) // 100)
            else:
                drawn_d = (free_bal_d * Decimal(pct)) / Decimal(100)
            drawn = to_money_number(drawn_d)
            safe_rem = to_money_number(bal_d - locked_acc_d - to_money_decimal(drawn))
            account_rows.append(
                {
                    "account_id": int(acc.id),
                    "account_name": acc.name,
                    "account_type": acc.account_type,
                    "current_balance": to_money_number(bal_d),
                    "locked_amount": to_money_number(locked_acc_d),
                    "available_free_balance": to_money_number(free_bal_d),
                    "percentage": pct,
                    "drawn_amount": drawn,
                    "remaining_safe_balance": safe_rem,
                }
            )

        locked_total_d = to_money_decimal(ledger.locked_pocket_total)
        free_after_all_d = to_money_decimal(ledger.liquid_balance) - monthly_target_d - locked_total_d
        daily_pool_d = monthly_target_d

        return {
            "year": year,
            "month": month,
            "days_in_month": days_in_month,
            "active_days_in_month": active_days_in_month,
            "effective_start_date": period.effective_start_date,
            "effective_end_date": period.effective_end_date,
            "period_start": cutoff_date,
            "period_end": cutoff_end,
            "period_range_label": format_period_range_full(cutoff_date, cutoff_end),
            "is_cross_month": (
                cutoff_date < get_month_date_range(year, month)[0]
                or cutoff_end > get_month_date_range(year, month)[1]
            ),
            "period": period,
            "period_exists": period_exists,
            "funding_mode": period.funding_mode if period_exists else "manual",
            "category_allocations": category_rows,
            "funding_sources": account_rows,
            "locked_pockets": locked_pockets,
            "locked_pocket_total": to_money_number(locked_total_d),
            "free_after_operational_and_locked": to_money_number(free_after_all_d),
            "special_allocated_total": to_money_number(special_alloc_total_d),
            "special_spent_total": to_money_number(special_spent_total_d),
            "daily_pool_amount": to_money_number(daily_pool_d),
            "presets": presets,
            "total_allocated_pct": sum(
                r["percentage"] for r in category_rows if r["budget_scope"] != "special"
            ),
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
        category_allocations: list[dict[str, Any]] | None = None,
        savings_percentage: int | None = None,
        reward_percentage: int | None = None,
        next_month_buffer_percentage: int | None = None,
        maximum_reward: MoneyAmount | None = None,
        rollover_release_percentage: int | None = None,
        max_daily_rollover_cap: MoneyAmount | None = _KEEP_EXISTING,
        protected_savings_buffer: MoneyAmount | None = None,
        effective_start_date: date | str | None = _KEEP_EXISTING,
        effective_end_date: date | str | None = _KEEP_EXISTING,
    ) -> dict[str, Any]:
        """Menyimpan pengaturan Visual Budget Planner (target bulanan, cutoff, sumber akun, dan alokasi kategori)."""
        planner_repo = self._require_planner_repo()
        clean_mode = validate_funding_mode(funding_mode)
        self._assert_period_is_open(year, month, "mengubah pengaturan budget planner")

        existing_period, _ = self.get_or_default_budget_period(year, month)
        if effective_start_date is _KEEP_EXISTING:
            resolved_eff_start = existing_period.effective_start_date
        elif effective_start_date is not None and str(effective_start_date).strip():
            resolved_eff_start = validate_date_value(effective_start_date, "Tanggal mulai periode")
        else:
            resolved_eff_start = None

        if effective_end_date is _KEEP_EXISTING:
            resolved_eff_end = existing_period.effective_end_date
        elif effective_end_date is not None and str(effective_end_date).strip():
            resolved_eff_end = validate_date_value(effective_end_date, "Tanggal akhir periode")
        else:
            resolved_eff_end = None

        m_start, m_end = get_month_date_range(year, month)
        check_start = resolved_eff_start if resolved_eff_start is not None else m_start
        check_end = resolved_eff_end if resolved_eff_end is not None else m_end
        if check_end < check_start:
            raise ValidationError(
                "Tanggal akhir periode tidak boleh lebih awal dari tanggal mulai periode."
            )
        active_days = resolve_active_days_count(year, month, resolved_eff_start, resolved_eff_end)

        # Hitung sumber dana dari saldo bebas akun (dikurangi sisa Pos Terkunci aktif) bila mode == 'accounts'
        locked_by_acc: dict[int, Decimal] = {}
        for p in self.list_locked_pockets(active_only=True):
            if p.account_id is not None and p.is_active:
                locked_by_acc[p.account_id] = (
                    locked_by_acc.get(p.account_id, Decimal("0.00"))
                    + max(Decimal("0.00"), to_money_decimal(p.remaining_amount))
                )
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
                locked_acc_d = locked_by_acc.get(acc_id, Decimal("0.00"))
                free_bal_d = max(Decimal("0.00"), to_money_decimal(acc.current_balance) - locked_acc_d)
                if free_bal_d == free_bal_d.to_integral_value():
                    drawn = (int(free_bal_d) * pct) // 100
                else:
                    drawn = to_money_number((free_bal_d * Decimal(pct)) / Decimal(100))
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

        resolved_cap = (
            existing_period.max_daily_rollover_cap
            if max_daily_rollover_cap is _KEEP_EXISTING
            else max_daily_rollover_cap
        )

        # Validasi alokasi kategori: daily memakai slider %, special memakai nominal Rupiah bebas
        clean_allocs: list[BudgetAllocation] | None = None
        if category_allocations is not None:
            clean_allocs = []
            daily_allocs: list[BudgetAllocation] = []
            total_pct = 0
            seen_cats: set[int] = set()
            for item in category_allocations:
                cat_id = int(item["category_id"])
                if cat_id in seen_cats:
                    continue
                seen_cats.add(cat_id)
                pct = int(item.get("percentage", 0) or 0)
                raw_alloc_amt = item.get("allocated_amount")
                has_explicit_amt = (
                    raw_alloc_amt is not None and str(raw_alloc_amt).strip() != ""
                )
                cat = self.category_repo.get_by_id(cat_id)
                if cat is None:
                    amt_nonzero = has_explicit_amt and to_money_decimal(raw_alloc_amt) > Decimal("0.00")
                    if pct > 0 or amt_nonzero:
                        raise ValidationError(f"Kategori ID {cat_id} tidak ditemukan.")
                    continue
                cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
                if cat_scope == "special":
                    alloc_amt_d = (
                        to_money_decimal(raw_alloc_amt)
                        if has_explicit_amt
                        else Decimal("0.00")
                    )
                    if alloc_amt_d < Decimal("0.00"):
                        raise ValidationError("Nominal alokasi Budget Khusus tidak boleh negatif.")
                    if alloc_amt_d > Decimal("0.00"):
                        clean_allocs.append(
                            BudgetAllocation(
                                id=None,
                                year=year,
                                month=month,
                                category_id=cat_id,
                                percentage=0,
                                allocated_amount=to_money_number(alloc_amt_d),
                            )
                        )
                    continue

                if pct < 0 or pct > 100:
                    raise ValidationError("Persentase alokasi kategori harian harus antara 0% sampai 100%.")
                if pct == 0:
                    continue
                total_pct += pct
                if is_whole_monthly:
                    alloc_amt = (int(resolved_monthly_d) * pct) // 100
                else:
                    alloc_amt = to_money_number((resolved_monthly_d * Decimal(pct)) / Decimal(100))
                alloc_obj = BudgetAllocation(
                    id=None,
                    year=year,
                    month=month,
                    category_id=cat_id,
                    percentage=pct,
                    allocated_amount=alloc_amt,
                )
                daily_allocs.append(alloc_obj)
                clean_allocs.append(alloc_obj)

            if total_pct > 100:
                raise ValidationError(
                    f"Total alokasi kategori harian tidak boleh melebihi 100% (saat ini {total_pct}%)."
                )
            # Distribusikan sisa pembulatan ke kategori harian terbesar bila total tepat 100%
            if total_pct == 100 and daily_allocs:
                alloc_sum_d = sum(
                    (to_money_decimal(a.allocated_amount) for a in daily_allocs),
                    Decimal("0.00"),
                )
                diff_d = resolved_monthly_d - alloc_sum_d
                if diff_d > Decimal("0.00"):
                    largest = max(daily_allocs, key=lambda a: a.percentage)
                    largest.allocated_amount = to_money_number(
                        to_money_decimal(largest.allocated_amount) + diff_d
                    )

        if default_daily_budget is not None and to_money_decimal(default_daily_budget) > Decimal("0.00"):
            resolved_daily_d = to_money_decimal(default_daily_budget)
        else:
            if resolved_monthly_d == resolved_monthly_d.to_integral_value():
                resolved_daily_d = Decimal(max(1, int(resolved_monthly_d) // max(1, active_days)))
            else:
                resolved_daily_d = max(
                    Decimal("0.01"),
                    to_money_decimal(resolved_monthly_d / Decimal(max(1, active_days))),
                )
        if resolved_daily_d > resolved_monthly_d:
            resolved_daily_d = resolved_monthly_d
        resolved_daily = to_money_number(resolved_daily_d)

        self.save_budget_period(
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
            effective_start_date=resolved_eff_start,
            effective_end_date=resolved_eff_end,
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

    # ------------------------------------------------------------------
    # Profil Orang & Alias Custom + Mesin Saldo Bersih Per Orang
    # ------------------------------------------------------------------
    def _require_person_profile_repo(self) -> PersonProfileRepository:
        if self.person_profile_repo is None:
            raise RuntimeError("Repository profil orang belum dikonfigurasi pada BudgetControlService.")
        return self.person_profile_repo

    def list_person_profiles(self) -> list[PersonProfile]:
        if self.person_profile_repo is None:
            return []
        return self.person_profile_repo.list_all()

    def get_person_profile(self, profile_id: int) -> PersonProfile | None:
        if self.person_profile_repo is None:
            return None
        return self.person_profile_repo.get_by_id(profile_id)

    def _assert_profile_no_collisions(
        self,
        *,
        canonical_name: str,
        aliases: list[str],
        exclude_profile_id: int | None = None,
    ) -> None:
        canon_key = normalize_person_key(canonical_name)
        if canon_key == "saya":
            raise ValidationError("Nama 'Saya' dicadangkan untuk akun pribadi dan tidak dapat dijadikan profil teman.")
        for alias in aliases:
            if normalize_person_key(alias) == "saya":
                raise ValidationError("Alias 'Saya' dicadangkan untuk akun pribadi.")

        candidate_keys = {canon_key: canonical_name}
        for alias in aliases:
            akey = normalize_person_key(alias)
            if akey:
                candidate_keys.setdefault(akey, alias)

        for existing in self.list_person_profiles():
            if exclude_profile_id is not None and existing.id == exclude_profile_id:
                continue
            existing_keys: dict[str, str] = {}
            ekey = normalize_person_key(existing.canonical_name)
            if ekey:
                existing_keys[ekey] = existing.canonical_name
            for ex_alias in existing.aliases:
                ak = normalize_person_key(ex_alias)
                if ak:
                    existing_keys.setdefault(ak, ex_alias)
            overlap = next((ck for ck in candidate_keys if ck in existing_keys), None)
            if overlap is not None:
                raise ValidationError(
                    f"Nama atau alias '{candidate_keys[overlap]}' sudah dipakai pada profil '{existing.canonical_name}'. "
                    "Gunakan fitur Gabungkan Nama atau ubah profil tersebut."
                )

    def create_person_profile(
        self,
        *,
        canonical_name: str,
        aliases: Any = (),
        notes: str = "",
    ) -> PersonProfile:
        """Menambahkan profil kontak orang beserta alias panggilannya."""
        repo = self._require_person_profile_repo()
        validated = validate_person_profile_input(
            canonical_name=canonical_name,
            aliases=aliases,
            notes=notes,
        )
        self._assert_profile_no_collisions(
            canonical_name=validated["canonical_name"],
            aliases=validated["aliases"],
        )
        norm_key = normalize_person_key(validated["canonical_name"])
        try:
            created = repo.create(
                PersonProfile(
                    id=None,
                    canonical_name=validated["canonical_name"],
                    normalized_key=norm_key,
                    aliases=list(validated["aliases"]),
                    notes=validated["notes"],
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        keys_to_sync = [created.canonical_name, *created.aliases]
        if self.reimbursement_repo is not None:
            self.reimbursement_repo.rename_counterparties(keys_to_sync, created.canonical_name)
        if self.split_bill_repo is not None:
            self.split_bill_repo.rename_participants(keys_to_sync, created.canonical_name)
        return created

    def update_person_profile(
        self,
        profile_id: int,
        *,
        canonical_name: str,
        aliases: Any = (),
        notes: str = "",
    ) -> PersonProfile:
        """Memperbarui nama utama, daftar alias, atau catatan profil orang."""
        repo = self._require_person_profile_repo()
        existing = repo.get_by_id(profile_id)
        if existing is None:
            raise LookupError("Profil orang tidak ditemukan.")
        validated = validate_person_profile_input(
            canonical_name=canonical_name,
            aliases=aliases,
            notes=notes,
        )
        self._assert_profile_no_collisions(
            canonical_name=validated["canonical_name"],
            aliases=validated["aliases"],
            exclude_profile_id=profile_id,
        )
        norm_key = normalize_person_key(validated["canonical_name"])
        try:
            updated = repo.update(
                PersonProfile(
                    id=profile_id,
                    canonical_name=validated["canonical_name"],
                    normalized_key=norm_key,
                    aliases=list(validated["aliases"]),
                    notes=validated["notes"],
                    created_at=existing.created_at,
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        keys_to_sync = [existing.canonical_name, updated.canonical_name, *updated.aliases]
        if self.reimbursement_repo is not None:
            self.reimbursement_repo.rename_counterparties(keys_to_sync, updated.canonical_name)
        if self.split_bill_repo is not None:
            self.split_bill_repo.rename_participants(keys_to_sync, updated.canonical_name)
        return updated

    def delete_person_profile(self, profile_id: int) -> bool:
        """Menghapus profil orang (catatan transaksi tetap dipertahankan)."""
        return self._require_person_profile_repo().delete(profile_id)

    def _resolve_canonical_person_name(
        self,
        raw_name: str | None,
        *,
        profiles: list[PersonProfile] | None = None,
    ) -> str:
        clean = clean_person_label(raw_name)
        if not clean:
            return ""
        if clean.lower() == "saya":
            return "Saya"
        active_profiles = profiles if profiles is not None else self.list_person_profiles()
        _, resolved_name, matched_profile = resolve_person_identity(clean, active_profiles)
        if matched_profile is not None:
            return resolved_name
        return clean

    def list_known_people(self) -> list[dict[str, Any]]:
        """Mengembalikan daftar saran orang lengkap dari profil, Utang/Piutang, dan Split Bill."""
        profiles = self.list_person_profiles()
        reimbs = self.list_reimbursements()
        ledger = build_person_ledger(reimbs, profiles)
        by_key: dict[str, dict[str, Any]] = {}

        for profile in profiles:
            pkey = normalize_person_key(profile.canonical_name)
            if not pkey or pkey == "saya":
                continue
            by_key[pkey] = {
                "person_key": pkey,
                "display_name": clean_person_label(profile.canonical_name),
                "canonical_name": clean_person_label(profile.canonical_name),
                "profile_id": int(profile.id) if profile.id is not None else None,
                "aliases": list(profile.aliases),
                "notes": str(profile.notes or ""),
                "has_profile": True,
            }

        for grp in ledger["people"]:
            pkey = str(grp["person_key"])
            if not pkey or pkey == "saya":
                continue
            if pkey not in by_key:
                by_key[pkey] = {
                    "person_key": pkey,
                    "display_name": grp["display_name"],
                    "canonical_name": grp["display_name"],
                    "profile_id": grp["profile_id"],
                    "aliases": list(grp["aliases"]),
                    "notes": str(grp.get("notes") or ""),
                    "has_profile": grp["profile_id"] is not None,
                }

        if self.split_bill_repo is not None:
            for raw_p in self.split_bill_repo.list_known_participants():
                pkey, resolved_name, matched = resolve_person_identity(raw_p, profiles)
                if not pkey or pkey == "saya":
                    continue
                if pkey not in by_key:
                    display = resolved_name if matched is not None else format_neat_person_name(raw_p)
                    by_key[pkey] = {
                        "person_key": pkey,
                        "display_name": display,
                        "canonical_name": display,
                        "profile_id": int(matched.id) if (matched is not None and matched.id is not None) else None,
                        "aliases": list(matched.aliases) if matched is not None else [],
                        "notes": str(matched.notes or "") if matched is not None else "",
                        "has_profile": matched is not None,
                    }

        return sorted(by_key.values(), key=lambda item: item["display_name"].lower())

    def get_person_ledger(
        self,
        *,
        reimbursements: list[ReimbursementEntry] | None = None,
        profiles: list[PersonProfile] | None = None,
    ) -> dict[str, Any]:
        """Menghasilkan daftar grup Utang & Piutang per orang beserta saldo bersih auto-netting."""
        active_reimbs = reimbursements if reimbursements is not None else self.list_reimbursements()
        active_profiles = profiles if profiles is not None else self.list_person_profiles()
        return build_person_ledger(active_reimbs, active_profiles)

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
        total_amount: MoneyAmount,
        personal_share: MoneyAmount = 0,
        reimbursable_amount: MoneyAmount | None = None,
        split_count: int = 1,
        account_id: int | None = None,
        status: str = "open",
        settlement_account_id: int | None = None,
        settlement_date: date | str | None = None,
        due_date: date | str | None = None,
        debt_category: str = "",
        split_bill_id: int | None = None,
    ) -> ReimbursementEntry:
        """Mencatat transaksi utang, piutang, talangan, atau split bill dengan akuntansi bersih 2 arah."""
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
            due_date=due_date,
            debt_category=debt_category,
            split_bill_id=split_bill_id,
        )
        validated["counterparty"] = self._resolve_canonical_person_name(validated["counterparty"])
        tx_date: date = validated["transaction_date"]
        if validated["personal_share"] > 0:
            self._assert_date_period_is_open(
                tx_date, "mencatat porsi pribadi transaksi split bill"
            )

        if validated["category_id"] is not None:
            cat = self.category_repo.get_by_id(validated["category_id"])
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori yang dipilih tidak ditemukan atau tidak aktif.")

        if validated["account_id"] is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                err_msg = (
                    "Akun sumber dana tidak ditemukan atau tidak aktif."
                    if validated["direction"] == "receivable"
                    else "Akun tujuan pencairan tidak ditemukan atau tidak aktif."
                )
                raise ValidationError(err_msg)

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
                    split_bill_id=validated["split_bill_id"],
                )
            )
            linked_tx_id = linked_tx.id

        clean_status = "settled" if status == "settled" and settlement_account_id is not None else "open"
        clean_settle_dt = (
            validate_date_value(settlement_date, "Tanggal pelunasan")
            if (clean_status == "settled" and settlement_date is not None and str(settlement_date).strip())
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
            paid_amount=validated["reimbursable_amount"] if clean_status == "settled" else 0,
            due_date=validated["due_date"],
            debt_category=validated["debt_category"],
            split_bill_id=validated["split_bill_id"],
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
        total_amount: MoneyAmount,
        personal_share: MoneyAmount = 0,
        reimbursable_amount: MoneyAmount | None = None,
        split_count: int = 1,
        account_id: int | None = None,
        due_date: date | str | None = _KEEP_EXISTING,
        debt_category: str = _KEEP_EXISTING,
        split_bill_id: int | None = _KEEP_EXISTING,
    ) -> ReimbursementEntry:
        """Memperbarui catatan utang/piutang/talangan beserta pindah orang dan pembaruan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")

        resolved_due = existing.due_date if due_date is _KEEP_EXISTING else due_date
        resolved_debt_cat = existing.debt_category if debt_category is _KEEP_EXISTING else debt_category
        resolved_split_id = existing.split_bill_id if split_bill_id is _KEEP_EXISTING else split_bill_id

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
            due_date=resolved_due,
            debt_category=resolved_debt_cat,
            split_bill_id=resolved_split_id,
        )
        validated["counterparty"] = self._resolve_canonical_person_name(validated["counterparty"])

        if (
            to_money_decimal(getattr(existing, "paid_amount", 0)) > Decimal("0.00")
            and validated["direction"] != existing.direction
        ):
            raise ValidationError(
                "Batalkan pelunasan atau cicilan terlebih dahulu sebelum mengubah tipe Utang/Piutang."
            )

        if validated["account_id"] is not None and validated["account_id"] != existing.account_id:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(validated["account_id"])
            if acc is None or not acc.is_active:
                err_msg = (
                    "Akun sumber dana tidak ditemukan atau tidak aktif."
                    if validated["direction"] == "receivable"
                    else "Akun tujuan pencairan tidak ditemukan atau tidak aktif."
                )
                raise ValidationError(err_msg)

        tx_date: date = validated["transaction_date"]
        linked_tx_id = existing.linked_transaction_id
        tx_account_id = validated["account_id"] if validated["direction"] == "receivable" else None

        # Catatan hasil Split Bill memakai linked_transaction_id bersama untuk porsi pribadi pembuat nota;
        # edit atau pindahkan pemilik item tidak boleh mengubah atau menghapus transaksi Split Bill induk.
        old_linked_tx_acc_id: int | None = None
        if existing.split_bill_id is None:
            if validated["personal_share"] > 0 or existing.linked_transaction_id is not None:
                self._assert_date_period_is_open(tx_date, "mengubah transaksi split bill")

            if validated["personal_share"] > 0:
                tx_cat_id = validated["category_id"] or self._resolve_default_expense_category_id()
                base_desc = validated["description"] or f"Split bill ({validated['counterparty']})"
                tx_desc = f"[Porsi Split] {base_desc}"[:200]
                old_tx = self.transaction_repo.get_by_id(linked_tx_id) if linked_tx_id is not None else None
                if old_tx is not None:
                    old_linked_tx_acc_id = old_tx.account_id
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
                            split_bill_id=validated["split_bill_id"],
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
                            split_bill_id=validated["split_bill_id"],
                        )
                    )
                    linked_tx_id = new_tx.id
            elif linked_tx_id is not None:
                old_tx = self.transaction_repo.get_by_id(linked_tx_id)
                if old_tx is not None:
                    old_linked_tx_acc_id = old_tx.account_id
                self.transaction_repo.soft_delete(linked_tx_id)
                linked_tx_id = None

        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        try:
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
                    paid_amount=existing.paid_amount,
                    due_date=validated["due_date"],
                    debt_category=validated["debt_category"],
                    split_bill_id=validated["split_bill_id"],
                )
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        self._recalculate_accounts(
            existing.account_id,
            existing.settlement_account_id,
            updated.account_id,
            updated.settlement_account_id,
            old_linked_tx_acc_id,
            *payment_acc_ids,
        )
        return updated

    def add_reimbursement_payment(
        self,
        reimb_id: int,
        *,
        account_id: int,
        amount: MoneyAmount,
        payment_date: date | str | None = None,
        notes: str = "",
    ) -> ReimbursementEntry:
        """Mencatat cicilan sebagian atau pelunasan utang/piutang tanpa merusak budget harian/gaji."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan utang/piutang ini sudah berstatus Lunas.")

        validated = validate_reimbursement_payment_input(
            account_id=account_id,
            payment_date=payment_date,
            amount=amount,
            notes=notes,
        )
        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(validated["account_id"])
        if acc is None or not acc.is_active:
            raise ValidationError("Dompet/rekening pelunasan tidak ditemukan atau tidak aktif.")

        try:
            updated = reimb_repo.add_payment(
                reimb_id,
                account_id=validated["account_id"],
                payment_date=validated["payment_date"],
                amount=validated["amount"],
                notes=validated["notes"],
                settled_at=datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        self._recalculate_accounts(existing.account_id, validated["account_id"])
        return updated

    def add_reimbursement_offset_payment(
        self,
        reimb_id: int,
        *,
        amount: MoneyAmount,
        payment_date: date | str | None = None,
        notes: str = "Impas/Kompensasi",
    ) -> ReimbursementEntry:
        """Mencatat kompensasi saling potong tanpa memengaruhi saldo dompet mana pun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        if existing.status == "settled":
            raise ValidationError("Catatan utang/piutang ini sudah berstatus Lunas.")

        validated = validate_reimbursement_payment_input(
            account_id=None,
            payment_date=payment_date,
            amount=amount,
            notes=notes or "Impas/Kompensasi",
            allow_null_account=True,
        )
        try:
            updated = reimb_repo.add_payment(
                reimb_id,
                account_id=None,
                payment_date=validated["payment_date"],
                amount=validated["amount"],
                notes=validated["notes"] or "Impas/Kompensasi",
                settled_at=datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return updated

    def delete_reimbursement_payment(
        self, reimb_id: int, payment_id: int
    ) -> ReimbursementEntry:
        """Menghapus satu riwayat cicilan/pelunasan dan mengembalikan saldo dompet terkait."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan utang/piutang tidak ditemukan.")
        try:
            updated, deleted_pay = reimb_repo.delete_payment(
                reimb_id, payment_id, settled_at=datetime.now(timezone.utc)
            )
        except LookupError:
            raise
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self._recalculate_accounts(existing.account_id, deleted_pay.account_id)
        return updated

    def settle_reimbursement(
        self,
        reimb_id: int,
        *,
        settlement_account_id: int,
        settlement_date: date | str | None = None,
    ) -> ReimbursementEntry:
        """Pelunasan 1 klik sisa utang/piutang: memperbarui saldo akun tanpa dihitung sebagai pemasukan baru."""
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
            validate_date_value(settlement_date, "Tanggal pelunasan")
            if settlement_date is not None and str(settlement_date).strip()
            else get_today_wib()
        )
        settled = reimb_repo.mark_settled(
            reimb_id,
            settlement_account_id=settlement_account_id,
            settlement_date=clean_date,
            settled_at=datetime.now(timezone.utc),
        )
        self._recalculate_accounts(existing.account_id, settled.settlement_account_id)
        return settled

    def settle_person(
        self,
        *,
        person_key: str,
        mode: str = "net_settle",
        account_id: int | None = None,
        amount: MoneyAmount | None = None,
        direction: str | None = None,
        payment_date: date | str | None = None,
        notes: str = "",
        target_reimb_id: int | None = None,
    ) -> dict[str, Any]:
        """Menjalankan pelunasan bersih (auto-netting + saldo bersih), tandai impas Rp0, atau cicilan FIFO per orang."""
        reimb_repo = self._require_reimbursement_repo()
        clean_mode = str(mode or "net_settle").strip().lower()
        if clean_mode not in ("net_settle", "installment"):
            raise ValidationError("Mode pelunasan per orang harus 'net_settle' atau 'installment'.")

        profiles = self.list_person_profiles()
        ledger = self.get_person_ledger(profiles=profiles)
        direct_key = normalize_person_key(person_key)
        resolved_key, _, _ = resolve_person_identity(person_key, profiles)
        group = next(
            (g for g in ledger["people"] if g["person_key"] in (direct_key, resolved_key)),
            None,
        )
        if group is None:
            raise LookupError("Data utang/piutang untuk orang tersebut tidak ditemukan.")

        active_entries = [
            r
            for r in group["items"]
            if r.status in ("open", "partial") and reimbursement_remaining_decimal(r) > Decimal("0.00")
        ]
        if not active_entries:
            raise ValidationError(
                f"Seluruh catatan untuk {group['display_name']} sudah berstatus Lunas."
            )

        clean_date = (
            validate_date_value(payment_date, "Tanggal pembayaran")
            if payment_date is not None and str(payment_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)
        now_utc = datetime.now(timezone.utc)

        active_receivables = [r for r in active_entries if r.direction == "receivable"]
        active_payables = [r for r in active_entries if r.direction == "payable"]
        rec_total_d = sum((reimbursement_remaining_decimal(r) for r in active_receivables), Decimal("0.00"))
        pay_total_d = sum((reimbursement_remaining_decimal(r) for r in active_payables), Decimal("0.00"))
        saldo_d = rec_total_d - pay_total_d
        offset_d = min(rec_total_d, pay_total_d)

        affected_accounts: set[int] = set()
        allocations: list[dict[str, Any]] = []

        def _allocate_fifo(
            items_pool: list[ReimbursementEntry],
            target_total_d: Decimal,
            pay_acc_id: int | None,
            pay_note: str,
        ) -> None:
            remaining_to_apply = target_total_d
            for item in items_pool:
                if remaining_to_apply <= Decimal("0.00"):
                    break
                if item.id is None:
                    continue
                fresh = reimb_repo.get_by_id(int(item.id))
                if fresh is None or fresh.status == "settled":
                    continue
                item_rem_d = reimbursement_remaining_decimal(fresh)
                chunk_d = min(item_rem_d, remaining_to_apply)
                if chunk_d <= Decimal("0.00"):
                    continue
                reimb_repo.add_payment(
                    int(item.id),
                    account_id=pay_acc_id,
                    payment_date=clean_date,
                    amount=to_money_number(chunk_d),
                    notes=pay_note,
                    settled_at=now_utc,
                )
                allocations.append(
                    {
                        "reimbursement_id": int(item.id),
                        "direction": item.direction,
                        "amount": to_money_number(chunk_d),
                        "is_offset": pay_acc_id is None,
                    }
                )
                remaining_to_apply -= chunk_d
                if fresh.account_id is not None:
                    affected_accounts.add(int(fresh.account_id))
            if pay_acc_id is not None:
                affected_accounts.add(int(pay_acc_id))

        if clean_mode == "net_settle":
            resolved_acc_id: int | None = None
            if saldo_d != Decimal("0.00"):
                if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
                    raise ValidationError("Pilih dompet aktif untuk memproses pelunasan bersih.")
                if self.account_repo is None:
                    raise ValidationError("Repository akun belum tersedia.")
                acc = self.account_repo.get_by_id(account_id)
                if acc is None or not acc.is_active:
                    raise ValidationError("Dompet pelunasan tidak ditemukan atau tidak aktif.")
                resolved_acc_id = account_id

            if offset_d > Decimal("0.00"):
                offset_note = (
                    clean_notes
                    if (clean_notes and saldo_d == Decimal("0.00"))
                    else f"Impas/Kompensasi ({group['display_name']})"
                )
                _allocate_fifo(active_receivables, offset_d, None, offset_note)
                _allocate_fifo(active_payables, offset_d, None, offset_note)

            cash_settled_d = Decimal("0.00")
            if saldo_d > Decimal("0.00") and resolved_acc_id is not None:
                cash_note = clean_notes or f"Pelunasan bersih dari {group['display_name']}"
                _allocate_fifo(active_receivables, saldo_d, resolved_acc_id, cash_note)
                cash_settled_d = saldo_d
            elif saldo_d < Decimal("0.00") and resolved_acc_id is not None:
                cash_note = clean_notes or f"Pelunasan bersih ke {group['display_name']}"
                _allocate_fifo(active_payables, abs(saldo_d), resolved_acc_id, cash_note)
                cash_settled_d = abs(saldo_d)

            self._recalculate_accounts(*affected_accounts)
            return {
                "person_key": group["person_key"],
                "display_name": group["display_name"],
                "mode": "net_settle",
                "offset_amount": to_money_number(offset_d),
                "cash_amount": to_money_number(cash_settled_d),
                "net_direction": group["net_direction"],
                "allocations": allocations,
            }

        # Mode cicilan parsial (installment)
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
            raise ValidationError("Pilih dompet aktif untuk mencatat cicilan.")
        if self.account_repo is None:
            raise ValidationError("Repository akun belum tersedia.")
        acc = self.account_repo.get_by_id(account_id)
        if acc is None or not acc.is_active:
            raise ValidationError("Dompet cicilan tidak ditemukan atau tidak aktif.")
        clean_amount = validate_rupiah_amount(amount, "Nominal cicilan", allow_zero=False)
        amount_d = to_money_decimal(clean_amount)

        if target_reimb_id is not None:
            target_entry = next((r for r in active_entries if r.id == target_reimb_id), None)
            if target_entry is None:
                raise ValidationError("Item tagihan yang dipilih tidak ditemukan pada daftar aktif orang ini.")
            updated_entry = self.add_reimbursement_payment(
                target_reimb_id,
                account_id=account_id,
                amount=clean_amount,
                payment_date=clean_date,
                notes=clean_notes or f"Cicilan item ({group['display_name']})",
            )
            return {
                "person_key": group["person_key"],
                "display_name": group["display_name"],
                "mode": "installment",
                "offset_amount": 0,
                "cash_amount": clean_amount,
                "net_direction": updated_entry.direction,
                "allocations": [
                    {
                        "reimbursement_id": target_reimb_id,
                        "direction": updated_entry.direction,
                        "amount": clean_amount,
                        "is_offset": False,
                    }
                ],
            }

        clean_dir = str(direction or "").strip().lower()
        if clean_dir in ("receivable", "payable"):
            target_dir = clean_dir
        elif saldo_d > Decimal("0.00"):
            target_dir = "receivable"
        elif saldo_d < Decimal("0.00"):
            target_dir = "payable"
        else:
            raise ValidationError(
                "Saldo bersih sedang Impas (Rp0). Gunakan 'Tandai Impas (Rp0)' atau pilih item spesifik."
            )

        target_pool = active_receivables if target_dir == "receivable" else active_payables
        max_pool_d = sum((reimbursement_remaining_decimal(r) for r in target_pool), Decimal("0.00"))
        if max_pool_d <= Decimal("0.00"):
            side_label = "piutang" if target_dir == "receivable" else "utang"
            raise ValidationError(f"Tidak ada sisa {side_label} aktif untuk {group['display_name']}.")
        if amount_d > max_pool_d + Decimal("0.005"):
            raise ValidationError(
                f"Nominal cicilan ({to_money_number(amount_d)}) melebihi total sisa aktif ({to_money_number(max_pool_d)})."
            )

        inst_note = clean_notes or (
            f"Terima cicilan ({group['display_name']})"
            if target_dir == "receivable"
            else f"Bayar cicilan ({group['display_name']})"
        )
        _allocate_fifo(target_pool, amount_d, account_id, inst_note)
        self._recalculate_accounts(*affected_accounts)
        return {
            "person_key": group["person_key"],
            "display_name": group["display_name"],
            "mode": "installment",
            "offset_amount": 0,
            "cash_amount": clean_amount,
            "net_direction": target_dir,
            "allocations": allocations,
        }

    def merge_persons(
        self,
        *,
        source_names: list[str],
        target_name: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Menggabungkan beberapa nama panggilan ke 1 nama utama sekaligus menyimpannya sebagai alias permanen."""
        reimb_repo = self._require_reimbursement_repo()
        clean_target = clean_person_label(target_name)
        if not clean_target:
            raise ValidationError("Nama target penggabungan wajib diisi.")
        if normalize_person_key(clean_target) == "saya":
            raise ValidationError("Nama 'Saya' tidak dapat dipakai sebagai target penggabungan.")
        if not isinstance(source_names, list) or not source_names:
            raise ValidationError("Pilih minimal 1 nama sumber yang akan digabungkan.")

        profiles = self.list_person_profiles()
        target_key_input = normalize_person_key(clean_target)
        target_profile = next(
            (
                p
                for p in profiles
                if normalize_person_key(p.canonical_name) == target_key_input
                or any(normalize_person_key(a) == target_key_input for a in p.aliases)
            ),
            None,
        )
        final_canonical = (
            target_profile.canonical_name
            if target_profile is not None
            else format_neat_person_name(clean_target)
        )
        final_key = normalize_person_key(final_canonical)

        source_keys_set: set[str] = {target_key_input, final_key}
        collected_aliases: list[str] = []
        seen_alias_keys: set[str] = {final_key}
        absorbed_profile_ids: list[int] = []
        note_parts: list[str] = []

        if target_profile is not None:
            for existing_a in target_profile.aliases:
                ak = normalize_person_key(existing_a)
                if ak and ak not in seen_alias_keys:
                    seen_alias_keys.add(ak)
                    collected_aliases.append(existing_a)
            if target_profile.notes:
                note_parts.append(target_profile.notes)

        for raw_src in source_names:
            src_label = clean_person_label(raw_src)
            src_key = normalize_person_key(src_label)
            if not src_key:
                continue
            if src_key == "saya":
                raise ValidationError("Nama 'Saya' tidak dapat digabungkan.")
            source_keys_set.add(src_key)
            if src_key not in seen_alias_keys:
                seen_alias_keys.add(src_key)
                collected_aliases.append(src_label)

            matched_src = next(
                (
                    p
                    for p in profiles
                    if normalize_person_key(p.canonical_name) == src_key
                    or any(normalize_person_key(a) == src_key for a in p.aliases)
                ),
                None,
            )
            if matched_src is not None and (target_profile is None or matched_src.id != target_profile.id):
                if matched_src.id is not None and matched_src.id not in absorbed_profile_ids:
                    absorbed_profile_ids.append(int(matched_src.id))
                m_canon_key = normalize_person_key(matched_src.canonical_name)
                if m_canon_key:
                    source_keys_set.add(m_canon_key)
                if m_canon_key and m_canon_key not in seen_alias_keys:
                    seen_alias_keys.add(m_canon_key)
                    collected_aliases.append(matched_src.canonical_name)
                for ma in matched_src.aliases:
                    mak = normalize_person_key(ma)
                    if mak:
                        source_keys_set.add(mak)
                    if mak and mak not in seen_alias_keys:
                        seen_alias_keys.add(mak)
                        collected_aliases.append(ma)
                if matched_src.notes and matched_src.notes not in note_parts:
                    note_parts.append(matched_src.notes)

        final_notes = (
            validate_description(notes)
            if notes is not None
            else (" | ".join(note_parts)[:200] if note_parts else "")
        )

        saved_profile: PersonProfile | None = None
        if self.person_profile_repo is not None:
            for old_pid in absorbed_profile_ids:
                self.person_profile_repo.delete(old_pid)
            if target_profile is not None and target_profile.id is not None:
                saved_profile = self.person_profile_repo.update(
                    PersonProfile(
                        id=int(target_profile.id),
                        canonical_name=final_canonical,
                        normalized_key=final_key,
                        aliases=collected_aliases,
                        notes=final_notes,
                        created_at=target_profile.created_at,
                    )
                )
            else:
                saved_profile = self.person_profile_repo.create(
                    PersonProfile(
                        id=None,
                        canonical_name=final_canonical,
                        normalized_key=final_key,
                        aliases=collected_aliases,
                        notes=final_notes,
                    )
                )

        source_keys = sorted(source_keys_set)
        updated_reimbs = reimb_repo.rename_counterparties(source_keys, final_canonical)
        updated_splits = (
            self.split_bill_repo.rename_participants(source_keys, final_canonical)
            if self.split_bill_repo is not None
            else 0
        )
        return {
            "target_name": final_canonical,
            "person_key": final_key,
            "aliases": collected_aliases,
            "profile": saved_profile,
            "updated_reimbursements": updated_reimbs,
            "updated_split_bills": updated_splits,
        }

    def unsettle_reimbursement(self, reimb_id: int) -> ReimbursementEntry:
        """Mengembalikan utang/piutang ke Belum Lunas dan memulihkan saldo seluruh akun cicilan."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            raise LookupError("Catatan talangan tidak ditemukan.")
        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        old_settle_acc = existing.settlement_account_id
        reopened = reimb_repo.mark_open(reimb_id)
        self._recalculate_accounts(existing.account_id, old_settle_acc, *payment_acc_ids)
        return reopened

    def delete_reimbursement(self, reimb_id: int) -> bool:
        """Menghapus catatan talangan beserta transaksi porsi pribadinya dan memulihkan saldo akun."""
        reimb_repo = self._require_reimbursement_repo()
        existing = reimb_repo.get_by_id(reimb_id)
        if existing is None:
            return False
        payment_acc_ids = [
            p.account_id for p in getattr(existing, "payments", []) if p.account_id is not None
        ]
        linked_tx_acc_id: int | None = None
        if existing.linked_transaction_id is not None and existing.split_bill_id is None:
            linked = self.transaction_repo.get_by_id(existing.linked_transaction_id)
            if linked is not None:
                self._assert_date_period_is_open(
                    linked.transaction_date, "menghapus transaksi split bill"
                )
                linked_tx_acc_id = linked.account_id
                self.transaction_repo.soft_delete(existing.linked_transaction_id)
        deleted = reimb_repo.soft_delete(reimb_id)
        if deleted:
            dead_parent_acc_id: int | None = None
            if existing.split_bill_id is not None and self.split_bill_repo is not None:
                parent_sb = self.split_bill_repo.get_by_id(existing.split_bill_id)
                if parent_sb is not None:
                    parent_tx_dead = (
                        to_money_decimal(parent_sb.personal_share) > Decimal("0.00")
                        and parent_sb.linked_transaction_id is not None
                        and self.transaction_repo.get_by_id(parent_sb.linked_transaction_id, include_deleted=False)
                        is None
                    )
                    if parent_tx_dead:
                        has_remaining_child = any(
                            r.split_bill_id == existing.split_bill_id
                            for r in reimb_repo.list_all(include_deleted=False)
                        )
                        if not has_remaining_child:
                            dead_parent_acc_id = parent_sb.account_id
                            self.split_bill_repo.soft_delete(existing.split_bill_id)
            self._recalculate_accounts(
                existing.account_id,
                existing.settlement_account_id,
                linked_tx_acc_id,
                dead_parent_acc_id,
                *payment_acc_ids,
            )
        return deleted

    # ------------------------------------------------------------------
    # Split Bill ala GoPay (Per Item + Pajak/Service/Diskon + Akuntansi Jujur)
    # ------------------------------------------------------------------
    def _require_split_bill_repo(self) -> SplitBillRepository:
        if self.split_bill_repo is None:
            raise RuntimeError("Repository Split Bill belum dikonfigurasi pada BudgetControlService.")
        return self.split_bill_repo

    def list_split_bills(self, *, include_deleted: bool = False) -> list[SplitBill]:
        if self.split_bill_repo is None:
            return []
        return self.split_bill_repo.list_all(include_deleted=include_deleted)

    def get_split_bill(self, split_bill_id: int) -> SplitBill | None:
        if self.split_bill_repo is None:
            return None
        return self.split_bill_repo.get_by_id(split_bill_id)

    def list_split_bill_participants(self) -> list[str]:
        if (
            self.split_bill_repo is None
            and self.person_profile_repo is None
            and self.reimbursement_repo is None
        ):
            return []
        return [p["display_name"] for p in self.list_known_people()]

    def _prepare_split_bill_payload(
        self,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Memvalidasi input dan menghitung porsi eksak Split Bill untuk create maupun update."""
        profiles = self.list_person_profiles()
        tx_date = validate_date_value(transaction_date, "Tanggal Split Bill")
        clean_merchant = str(merchant or "").strip()[:100]
        if not clean_merchant:
            raise ValidationError("Nama merchant atau judul Split Bill wajib diisi.")
        if not isinstance(items, list) or not items:
            raise ValidationError("Tambahkan minimal 1 item untuk membuat Split Bill.")

        clean_payer_type = str(payer_type or "self").strip().lower()
        if clean_payer_type not in ("self", "other"):
            raise ValidationError("Tipe pembayar Split Bill harus 'self' (Saya) atau 'other' (Orang Lain).")

        clean_participants: list[str] = []
        seen_part_keys: set[str] = set()
        for raw_p in (participants or []):
            resolved_p = self._resolve_canonical_person_name(str(raw_p)[:60], profiles=profiles)
            pkey = normalize_person_key(resolved_p)
            if resolved_p and pkey and pkey not in seen_part_keys:
                seen_part_keys.add(pkey)
                clean_participants.append("Saya" if pkey == "saya" else resolved_p[:60])
        if not clean_participants:
            clean_participants = ["Saya"]
        if clean_payer_type == "self" and not any(p.lower() == "saya" for p in clean_participants):
            clean_participants.insert(0, "Saya")

        if clean_payer_type == "self":
            resolved_payer_name = "Saya"
            if account_id is None:
                raise ValidationError("Pilih dompet/rekening sumber yang dipakai membayar struk.")
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet/rekening pembayar tidak ditemukan atau tidak aktif.")
            resolved_account_id: int | None = account_id
        else:
            resolved_payer_name = self._resolve_canonical_person_name(
                str(payer_name or "")[:80],
                profiles=profiles,
            )
            if not resolved_payer_name or resolved_payer_name.lower() == "saya":
                non_self = next((p for p in clean_participants if p.lower() != "saya"), "")
                if not non_self:
                    raise ValidationError("Pilih atau isi nama teman yang membayar struk duluan.")
                resolved_payer_name = non_self
            resolved_account_id = None

        resolved_cat_id = category_id
        if resolved_cat_id is not None:
            cat = self.category_repo.get_by_id(resolved_cat_id)
            if cat is None or not cat.is_active:
                raise ValidationError("Kategori pengeluaran tidak ditemukan atau tidak aktif.")
        else:
            resolved_cat_id = self._resolve_default_expense_category_id()

        clean_tax = validate_rupiah_amount(tax_amount or 0, "Pajak", allow_zero=True)
        clean_service = validate_rupiah_amount(service_amount or 0, "Biaya layanan", allow_zero=True)
        clean_fee = validate_rupiah_amount(fee_amount or 0, "Ongkir / biaya tambahan", allow_zero=True)
        clean_discount = validate_rupiah_amount(discount_amount or 0, "Diskon", allow_zero=True)
        clean_notes = validate_description(notes)
        clean_dest_info = str(destination_account_info or "").strip()[:160]
        clean_due = (
            validate_date_value(due_date, "Tanggal jatuh tempo")
            if due_date is not None and str(due_date).strip()
            else None
        )

        normalized_items: list[SplitBillItem] = []
        calc_items_input: list[dict[str, Any]] = []
        for idx, raw_item in enumerate(items, start=1):
            it_name = str(raw_item.get("item_name") or raw_item.get("name") or "").strip()[:120]
            if not it_name:
                raise ValidationError(f"Nama item ke-{idx} tidak boleh kosong.")
            try:
                raw_qty = float(raw_item.get("qty", 1) or 1)
            except (TypeError, ValueError) as exc:
                raise ValidationError(f"Qty item '{it_name}' tidak valid.") from exc
            if raw_qty <= 0:
                raise ValidationError(f"Qty item '{it_name}' harus lebih dari 0.")

            raw_unit = raw_item.get("unit_price")
            raw_sub = raw_item.get("subtotal") if raw_item.get("subtotal") is not None else raw_item.get("amount")
            unit_amt = validate_rupiah_amount(raw_unit or 0, f"Harga satuan {it_name}", allow_zero=True)
            if raw_sub is not None and str(raw_sub).strip() != "":
                sub_amt = validate_rupiah_amount(raw_sub, f"Subtotal {it_name}", allow_zero=False)
                if unit_amt == 0 and raw_qty > 0:
                    unit_amt = to_money_number(to_money_decimal(sub_amt) / Decimal(str(raw_qty)))
            else:
                sub_amt = to_money_number(to_money_decimal(unit_amt) * Decimal(str(raw_qty)))
                if to_money_decimal(sub_amt) <= Decimal("0.00"):
                    raise ValidationError(f"Harga item '{it_name}' harus lebih besar dari Rp0.")

            assignments = raw_item.get("assignments") or raw_item.get("assigned_to") or []
            norm_assign: list[dict[str, Any]] = []
            assign_idx_by_key: dict[str, int] = {}
            for entry in assignments:
                if isinstance(entry, str) and entry.strip():
                    raw_p_name = entry.strip()[:60]
                    q_num = 1.0
                elif isinstance(entry, dict):
                    raw_p_name = str(entry.get("participant") or entry.get("name") or "").strip()[:60]
                    if not raw_p_name:
                        continue
                    q_val = entry.get("qty", 1)
                    try:
                        q_num = float(q_val) if q_val is not None else 1.0
                    except (TypeError, ValueError):
                        q_num = 1.0
                    if q_num <= 0:
                        q_num = 1.0
                else:
                    continue

                resolved_assign_name = self._resolve_canonical_person_name(
                    raw_p_name, profiles=profiles
                )[:60]
                akey = normalize_person_key(resolved_assign_name)
                if not resolved_assign_name or not akey:
                    continue
                if akey == "saya":
                    resolved_assign_name = "Saya"
                if akey not in seen_part_keys:
                    seen_part_keys.add(akey)
                    clean_participants.append(resolved_assign_name)
                if akey in assign_idx_by_key:
                    existing_a = norm_assign[assign_idx_by_key[akey]]
                    existing_a["qty"] = round(float(existing_a["qty"]) + q_num, 4)
                else:
                    assign_idx_by_key[akey] = len(norm_assign)
                    norm_assign.append({"participant": resolved_assign_name, "qty": q_num})
            if not norm_assign:
                raise ValidationError(
                    f"Pilih minimal 1 orang untuk item '{it_name}' agar tagihan bisa dibagi."
                )

            item_dict = {
                "item_name": it_name,
                "qty": raw_qty,
                "unit_price": unit_amt,
                "subtotal": sub_amt,
                "assignments": norm_assign,
            }
            calc_items_input.append(item_dict)
            normalized_items.append(
                SplitBillItem(
                    id=None,
                    split_bill_id=None,
                    item_name=it_name,
                    qty=raw_qty,
                    unit_price=unit_amt,
                    subtotal=sub_amt,
                    assignments=norm_assign,
                )
            )

        try:
            computed = calculate_split_bill_shares(
                items=calc_items_input,
                participants=clean_participants,
                tax_amount=clean_tax,
                service_amount=clean_service,
                fee_amount=clean_fee,
                discount_amount=clean_discount,
                distribution_mode=distribution_mode,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        grand_total = computed["grand_total"]
        if to_money_decimal(grand_total) <= Decimal("0.00"):
            raise ValidationError("Total akhir Split Bill harus lebih besar dari Rp0.")

        return {
            "tx_date": tx_date,
            "clean_merchant": clean_merchant,
            "clean_payer_type": clean_payer_type,
            "resolved_payer_name": resolved_payer_name,
            "resolved_account_id": resolved_account_id,
            "resolved_cat_id": resolved_cat_id,
            "clean_notes": clean_notes,
            "clean_dest_info": clean_dest_info,
            "clean_due": clean_due,
            "normalized_items": normalized_items,
            "computed": computed,
            "grand_total": grand_total,
            "personal_share": computed["personal_share"],
        }

    def create_split_bill(
        self,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Menyimpan Split Bill per item beserta akuntansi budget, dompet, dan Buku Utang/Piutang."""
        sb_repo = self._require_split_bill_repo()
        reimb_repo = self._require_reimbursement_repo()
        prep = self._prepare_split_bill_payload(
            transaction_date=transaction_date,
            merchant=merchant,
            items=items,
            participants=participants,
            category_id=category_id,
            payer_type=payer_type,
            payer_name=payer_name,
            account_id=account_id,
            tax_amount=tax_amount,
            service_amount=service_amount,
            fee_amount=fee_amount,
            discount_amount=discount_amount,
            distribution_mode=distribution_mode,
            destination_account_info=destination_account_info,
            notes=notes,
            due_date=due_date,
        )
        tx_date: date = prep["tx_date"]
        clean_merchant: str = prep["clean_merchant"]
        clean_payer_type: str = prep["clean_payer_type"]
        resolved_payer_name: str = prep["resolved_payer_name"]
        resolved_account_id: int | None = prep["resolved_account_id"]
        resolved_cat_id: int = prep["resolved_cat_id"]
        clean_notes: str = prep["clean_notes"]
        clean_dest_info: str = prep["clean_dest_info"]
        clean_due: date | None = prep["clean_due"]
        normalized_items: list[SplitBillItem] = prep["normalized_items"]
        computed: dict[str, Any] = prep["computed"]
        grand_total = prep["grand_total"]
        personal_share = prep["personal_share"]

        if to_money_decimal(personal_share) > Decimal("0.00"):
            self._assert_date_period_is_open(
                tx_date, "mencatat porsi pribadi Split Bill"
            )

        linked_tx_id: int | None = None
        if to_money_decimal(personal_share) > Decimal("0.00"):
            payer_suffix = "" if clean_payer_type == "self" else f" (Bayar: {resolved_payer_name})"
            tx_desc = f"[Split Bill] {clean_merchant}{payer_suffix}"[:200]
            linked_tx = self.transaction_repo.create(
                Transaction(
                    id=None,
                    transaction_date=tx_date,
                    transaction_type="expense",
                    amount=personal_share,
                    category_id=resolved_cat_id,
                    description=tx_desc,
                    is_reward=False,
                    is_complete=True,
                    account_id=resolved_account_id,
                )
            )
            linked_tx_id = linked_tx.id

        sb_model = SplitBill(
            id=None,
            transaction_date=tx_date,
            merchant=clean_merchant,
            category_id=resolved_cat_id,
            payer_type=clean_payer_type,
            payer_name=resolved_payer_name,
            account_id=resolved_account_id,
            subtotal=computed["subtotal"],
            tax_amount=computed["tax_amount"],
            service_amount=computed["service_amount"],
            fee_amount=computed["fee_amount"],
            discount_amount=computed["discount_amount"],
            grand_total=grand_total,
            personal_share=personal_share,
            distribution_mode=computed["distribution_mode"],
            participants=list(computed["participants"]),
            shares=list(computed["shares"]),
            linked_transaction_id=linked_tx_id,
            destination_account_info=clean_dest_info,
            notes=clean_notes,
            items=normalized_items,
        )
        created_sb = sb_repo.create(sb_model)

        if linked_tx_id is not None and created_sb.id is not None:
            existing_tx = self.transaction_repo.get_by_id(linked_tx_id)
            if existing_tx is not None:
                existing_tx.split_bill_id = created_sb.id
                self.transaction_repo.update(existing_tx)

        created_debts: list[ReimbursementEntry] = []
        if clean_payer_type == "self":
            for share in computed["shares"]:
                participant_name = str(share.get("participant") or "").strip()
                share_total = to_money_number(share.get("total") or 0)
                if not participant_name or participant_name.lower() == "saya":
                    continue
                if to_money_decimal(share_total) <= Decimal("0.00"):
                    continue
                rec_entry = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction="receivable",
                        transaction_date=tx_date,
                        counterparty=participant_name,
                        description=f"Split Bill {clean_merchant}"[:200],
                        category_id=resolved_cat_id,
                        total_amount=share_total,
                        personal_share=0,
                        reimbursable_amount=share_total,
                        split_count=max(1, len(computed["participants"])),
                        account_id=resolved_account_id,
                        linked_transaction_id=linked_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=created_sb.id,
                    )
                )
                created_debts.append(rec_entry)
        else:
            if to_money_decimal(personal_share) > Decimal("0.00"):
                pay_entry = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction="payable",
                        transaction_date=tx_date,
                        counterparty=resolved_payer_name,
                        description=f"Utang Split Bill {clean_merchant}"[:200],
                        category_id=resolved_cat_id,
                        total_amount=personal_share,
                        personal_share=0,
                        reimbursable_amount=personal_share,
                        split_count=max(1, len(computed["participants"])),
                        account_id=None,
                        linked_transaction_id=linked_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=created_sb.id,
                    )
                )
                created_debts.append(pay_entry)

        self._recalculate_accounts(resolved_account_id)
        return {
            "split_bill": created_sb,
            "reimbursements": created_debts,
        }

    def update_split_bill(
        self,
        split_bill_id: int,
        *,
        transaction_date: date | str,
        merchant: str,
        items: list[dict[str, Any]],
        participants: list[str],
        category_id: int | None = None,
        payer_type: str = "self",
        payer_name: str = "Saya",
        account_id: int | None = None,
        tax_amount: MoneyAmount = 0,
        service_amount: MoneyAmount = 0,
        fee_amount: MoneyAmount = 0,
        discount_amount: MoneyAmount = 0,
        distribution_mode: str = "proportional",
        destination_account_info: str = "",
        notes: str = "",
        due_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Memperbarui Split Bill beserta porsi pribadi & seluruh Talangan/Piutang secara atomik."""
        sb_repo = self._require_split_bill_repo()
        reimb_repo = self._require_reimbursement_repo()
        existing = sb_repo.get_by_id(split_bill_id)
        if existing is None:
            raise LookupError("Catatan Split Bill tidak ditemukan.")

        prep = self._prepare_split_bill_payload(
            transaction_date=transaction_date,
            merchant=merchant,
            items=items,
            participants=participants,
            category_id=category_id,
            payer_type=payer_type,
            payer_name=payer_name,
            account_id=account_id,
            tax_amount=tax_amount,
            service_amount=service_amount,
            fee_amount=fee_amount,
            discount_amount=discount_amount,
            distribution_mode=distribution_mode,
            destination_account_info=destination_account_info,
            notes=notes,
            due_date=due_date,
        )
        tx_date: date = prep["tx_date"]
        clean_merchant: str = prep["clean_merchant"]
        clean_payer_type: str = prep["clean_payer_type"]
        resolved_payer_name: str = prep["resolved_payer_name"]
        resolved_account_id: int | None = prep["resolved_account_id"]
        resolved_cat_id: int = prep["resolved_cat_id"]
        clean_notes: str = prep["clean_notes"]
        clean_dest_info: str = prep["clean_dest_info"]
        clean_due: date | None = prep["clean_due"]
        normalized_items: list[SplitBillItem] = prep["normalized_items"]
        computed: dict[str, Any] = prep["computed"]
        grand_total = prep["grand_total"]
        personal_share = prep["personal_share"]

        # Kumpulkan seluruh transaksi porsi pribadi tertaut di SEMUA tanggal
        linked_txs: list[Transaction] = []
        seen_tx_ids: set[int] = set()
        if existing.linked_transaction_id is not None:
            tx_obj = self.transaction_repo.get_by_id(existing.linked_transaction_id, include_deleted=False)
            if tx_obj is not None and tx_obj.id is not None:
                linked_txs.append(tx_obj)
                seen_tx_ids.add(tx_obj.id)
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1), date(2100, 12, 31), include_deleted=False
        )
        for tx_obj in all_txs:
            if tx_obj.id is not None and tx_obj.split_bill_id == split_bill_id and tx_obj.id not in seen_tx_ids:
                linked_txs.append(tx_obj)
                seen_tx_ids.add(tx_obj.id)

        old_linked_ids = set(seen_tx_ids)
        if existing.linked_transaction_id is not None:
            old_linked_ids.add(existing.linked_transaction_id)

        # Kumpulkan seluruh catatan Utang/Piutang anak yang tertaut
        existing_children: list[ReimbursementEntry] = []
        for reimb in reimb_repo.list_all(include_deleted=False):
            if reimb.id is None:
                continue
            if reimb.split_bill_id == split_bill_id or (
                reimb.linked_transaction_id is not None and reimb.linked_transaction_id in old_linked_ids
            ):
                existing_children.append(reimb)

        # Pastikan periode lama & baru masih terbuka
        for old_tx in linked_txs:
            self._assert_date_period_is_open(
                old_tx.transaction_date, "mengubah transaksi Split Bill"
            )
        if to_money_decimal(personal_share) > Decimal("0.00"):
            self._assert_date_period_is_open(
                tx_date, "mengubah porsi pribadi Split Bill"
            )

        # Susun target daftar utang/piutang baru & validasi keamanan cicilan sebelum mutasi apa pun
        desired_debts: list[dict[str, Any]] = []
        if clean_payer_type == "self":
            for share in computed["shares"]:
                participant_name = str(share.get("participant") or "").strip()
                share_total = to_money_number(share.get("total") or 0)
                if not participant_name or participant_name.lower() == "saya":
                    continue
                if to_money_decimal(share_total) <= Decimal("0.00"):
                    continue
                desired_debts.append(
                    {
                        "direction": "receivable",
                        "counterparty": participant_name,
                        "description": f"Split Bill {clean_merchant}"[:200],
                        "amount": share_total,
                        "account_id": resolved_account_id,
                    }
                )
        elif to_money_decimal(personal_share) > Decimal("0.00"):
            desired_debts.append(
                {
                    "direction": "payable",
                    "counterparty": resolved_payer_name,
                    "description": f"Utang Split Bill {clean_merchant}"[:200],
                    "amount": personal_share,
                    "account_id": None,
                }
            )

        available_children = list(existing_children)
        matched_pairs: list[tuple[ReimbursementEntry | None, dict[str, Any]]] = []
        for target in desired_debts:
            t_key = normalize_person_key(target["counterparty"])
            found_idx: int | None = None
            for idx_c, cand in enumerate(available_children):
                if (
                    cand.direction == target["direction"]
                    and normalize_person_key(cand.counterparty) == t_key
                ):
                    found_idx = idx_c
                    break
            matched_child = available_children.pop(found_idx) if found_idx is not None else None
            if matched_child is not None:
                paid_d = to_money_decimal(getattr(matched_child, "paid_amount", 0))
                if paid_d > Decimal("0.00") and to_money_decimal(target["amount"]) < paid_d - Decimal("0.005"):
                    raise ValidationError(
                        f"Nominal baru porsi {target['counterparty']} tidak boleh lebih kecil daripada total yang sudah dibayar."
                    )
            matched_pairs.append((matched_child, target))

        for unmatched in available_children:
            if to_money_decimal(getattr(unmatched, "paid_amount", 0)) > Decimal("0.00"):
                raise ValidationError(
                    f"Batalkan cicilan/pelunasan untuk {unmatched.counterparty} terlebih dahulu "
                    "sebelum menghapus peserta atau mengubah pembayar Split Bill."
                )

        touched_acc_ids: list[int | None] = [existing.account_id, resolved_account_id]
        for tx_obj in linked_txs:
            touched_acc_ids.append(tx_obj.account_id)
        for child in existing_children:
            touched_acc_ids.append(child.account_id)
            touched_acc_ids.append(child.settlement_account_id)
            touched_acc_ids.extend(
                p.account_id for p in getattr(child, "payments", []) if p.account_id is not None
            )

        # 1. Perbarui / buat / hapus transaksi porsi pribadi
        primary_tx_id: int | None = None
        if to_money_decimal(personal_share) > Decimal("0.00"):
            payer_suffix = "" if clean_payer_type == "self" else f" (Bayar: {resolved_payer_name})"
            tx_desc = f"[Split Bill] {clean_merchant}{payer_suffix}"[:200]
            if linked_txs:
                primary_tx = linked_txs[0]
                assert primary_tx.id is not None
                saved_tx = self.transaction_repo.update(
                    Transaction(
                        id=primary_tx.id,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=personal_share,
                        category_id=resolved_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=resolved_account_id,
                        idempotency_hash=primary_tx.idempotency_hash,
                        locked_pocket_id=None,
                        split_bill_id=split_bill_id,
                    )
                )
                primary_tx_id = saved_tx.id
                for extra_tx in linked_txs[1:]:
                    if extra_tx.id is not None:
                        self.transaction_repo.soft_delete(extra_tx.id)
            else:
                new_tx = self.transaction_repo.create(
                    Transaction(
                        id=None,
                        transaction_date=tx_date,
                        transaction_type="expense",
                        amount=personal_share,
                        category_id=resolved_cat_id,
                        description=tx_desc,
                        is_reward=False,
                        is_complete=True,
                        account_id=resolved_account_id,
                        split_bill_id=split_bill_id,
                    )
                )
                primary_tx_id = new_tx.id
        else:
            for old_tx in linked_txs:
                if old_tx.id is not None:
                    self.transaction_repo.soft_delete(old_tx.id)
            primary_tx_id = None

        # 2. Perbarui induk Split Bill + items
        updated_sb = sb_repo.update(
            SplitBill(
                id=split_bill_id,
                transaction_date=tx_date,
                merchant=clean_merchant,
                category_id=resolved_cat_id,
                payer_type=clean_payer_type,
                payer_name=resolved_payer_name,
                account_id=resolved_account_id,
                subtotal=computed["subtotal"],
                tax_amount=computed["tax_amount"],
                service_amount=computed["service_amount"],
                fee_amount=computed["fee_amount"],
                discount_amount=computed["discount_amount"],
                grand_total=grand_total,
                personal_share=personal_share,
                distribution_mode=computed["distribution_mode"],
                participants=list(computed["participants"]),
                shares=list(computed["shares"]),
                linked_transaction_id=primary_tx_id,
                destination_account_info=clean_dest_info,
                notes=clean_notes,
                items=normalized_items,
            )
        )

        # 3. Sinkronkan seluruh catatan Talangan / Piutang / Utang anak
        split_count = max(1, len(computed["participants"]))
        active_debts: list[ReimbursementEntry] = []
        for matched_child, target in matched_pairs:
            if matched_child is not None and matched_child.id is not None:
                updated_child = reimb_repo.update(
                    ReimbursementEntry(
                        id=matched_child.id,
                        direction=target["direction"],
                        transaction_date=tx_date,
                        counterparty=target["counterparty"],
                        description=target["description"],
                        category_id=resolved_cat_id,
                        total_amount=target["amount"],
                        personal_share=0,
                        reimbursable_amount=target["amount"],
                        split_count=split_count,
                        account_id=target["account_id"],
                        linked_transaction_id=primary_tx_id,
                        status=matched_child.status,
                        settlement_account_id=matched_child.settlement_account_id,
                        settlement_date=matched_child.settlement_date,
                        settled_at=matched_child.settled_at,
                        paid_amount=matched_child.paid_amount,
                        due_date=clean_due if clean_due is not None else matched_child.due_date,
                        debt_category=matched_child.debt_category or "Split Bill",
                        split_bill_id=split_bill_id,
                    )
                )
                active_debts.append(updated_child)
            else:
                created_child = reimb_repo.create(
                    ReimbursementEntry(
                        id=None,
                        direction=target["direction"],
                        transaction_date=tx_date,
                        counterparty=target["counterparty"],
                        description=target["description"],
                        category_id=resolved_cat_id,
                        total_amount=target["amount"],
                        personal_share=0,
                        reimbursable_amount=target["amount"],
                        split_count=split_count,
                        account_id=target["account_id"],
                        linked_transaction_id=primary_tx_id,
                        status="open",
                        paid_amount=0,
                        due_date=clean_due,
                        debt_category="Split Bill",
                        split_bill_id=split_bill_id,
                    )
                )
                active_debts.append(created_child)

        for unmatched in available_children:
            if unmatched.id is not None:
                reimb_repo.soft_delete(unmatched.id)

        self._recalculate_accounts(*touched_acc_ids)
        return {
            "split_bill": updated_sb,
            "reimbursements": active_debts,
        }

    def delete_split_bill(self, split_bill_id: int) -> bool:
        """Menghapus Split Bill beserta seluruh transaksi porsi pribadi dan utang/piutang tertaut."""
        sb_repo = self._require_split_bill_repo()
        existing = sb_repo.get_by_id(split_bill_id)
        if existing is None:
            return False

        touched_acc_ids: list[int | None] = [existing.account_id]
        linked_tx_ids: list[int] = []
        if existing.linked_transaction_id is not None:
            linked_tx_ids.append(existing.linked_transaction_id)

        # Cari di SEMUA tanggal agar transaksi yang tanggalnya pernah dipindah ke bulan lain tetap terhapus
        all_txs = self.transaction_repo.list_by_date_range(
            date(2000, 1, 1),
            date(2100, 12, 31),
            include_deleted=False,
        )
        for tx in all_txs:
            if tx.id is not None and tx.split_bill_id == split_bill_id and tx.id not in linked_tx_ids:
                linked_tx_ids.append(tx.id)

        for tx_id in linked_tx_ids:
            tx = self.transaction_repo.get_by_id(tx_id)
            if tx is not None:
                self._assert_date_period_is_open(
                    tx.transaction_date, "menghapus transaksi Split Bill"
                )
                touched_acc_ids.append(tx.account_id)

        linked_tx_id_set = set(linked_tx_ids)
        if self.reimbursement_repo is not None:
            for reimb in self.reimbursement_repo.list_all(include_deleted=False):
                if reimb.id is None:
                    continue
                is_child = reimb.split_bill_id == split_bill_id or (
                    reimb.linked_transaction_id is not None
                    and reimb.linked_transaction_id in linked_tx_id_set
                )
                if is_child:
                    touched_acc_ids.append(reimb.account_id)
                    touched_acc_ids.append(reimb.settlement_account_id)
                    touched_acc_ids.extend(
                        p.account_id for p in getattr(reimb, "payments", []) if p.account_id is not None
                    )
                    self.reimbursement_repo.soft_delete(reimb.id)

        for tx_id in linked_tx_ids:
            self.transaction_repo.soft_delete(tx_id)

        deleted = sb_repo.soft_delete(split_bill_id)
        if deleted:
            self._recalculate_accounts(*touched_acc_ids)
        return deleted

    def find_orphan_split_bill_records(
        self,
        *,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Mendeteksi catatan Talangan/Piutang atau Split Bill sisa (orphan) dari data produksi lama."""
        if self.reimbursement_repo is None:
            return {
                "orphan_reimbursements": [],
                "orphan_split_bills": [],
                "count": 0,
                "total_amount": 0,
            }

        sb_by_id: dict[int, SplitBill] = {}
        if self.split_bill_repo is not None:
            for sb in self.split_bill_repo.list_all(include_deleted=True):
                if sb.id is not None:
                    sb_by_id[sb.id] = sb

        tx_cache: dict[int, Transaction | None] = {}

        def _tx_is_alive(tx_id: int | None) -> bool:
            if tx_id is None:
                return False
            if tx_id not in tx_cache:
                tx_cache[tx_id] = self.transaction_repo.get_by_id(tx_id, include_deleted=False)
            return tx_cache[tx_id] is not None

        orphan_split_bills: list[SplitBill] = []
        dead_sb_ids: set[int] = set()
        for sb in sb_by_id.values():
            if sb.id is None or sb.deleted_at is not None:
                continue
            if (
                to_money_decimal(sb.personal_share) > Decimal("0.00")
                and sb.linked_transaction_id is not None
                and not _tx_is_alive(sb.linked_transaction_id)
            ):
                dead_sb_ids.add(sb.id)
                if account_id is None or sb.account_id == account_id:
                    orphan_split_bills.append(sb)

        orphan_reimbs: list[ReimbursementEntry] = []
        for r in self.reimbursement_repo.list_all(include_deleted=False):
            if r.id is None:
                continue
            if account_id is not None and r.account_id != account_id:
                continue
            is_orphan = False
            if r.split_bill_id is not None:
                parent_sb = sb_by_id.get(r.split_bill_id)
                if parent_sb is None or parent_sb.deleted_at is not None or r.split_bill_id in dead_sb_ids:
                    is_orphan = True
            elif (
                r.linked_transaction_id is not None
                and to_money_decimal(r.personal_share) > Decimal("0.00")
                and not _tx_is_alive(r.linked_transaction_id)
            ):
                is_orphan = True
            if is_orphan:
                orphan_reimbs.append(r)

        total_d = sum(
            (to_money_decimal(r.reimbursable_amount) for r in orphan_reimbs),
            Decimal("0.00"),
        )
        return {
            "orphan_reimbursements": orphan_reimbs,
            "orphan_split_bills": orphan_split_bills,
            "count": len(orphan_reimbs),
            "total_amount": to_money_number(total_d),
        }

    def cleanup_orphan_split_bill_records(
        self,
        *,
        reimbursement_ids: list[int] | None = None,
        account_id: int | None = None,
    ) -> dict[str, Any]:
        """Membersihkan catatan Talangan/Piutang & Split Bill sisa (orphan) secara aman tanpa mengganggu rekening lain."""
        detected = self.find_orphan_split_bill_records(account_id=account_id)
        target_id_set = set(reimbursement_ids) if reimbursement_ids is not None else None

        touched_acc_ids: list[int | None] = []
        deleted_reimb_ids: list[int] = []
        deleted_sb_ids: list[int] = []
        cleaned_total_d = Decimal("0.00")

        if self.reimbursement_repo is not None:
            for r in detected["orphan_reimbursements"]:
                if r.id is None:
                    continue
                if target_id_set is not None and r.id not in target_id_set:
                    continue
                touched_acc_ids.append(r.account_id)
                touched_acc_ids.append(r.settlement_account_id)
                touched_acc_ids.extend(
                    p.account_id for p in getattr(r, "payments", []) if p.account_id is not None
                )
                if self.reimbursement_repo.soft_delete(r.id):
                    deleted_reimb_ids.append(r.id)
                    cleaned_total_d += to_money_decimal(r.reimbursable_amount)

        if self.split_bill_repo is not None and self.reimbursement_repo is not None:
            remaining_active_reimbs = self.reimbursement_repo.list_all(include_deleted=False)
            active_sb_with_children = {
                r.split_bill_id for r in remaining_active_reimbs if r.split_bill_id is not None
            }
            for sb in detected["orphan_split_bills"]:
                if sb.id is None:
                    continue
                if target_id_set is not None and sb.id in active_sb_with_children:
                    continue
                if sb.id not in active_sb_with_children:
                    touched_acc_ids.append(sb.account_id)
                    if self.split_bill_repo.soft_delete(sb.id):
                        deleted_sb_ids.append(sb.id)

        self._recalculate_accounts(*touched_acc_ids)
        unique_acc_ids = sorted({int(aid) for aid in touched_acc_ids if aid is not None})
        updated_accounts = []
        if self.account_repo is not None:
            for aid in unique_acc_ids:
                acc = self.account_repo.get_by_id(aid)
                if acc is not None:
                    updated_accounts.append(acc)

        cleaned_total_num = to_money_number(cleaned_total_d)
        return {
            "cleaned_ids": deleted_reimb_ids,
            "deleted_reimbursement_ids": deleted_reimb_ids,
            "deleted_split_bill_ids": deleted_sb_ids,
            "cleaned_count": len(deleted_reimb_ids) if deleted_reimb_ids else len(deleted_sb_ids),
            "cleaned_total": cleaned_total_num,
            "cleaned_total_formatted": format_rupiah(cleaned_total_num),
            "touched_account_ids": unique_acc_ids,
            "updated_accounts": updated_accounts,
        }

    # ------------------------------------------------------------------
    # Mode Kekayaan: Aset, Utang, Kategori Custom, Snapshot & Financial Checkup
    # ------------------------------------------------------------------
    def _require_wealth_repo(self) -> WealthRepository:
        if self.wealth_repo is None:
            raise RuntimeError("Repository Kekayaan belum dikonfigurasi pada BudgetControlService.")
        return self.wealth_repo

    def list_wealth_custom_categories(
        self, *, entity_type: str | None = None
    ) -> list[WealthCustomCategory]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_custom_categories(entity_type=entity_type)

    def create_wealth_custom_category(
        self,
        *,
        entity_type: str,
        name: str,
        parent_group: str = "",
    ) -> WealthCustomCategory:
        wealth_repo = self._require_wealth_repo()
        validated = validate_wealth_custom_category_input(
            entity_type=entity_type,
            name=name,
            parent_group=parent_group,
        )
        existing = wealth_repo.list_custom_categories(entity_type=validated["entity_type"])
        if any(c.name.strip().lower() == validated["name"].lower() for c in existing):
            raise ValidationError(
                f"Kategori custom '{validated['name']}' sudah ada untuk tipe ini."
            )
        return wealth_repo.create_custom_category(
            WealthCustomCategory(
                id=None,
                entity_type=validated["entity_type"],
                name=validated["name"],
                parent_group=validated["parent_group"],
                is_active=True,
            )
        )

    def update_wealth_custom_category(
        self,
        category_id: int,
        *,
        name: str,
        parent_group: str = "",
        entity_type: str | None = None,
    ) -> WealthCustomCategory:
        wealth_repo = self._require_wealth_repo()
        all_cats = wealth_repo.list_custom_categories()
        existing = next((c for c in all_cats if c.id == category_id), None)
        if existing is None:
            raise LookupError("Kategori custom Mode Kekayaan tidak ditemukan.")
        resolved_type = entity_type or existing.entity_type
        validated = validate_wealth_custom_category_input(
            entity_type=resolved_type,
            name=name,
            parent_group=parent_group,
        )
        if any(
            c.id != category_id
            and c.entity_type == validated["entity_type"]
            and c.name.strip().lower() == validated["name"].lower()
            for c in all_cats
        ):
            raise ValidationError(
                f"Kategori custom '{validated['name']}' sudah dipakai kategori lain."
            )
        return wealth_repo.update_custom_category(
            category_id,
            name=validated["name"],
            parent_group=validated["parent_group"],
        )

    def delete_wealth_custom_category(self, category_id: int) -> bool:
        return self._require_wealth_repo().delete_custom_category(category_id)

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
        wealth_repo = self._require_wealth_repo()
        movements = wealth_repo.list_asset_movements(asset_id=asset_id)
        touched_accounts = [m.account_id for m in movements if m.account_id is not None]
        deleted = wealth_repo.delete_asset(asset_id)
        if deleted and touched_accounts:
            self._recalculate_accounts(*touched_accounts)
        return deleted

    def list_wealth_asset_movements(
        self, *, asset_id: int | None = None
    ) -> list[WealthAssetMovement]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_asset_movements(asset_id=asset_id)

    def delete_wealth_asset_movement(self, movement_id: int) -> WealthAssetMovement:
        """Menghapus satu riwayat mutasi aset (topup/tarik/revaluasi) beserta rollback nilai aset & dompet."""
        wealth_repo = self._require_wealth_repo()
        mv = wealth_repo.delete_asset_movement(movement_id)
        if mv is None:
            raise LookupError("Riwayat mutasi aset tidak ditemukan.")
        asset = wealth_repo.get_asset(mv.asset_id)
        if asset is not None:
            delta_d = to_money_decimal(mv.delta_value)
            next_val_d = max(Decimal("0.00"), to_money_decimal(asset.current_value) - delta_d)
            next_acq_d = to_money_decimal(asset.acquisition_value)
            if mv.movement_type == "topup":
                next_acq_d = max(Decimal("0.00"), next_acq_d - max(Decimal("0.00"), delta_d))
            wealth_repo.update_asset(
                WealthAsset(
                    id=asset.id,
                    asset_group=asset.asset_group,
                    category=asset.category,
                    name=asset.name,
                    current_value=to_money_number(next_val_d),
                    acquisition_value=to_money_number(next_acq_d),
                    updated_date=get_today_wib(),
                    notes=asset.notes,
                )
            )
        if mv.account_id is not None:
            self._recalculate_accounts(mv.account_id)
        return mv

    def topup_wealth_asset(
        self,
        asset_id: int,
        *,
        amount: MoneyAmount,
        movement_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menambah dana/top-up ke item aset (opsional memotong saldo dompet sumber)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal top up aset", allow_zero=False)
        clean_dt = (
            validate_date_value(movement_date, "Tanggal top up aset")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet sumber dana top-up tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        prev_val = to_money_number(existing.current_value)
        amt_d = to_money_decimal(clean_amt)
        new_val = to_money_number(to_money_decimal(prev_val) + amt_d)
        new_acq = to_money_number(to_money_decimal(existing.acquisition_value) + amt_d)

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=new_val,
                acquisition_value=new_acq,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="topup",
                amount=clean_amt,
                previous_value=prev_val,
                new_value=new_val,
                delta_value=clean_amt,
                account_id=clean_acc_id,
                movement_date=clean_dt,
                notes=clean_notes or f"Top up {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        return {"asset": updated_asset, "movement": movement}

    def withdraw_wealth_asset(
        self,
        asset_id: int,
        *,
        amount: MoneyAmount,
        movement_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menarik sebagian atau seluruh nilai aset (opsional masuk ke saldo dompet tujuan)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal penarikan aset", allow_zero=False)
        amt_d = to_money_decimal(clean_amt)
        prev_d = to_money_decimal(existing.current_value)
        if amt_d > prev_d:
            raise ValidationError("Nominal penarikan melebihi nilai aset saat ini.")

        clean_dt = (
            validate_date_value(movement_date, "Tanggal penarikan aset")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet tujuan pencairan aset tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        prev_val = to_money_number(prev_d)
        new_val_d = max(Decimal("0.00"), prev_d - amt_d)
        new_val = to_money_number(new_val_d)
        acq_d = to_money_decimal(existing.acquisition_value)
        new_acq = to_money_number(max(Decimal("0.00"), acq_d - amt_d))

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=new_val,
                acquisition_value=new_acq,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="withdraw",
                amount=clean_amt,
                previous_value=prev_val,
                new_value=new_val,
                delta_value=to_money_number(-amt_d),
                account_id=clean_acc_id,
                movement_date=clean_dt,
                notes=clean_notes or f"Tarik dana dari {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        return {"asset": updated_asset, "movement": movement}

    def revalue_wealth_asset(
        self,
        asset_id: int,
        *,
        new_value: MoneyAmount,
        movement_date: date | str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Memperbarui nilai pasar aset tanpa mengubah modal perolehan sehingga selisih untung/rugi tercatat."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_asset(asset_id)
        if existing is None:
            raise LookupError("Aset tidak ditemukan.")
        clean_new = validate_rupiah_amount(new_value, "Nilai pasar terbaru", allow_zero=True)
        clean_dt = (
            validate_date_value(movement_date, "Tanggal update nilai pasar")
            if movement_date is not None and str(movement_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        prev_d = to_money_decimal(existing.current_value)
        new_d = to_money_decimal(clean_new)
        delta_d = new_d - prev_d

        updated_asset = wealth_repo.update_asset(
            WealthAsset(
                id=asset_id,
                asset_group=existing.asset_group,
                category=existing.category,
                name=existing.name,
                current_value=clean_new,
                acquisition_value=existing.acquisition_value,
                updated_date=clean_dt,
                notes=existing.notes,
            )
        )
        movement = wealth_repo.record_asset_movement(
            WealthAssetMovement(
                id=None,
                asset_id=asset_id,
                movement_type="revalue",
                amount=to_money_number(abs(delta_d)),
                previous_value=to_money_number(prev_d),
                new_value=clean_new,
                delta_value=to_money_number(delta_d),
                account_id=None,
                movement_date=clean_dt,
                notes=clean_notes or "Update nilai pasar terkini",
            )
        )
        return {"asset": updated_asset, "movement": movement}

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
        """Menangkap kondisi Net Worth terbaru (Dompet + Aset + Piutang - Utang) sebagai snapshot bulanan."""
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        integ = self.get_wealth_integration_settings()
        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
            include_receivables=integ["include_receivables"],
            include_payables=integ["include_payables"],
            person_profiles=self.list_person_profiles(),
        )
        snap_dt = snapshot_date or get_today_wib()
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
    def _validate_goal_links(
        self,
        *,
        linked_account_id: int | None,
        linked_pocket_id: int | None,
        linked_asset_id: int | None,
    ) -> None:
        if linked_account_id is not None:
            if self.account_repo is None or self.account_repo.get_by_id(linked_account_id) is None:
                raise ValidationError("Akun dompet tertaut untuk Target Finansial tidak ditemukan.")
        if linked_pocket_id is not None:
            if self.locked_pocket_repo is None or self.locked_pocket_repo.get_by_id(linked_pocket_id) is None:
                raise ValidationError("Pos Terkunci tertaut untuk Target Finansial tidak ditemukan.")
        if linked_asset_id is not None:
            if self.wealth_repo is None or self.wealth_repo.get_asset(linked_asset_id) is None:
                raise ValidationError("Aset tertaut untuk Target Finansial tidak ditemukan.")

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
        linked_account_id: int | None = None,
        linked_pocket_id: int | None = None,
        linked_asset_id: int | None = None,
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
            linked_account_id=linked_account_id,
            linked_pocket_id=linked_pocket_id,
            linked_asset_id=linked_asset_id,
        )
        self._validate_goal_links(
            linked_account_id=validated["linked_account_id"],
            linked_pocket_id=validated["linked_pocket_id"],
            linked_asset_id=validated["linked_asset_id"],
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
        linked_account_id: int | None = _KEEP_EXISTING,
        linked_pocket_id: int | None = _KEEP_EXISTING,
        linked_asset_id: int | None = _KEEP_EXISTING,
    ) -> FinancialGoal:
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_goal(goal_id)
        if existing is None:
            raise LookupError("Target Finansial tidak ditemukan.")
        resolved_acc = existing.linked_account_id if linked_account_id is _KEEP_EXISTING else linked_account_id
        resolved_pocket = existing.linked_pocket_id if linked_pocket_id is _KEEP_EXISTING else linked_pocket_id
        resolved_asset = existing.linked_asset_id if linked_asset_id is _KEEP_EXISTING else linked_asset_id
        validated = validate_financial_goal_input(
            name=name,
            category=category,
            target_amount=target_amount,
            current_amount=current_amount,
            monthly_contribution=monthly_contribution,
            target_date=target_date,
            notes=notes,
            linked_account_id=resolved_acc,
            linked_pocket_id=resolved_pocket,
            linked_asset_id=resolved_asset,
        )
        self._validate_goal_links(
            linked_account_id=validated["linked_account_id"],
            linked_pocket_id=validated["linked_pocket_id"],
            linked_asset_id=validated["linked_asset_id"],
        )
        return wealth_repo.update_goal(FinancialGoal(id=goal_id, **validated))

    def delete_financial_goal(self, goal_id: int) -> bool:
        wealth_repo = self._require_wealth_repo()
        contribs = wealth_repo.list_goal_contributions(goal_id=goal_id)
        touched_accounts = [c.account_id for c in contribs if c.account_id is not None]
        deleted = wealth_repo.delete_goal(goal_id)
        if deleted and touched_accounts:
            self._recalculate_accounts(*touched_accounts)
        return deleted

    def list_goal_contributions(
        self, *, goal_id: int | None = None
    ) -> list[FinancialGoalContribution]:
        if self.wealth_repo is None:
            return []
        return self.wealth_repo.list_goal_contributions(goal_id=goal_id)

    def contribute_financial_goal(
        self,
        goal_id: int,
        *,
        amount: MoneyAmount,
        contribution_date: date | str | None = None,
        account_id: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Menambahkan dana langsung ke Target Finansial (opsional memotong dompet sumber)."""
        wealth_repo = self._require_wealth_repo()
        existing = wealth_repo.get_goal(goal_id)
        if existing is None:
            raise LookupError("Target Finansial tidak ditemukan.")
        clean_amt = validate_rupiah_amount(amount, "Nominal tambah dana target", allow_zero=False)
        clean_dt = (
            validate_date_value(contribution_date, "Tanggal setoran target")
            if contribution_date is not None and str(contribution_date).strip()
            else get_today_wib()
        )
        clean_notes = validate_description(notes)

        clean_acc_id: int | None = None
        if account_id is not None:
            if self.account_repo is None:
                raise ValidationError("Repository akun belum tersedia.")
            acc = self.account_repo.get_by_id(account_id)
            if acc is None or not acc.is_active:
                raise ValidationError("Dompet sumber dana setoran tidak ditemukan atau tidak aktif.")
            clean_acc_id = account_id

        contribution = wealth_repo.add_goal_contribution(
            FinancialGoalContribution(
                id=None,
                goal_id=goal_id,
                amount=clean_amt,
                account_id=clean_acc_id,
                contribution_date=clean_dt,
                notes=clean_notes or f"Setoran ke {existing.name}",
            )
        )
        self._recalculate_accounts(clean_acc_id)
        updated_goal = wealth_repo.get_goal(goal_id)
        return {"goal": updated_goal, "contribution": contribution}

    def delete_goal_contribution(self, contribution_id: int) -> FinancialGoalContribution:
        """Menghapus riwayat setoran target finansial beserta rollback saldo target dan dompet."""
        wealth_repo = self._require_wealth_repo()
        contrib = wealth_repo.delete_goal_contribution(contribution_id)
        if contrib is None:
            raise LookupError("Riwayat setoran target tidak ditemukan.")
        if contrib.account_id is not None:
            self._recalculate_accounts(contrib.account_id)
        return contrib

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
        ref_date = as_of_date or get_today_wib()
        ledger = self.get_ledger_summary()
        reimbs = self.list_reimbursements()
        assets = self.list_wealth_assets()
        liabilities = self.list_wealth_liabilities()
        snapshots = self.list_net_worth_snapshots()
        goals = self.list_financial_goals()
        custom_categories = self.list_wealth_custom_categories()
        asset_movements = self.list_wealth_asset_movements()
        goal_contributions = self.list_goal_contributions()
        locked_pockets = self.list_locked_pockets(active_only=True)
        integ = self.get_wealth_integration_settings()

        person_profiles = self.list_person_profiles()
        nw = compute_net_worth_breakdown(
            wallet_cash_balance=ledger.total_net_worth,
            reimbursements=reimbs,
            assets=assets,
            liabilities=liabilities,
            include_receivables=integ["include_receivables"],
            include_payables=integ["include_payables"],
            person_profiles=person_profiles,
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

        # Hitung transfer menuju akun bertipe 'savings' di periode aktif
        period_start, period_end = self.get_period_date_range(year, month)
        savings_acc_ids = {a.id for a in ledger.accounts if a.account_type == "savings" and a.id is not None}
        month_transfers = self.list_transfers(start_date=period_start, end_date=period_end)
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
        linked_balances = {
            "accounts": {
                int(a.id): (a.name, a.current_balance)
                for a in ledger.accounts
                if a.id is not None
            },
            "pockets": {
                int(p.id): (p.name, p.remaining_amount)
                for p in locked_pockets
                if p.id is not None
            },
            "assets": {
                int(a.id): (a.name, a.current_value)
                for a in assets
                if a.id is not None
            },
        }
        evaluated_goals = evaluate_financial_goals(
            goals,
            avg_monthly_savings=checkup.monthly_saving_investment,
            reference_date=ref_date,
            linked_balances=linked_balances,
        )

        open_receivables = [
            r
            for r in reimbs
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "receivable"
        ]
        open_payables = [
            r
            for r in reimbs
            if r.deleted_at is None and r.status in ("open", "partial") and r.direction == "payable"
        ]

        person_ledger = self.get_person_ledger(reimbursements=reimbs, profiles=person_profiles)
        ledger_summary = person_ledger["summary"]

        daily_sync_accounts = [
            {
                "id": int(a.id),
                "name": a.name,
                "account_type": a.account_type,
                "current_balance": to_money_number(a.current_balance),
                "current_balance_formatted": format_rupiah(a.current_balance),
                "read_only": True,
                "sync_label": "Tersinkron dari Mode Harian",
            }
            for a in ledger.accounts
            if a.id is not None
        ]
        net_debt_pos = to_money_number(
            to_money_decimal(nw["active_receivables"]) - to_money_decimal(nw["active_payables"])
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
            "custom_categories": custom_categories,
            "asset_movements": asset_movements,
            "goal_contributions": goal_contributions,
            "locked_pockets": locked_pockets,
            "integration_settings": integ,
            "open_receivables": open_receivables,
            "open_payables": open_payables,
            "receivables_summary": {
                "count": int(ledger_summary["receivable_person_count"]),
                "item_count": len(open_receivables),
                "total": nw["active_receivables"],
                "included": integ["include_receivables"],
            },
            "payables_summary": {
                "count": int(ledger_summary["payable_person_count"]),
                "item_count": len(open_payables),
                "total": nw["active_payables"],
                "included": integ["include_payables"],
            },
            "daily_sync": {
                "sync_label": "Tersinkron dari Mode Harian",
                "read_only": True,
                "wallet_cash": to_money_number(ledger.total_net_worth),
                "wallet_cash_formatted": format_rupiah(ledger.total_net_worth),
                "liquid_balance": to_money_number(ledger.liquid_balance),
                "savings_balance": to_money_number(ledger.savings_balance),
                "reward_balance": to_money_number(ledger.reward_wallet_balance),
                "accounts": daily_sync_accounts,
                "receivable_total": to_money_number(nw["active_receivables"]),
                "payable_total": to_money_number(nw["active_payables"]),
                "net_debt_position": net_debt_pos,
                "net_debt_position_formatted": format_signed_rupiah(net_debt_pos),
                "include_receivables": integ["include_receivables"],
                "include_payables": integ["include_payables"],
            },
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

    # ------------------------------------------------------------------
    # Template & Pengingat Transaksi Rutin Bulanan
    # ------------------------------------------------------------------
    def list_recurring_templates(self, *, active_only: bool = False) -> list[RecurringTransaction]:
        if self.recurring_repo is None:
            return []
        return self.recurring_repo.list_templates(active_only=active_only)

    def create_recurring_template(
        self,
        *,
        name: str,
        tx_type: str = "pengeluaran",
        amount: MoneyAmount,
        category_id: int | None = None,
        account_id: int | None = None,
        locked_pocket_id: int | None = None,
        due_day: int = 1,
        income_source: str = "Lainnya",
        notes: str = "",
        is_active: bool = True,
    ) -> RecurringTransaction:
        repo = self._require_recurring_repo()
        validated = validate_recurring_transaction_input(
            name=name,
            tx_type=tx_type,
            amount=amount,
            category_id=category_id,
            account_id=account_id,
            locked_pocket_id=locked_pocket_id,
            due_day=due_day,
            income_source=income_source,
            notes=notes,
            is_active=is_active,
        )
        if validated["category_id"] is not None:
            if self.category_repo.get_by_id(validated["category_id"]) is None:
                raise ValidationError("Kategori tidak ditemukan.")
        if validated["account_id"] is not None and self.account_repo is not None:
            if self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Dompet tidak ditemukan.")
        if validated["locked_pocket_id"] is not None and self.locked_pocket_repo is not None:
            if self.locked_pocket_repo.get_by_id(validated["locked_pocket_id"]) is None:
                raise ValidationError("Pos Terkunci tidak ditemukan.")
        return repo.create_template(RecurringTransaction(id=None, **validated))

    def update_recurring_template(
        self,
        template_id: int,
        *,
        name: str,
        tx_type: str = "pengeluaran",
        amount: MoneyAmount,
        category_id: int | None = None,
        account_id: int | None = None,
        locked_pocket_id: int | None = None,
        due_day: int = 1,
        income_source: str = "Lainnya",
        notes: str = "",
        is_active: bool = True,
    ) -> RecurringTransaction:
        repo = self._require_recurring_repo()
        existing = repo.get_template(template_id)
        if existing is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")
        validated = validate_recurring_transaction_input(
            name=name,
            tx_type=tx_type,
            amount=amount,
            category_id=category_id,
            account_id=account_id,
            locked_pocket_id=locked_pocket_id,
            due_day=due_day,
            income_source=income_source,
            notes=notes,
            is_active=is_active,
        )
        return repo.update_template(RecurringTransaction(id=template_id, **validated))

    def delete_recurring_template(self, template_id: int) -> bool:
        return self._require_recurring_repo().delete_template(template_id)

    def list_recurring_occurrences(
        self,
        *,
        year: int | None = None,
        month: int | None = None,
        template_id: int | None = None,
    ) -> list[RecurringOccurrence]:
        if self.recurring_repo is None:
            return []
        return self.recurring_repo.list_occurrences(
            year=year, month=month, template_id=template_id
        )

    def upsert_recurring_occurrence_raw(self, occ: RecurringOccurrence) -> RecurringOccurrence:
        return self._require_recurring_repo().upsert_occurrence(occ)

    def get_recurring_status(
        self,
        year: int | None = None,
        month: int | None = None,
        *,
        as_of_date: date | None = None,
        reminder_window_days: int = 5,
    ) -> dict[str, Any]:
        """Mengembalikan daftar template transaksi rutin beserta status & pengingat bulan berjalan."""
        import calendar

        ref_date = as_of_date or get_today_wib()
        y = int(year or ref_date.year)
        m = int(month or ref_date.month)
        if self.recurring_repo is None:
            return {"year": y, "month": m, "items": [], "reminders": [], "pending_count": 0}

        templates = self.recurring_repo.list_templates(active_only=False)
        occurrences = self.recurring_repo.list_occurrences(year=y, month=m)
        occ_by_tpl = {int(o.template_id): o for o in occurrences}
        max_day = calendar.monthrange(y, m)[1]

        items: list[dict[str, Any]] = []
        reminders: list[dict[str, Any]] = []
        for tpl in templates:
            assert tpl.id is not None
            due_day_eff = min(max(1, int(tpl.due_day)), max_day)
            due_date = date(y, m, due_day_eff)
            occ = occ_by_tpl.get(int(tpl.id))

            # Cek apakah transaksi/pemasukan tertaut masih aktif
            status = "pending"
            if occ is not None:
                if occ.status == "skipped":
                    status = "skipped"
                elif occ.status == "recorded":
                    still_exists = True
                    if occ.linked_transaction_id is not None:
                        tx = self.transaction_repo.get_by_id(occ.linked_transaction_id, include_deleted=False)
                        still_exists = tx is not None
                    elif occ.linked_income_id is not None and self.income_repo is not None:
                        inc = self.income_repo.get_by_id(occ.linked_income_id, include_deleted=False)
                        still_exists = inc is not None
                    status = "recorded" if still_exists else "pending"

            days_until_due = (due_date - ref_date).days
            is_due_or_soon = bool(
                tpl.is_active and status == "pending" and days_until_due <= reminder_window_days
            )
            urgency = "normal"
            if status == "pending" and tpl.is_active:
                if days_until_due < 0:
                    urgency = "overdue"
                elif days_until_due == 0:
                    urgency = "due_today"
                elif days_until_due <= reminder_window_days:
                    urgency = "due_soon"

            item_dict = {
                "template": tpl,
                "year": y,
                "month": m,
                "due_date": due_date,
                "days_until_due": days_until_due,
                "status": status,
                "urgency": urgency,
                "is_due_or_soon": is_due_or_soon,
                "occurrence": occ,
            }
            items.append(item_dict)
            if is_due_or_soon:
                reminders.append(item_dict)

        return {
            "year": y,
            "month": m,
            "reference_date": ref_date,
            "items": items,
            "reminders": reminders,
            "pending_count": len(reminders),
        }

    def record_recurring_for_month(
        self,
        template_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        action_date: date | str | None = None,
    ) -> dict[str, Any]:
        """Mencatat 1-klik transaksi rutin untuk bulan tertentu tanpa duplikasi ganda."""
        import calendar

        repo = self._require_recurring_repo()
        tpl = repo.get_template(template_id)
        if tpl is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")

        ref_date = get_today_wib()
        if action_date is not None and str(action_date).strip():
            clean_date = validate_date_value(action_date, "Tanggal pencatatan rutin")
            y = int(year or clean_date.year)
            m = int(month or clean_date.month)
        else:
            y = int(year or ref_date.year)
            m = int(month or ref_date.month)
            max_day = calendar.monthrange(y, m)[1]
            clean_date = date(y, m, min(max(1, int(tpl.due_day)), max_day))

        existing_occs = repo.list_occurrences(year=y, month=m, template_id=template_id)
        existing_occ = existing_occs[0] if existing_occs else None
        if existing_occ is not None and existing_occ.status == "recorded":
            linked_ok = False
            if existing_occ.linked_transaction_id is not None:
                linked_ok = self.transaction_repo.get_by_id(existing_occ.linked_transaction_id, include_deleted=False) is not None
            elif existing_occ.linked_income_id is not None and self.income_repo is not None:
                linked_ok = self.income_repo.get_by_id(existing_occ.linked_income_id, include_deleted=False) is not None
            if linked_ok:
                raise ValidationError(
                    f"Transaksi rutin '{tpl.name}' sudah tercatat pada bulan {format_month_year(y, m)}."
                )

        linked_tx_id: int | None = None
        linked_inc_id: int | None = None
        note_desc = f"{tpl.name}" + (f" ({tpl.notes})" if tpl.notes else "")

        if tpl.tx_type == "pemasukan":
            if tpl.account_id is None:
                raise ValidationError("Pilih dompet tujuan pada template pemasukan rutin dulu.")
            inc = self.record_income(
                account_id=tpl.account_id,
                entry_date=clean_date,
                amount=tpl.amount,
                source=tpl.income_source or "Lainnya",
                notes=note_desc[:200],
            )
            linked_inc_id = inc.id
        else:
            if tpl.category_id is None:
                raise ValidationError("Pilih kategori pada template pengeluaran rutin dulu.")
            pocket_id = tpl.locked_pocket_id if tpl.tx_type == "pos_terkunci" else None
            tx = self.record_expense(
                transaction_date=clean_date,
                amount=tpl.amount,
                category_id=tpl.category_id,
                description=note_desc[:200],
                is_reward=False,
                account_id=tpl.account_id,
                locked_pocket_id=pocket_id,
            )
            linked_tx_id = tx.id

        occ = repo.upsert_occurrence(
            RecurringOccurrence(
                id=None,
                template_id=template_id,
                year=y,
                month=m,
                status="recorded",
                action_date=clean_date,
                linked_transaction_id=linked_tx_id,
                linked_income_id=linked_inc_id,
            )
        )
        return {"template": tpl, "occurrence": occ, "action_date": clean_date}

    def skip_recurring_for_month(
        self,
        template_id: int,
        *,
        year: int | None = None,
        month: int | None = None,
        action_date: date | str | None = None,
    ) -> RecurringOccurrence:
        """Menandai transaksi rutin dilewati untuk bulan tertentu agar pengingat tidak muncul lagi."""
        repo = self._require_recurring_repo()
        tpl = repo.get_template(template_id)
        if tpl is None:
            raise LookupError("Template transaksi rutin tidak ditemukan.")
        ref_date = (
            validate_date_value(action_date, "Tanggal lewati rutin")
            if action_date is not None and str(action_date).strip()
            else get_today_wib()
        )
        y = int(year or ref_date.year)
        m = int(month or ref_date.month)
        return repo.upsert_occurrence(
            RecurringOccurrence(
                id=None,
                template_id=template_id,
                year=y,
                month=m,
                status="skipped",
                action_date=ref_date,
                linked_transaction_id=None,
                linked_income_id=None,
            )
        )

    # ------------------------------------------------------------------
    # Kamus Keyword Otomatis & Ganti Kategori 1-Klik (Sesi 3)
    # ------------------------------------------------------------------
    def _require_keyword_repo(self) -> CategoryKeywordRepository:
        if self.keyword_repo is None:
            raise RuntimeError("Repository Kamus Keyword belum dikonfigurasi pada BudgetControlService.")
        return self.keyword_repo

    def list_category_keywords(self) -> list[CategoryKeyword]:
        """Mengembalikan seluruh aturan Kamus Keyword tersimpan."""
        if self.keyword_repo is None:
            return []
        return self.keyword_repo.list_all()

    def save_category_keyword(self, keyword: str, category_id: int) -> CategoryKeyword:
        """Menyimpan atau memperbarui aturan pemetaan kata kunci ke kategori."""
        repo = self._require_keyword_repo()
        clean_kw = re.sub(r"\s+", " ", str(keyword or "").strip().lower())
        if len(clean_kw) < 2:
            raise ValidationError("Kata kunci minimal terdiri dari 2 karakter.")
        if len(clean_kw) > 60:
            raise ValidationError("Kata kunci maksimal 60 karakter.")
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise ValidationError("Kategori tujuan tidak ditemukan.")
        return repo.upsert(clean_kw, int(category_id))

    def delete_category_keyword(self, keyword_id: int) -> bool:
        """Menghapus satu aturan Kamus Keyword berdasarkan ID."""
        repo = self._require_keyword_repo()
        return repo.delete(int(keyword_id))

    @staticmethod
    def extract_suggested_keyword(description: str) -> str | None:
        """Mengekstrak kata kunci merchant/item utama dari deskripsi transaksi."""
        text = str(description or "").strip().lower()
        if not text:
            return None
        stop_words = {
            "beli",
            "bayar",
            "pembayaran",
            "belanja",
            "transaksi",
            "pengeluaran",
            "transfer",
            "topup",
            "top-up",
            "dana",
            "uang",
            "biaya",
            "harga",
            "untuk",
            "dari",
            "yang",
            "dan",
            "atau",
            "dengan",
            "pada",
            "pakai",
            "via",
            "oleh",
            "hari",
            "bulan",
            "minggu",
            "tahun",
            "rp",
            "idr",
        }
        tokens = re.findall(r"[a-z0-9][a-z0-9\-']{1,}", text)
        for token in tokens:
            clean = token.strip("-'")
            if len(clean) < 3:
                continue
            if clean.isdigit():
                continue
            if clean in stop_words:
                continue
            if re.fullmatch(r"\d+(?:k|rb|ribu|jt|juta)", clean):
                continue
            return clean[:40]
        return None

    def update_transaction_category(
        self,
        transaction_id: int,
        category_id: int,
    ) -> dict[str, Any]:
        """Mengubah kategori sebuah transaksi secara instan (1-klik) dan menawarkan saran keyword."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_date_period_is_open(
            existing.transaction_date, "mengubah kategori transaksi"
        )
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise ValidationError("Kategori yang dipilih tidak ditemukan.")

        updated_model = Transaction(
            id=existing.id,
            transaction_date=existing.transaction_date,
            amount=existing.amount,
            category_id=int(category_id),
            category_name=cat.name,
            description=existing.description,
            is_reward=existing.is_reward,
            is_complete=existing.is_complete,
            transaction_type=existing.transaction_type,
            account_id=existing.account_id,
            idempotency_hash=existing.idempotency_hash,
            locked_pocket_id=existing.locked_pocket_id,
            locked_pocket_name=existing.locked_pocket_name,
            split_bill_id=existing.split_bill_id,
            deleted_at=existing.deleted_at,
        )
        saved = self.transaction_repo.update(updated_model)

        # Sinkronkan perubahan kategori ke induk Split Bill / Utang-Piutang tertaut
        if saved.split_bill_id is not None and self.split_bill_repo is not None:
            sb = self.split_bill_repo.get_by_id(saved.split_bill_id)
            if sb is not None and sb.category_id != int(category_id):
                self.split_bill_repo.update(
                    SplitBill(
                        id=sb.id,
                        transaction_date=sb.transaction_date,
                        merchant=sb.merchant,
                        category_id=int(category_id),
                        payer_type=sb.payer_type,
                        payer_name=sb.payer_name,
                        account_id=sb.account_id,
                        subtotal=sb.subtotal,
                        tax_amount=sb.tax_amount,
                        service_amount=sb.service_amount,
                        fee_amount=sb.fee_amount,
                        discount_amount=sb.discount_amount,
                        grand_total=sb.grand_total,
                        personal_share=sb.personal_share,
                        distribution_mode=sb.distribution_mode,
                        participants=list(sb.participants),
                        shares=list(sb.shares),
                        linked_transaction_id=sb.linked_transaction_id,
                        destination_account_info=sb.destination_account_info,
                        notes=sb.notes,
                        items=list(sb.items),
                    )
                )
        if self.reimbursement_repo is not None:
            for r in self.reimbursement_repo.list_all(include_deleted=False):
                if r.id is None:
                    continue
                is_linked = (
                    (saved.split_bill_id is not None and r.split_bill_id == saved.split_bill_id)
                    or r.linked_transaction_id == saved.id
                )
                if is_linked and r.category_id != int(category_id):
                    self.reimbursement_repo.update(
                        ReimbursementEntry(
                            id=r.id,
                            direction=r.direction,
                            transaction_date=r.transaction_date,
                            counterparty=r.counterparty,
                            description=r.description,
                            category_id=int(category_id),
                            total_amount=r.total_amount,
                            personal_share=r.personal_share,
                            reimbursable_amount=r.reimbursable_amount,
                            split_count=r.split_count,
                            account_id=r.account_id,
                            linked_transaction_id=r.linked_transaction_id,
                            status=r.status,
                            settlement_account_id=r.settlement_account_id,
                            settlement_date=r.settlement_date,
                            settled_at=r.settled_at,
                            paid_amount=r.paid_amount,
                            due_date=r.due_date,
                            debt_category=r.debt_category,
                            split_bill_id=r.split_bill_id,
                        )
                    )

        suggested_kw = self.extract_suggested_keyword(saved.description or "")
        if suggested_kw and self.keyword_repo is not None:
            existing_kw = self.keyword_repo.get_by_keyword(suggested_kw)
            if existing_kw is not None and int(existing_kw.category_id) == int(category_id):
                suggested_kw = None

        return {
            "transaction": saved,
            "category": cat,
            "suggested_keyword": suggested_kw,
        }

    # ------------------------------------------------------------------
    # Analitik Kategori, MoM & Drill-Down Transaksi Kategori (Sesi 3)
    # ------------------------------------------------------------------
    def _filter_operational_month_expenses(
        self,
        transactions: list[Transaction],
        year: int,
        month: int,
        as_of_date: date,
        *,
        effective_start_date: date | None = None,
        effective_end_date: date | None = None,
    ) -> list[Transaction]:
        cutoff_date = resolve_effective_start_date(year, month, effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, effective_end_date, effective_start_date=cutoff_date
        )
        _, period_status = resolve_elapsed_days(
            year,
            month,
            as_of_date,
            effective_start_date=cutoff_date,
            effective_end_date=cutoff_end,
        )
        if period_status == "future":
            return []

        eligible: list[Transaction] = []
        for tx in transactions:
            if (
                tx.deleted_at is not None
                or tx.transaction_type != "expense"
                or tx.is_reward
                or getattr(tx, "locked_pocket_id", None) is not None
            ):
                continue
            if tx.transaction_date < cutoff_date or tx.transaction_date > cutoff_end:
                continue
            if period_status == "current" and tx.transaction_date > as_of_date:
                continue
            eligible.append(tx)
        return eligible

    def get_category_detail(
        self,
        category_id: int,
        year: int,
        month: int,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Mengembalikan rincian target dan daftar seluruh transaksi satu kategori dalam satu bulan."""
        ref_date = as_of_date or get_today_wib()
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise LookupError("Kategori tidak ditemukan.")

        period, _ = self.get_or_default_budget_period(year, month)
        month_txs = self.list_period_transactions(year, month, include_deleted=False)
        allocations = self.list_budget_allocations(year, month)
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))

        allocated_pct = 0.0
        matched_alloc = None
        for alloc in allocations:
            if alloc.category_id is not None and int(alloc.category_id) == int(category_id):
                matched_alloc = alloc
                break
        if getattr(cat, "budget_scope", "daily") == "special":
            allocated_pct = 0.0
            allocated_amount_d = (
                to_money_decimal(matched_alloc.allocated_amount)
                if matched_alloc is not None
                else Decimal("0.00")
            )
        else:
            allocated_pct = float(matched_alloc.percentage) if matched_alloc is not None else 0.0
            if matched_alloc is not None and to_money_decimal(matched_alloc.allocated_amount) > Decimal("0.00"):
                allocated_amount_d = to_money_decimal(matched_alloc.allocated_amount)
            elif allocated_pct > 0 and monthly_budget_d > Decimal("0.00"):
                allocated_amount_d = (
                    monthly_budget_d * Decimal(str(allocated_pct)) / Decimal("100")
                ).quantize(Decimal("1"))
            else:
                allocated_amount_d = Decimal("0.00")

        cat_txs = [
            tx
            for tx in month_txs
            if tx.deleted_at is None
            and tx.transaction_type == "expense"
            and tx.category_id is not None
            and int(tx.category_id) == int(category_id)
        ]
        cat_txs.sort(key=lambda t: (t.transaction_date.toordinal(), t.id or 0), reverse=True)

        cutoff_date = resolve_effective_start_date(year, month, period.effective_start_date)
        cutoff_end = resolve_effective_end_date(
            year, month, period.effective_end_date, effective_start_date=cutoff_date
        )
        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=cutoff_date,
            effective_end_date=cutoff_end,
        )
        if period_status == "future":
            op_txs = []
        elif getattr(cat, "budget_scope", "daily") == "special":
            op_txs = [
                tx
                for tx in cat_txs
                if cutoff_date <= tx.transaction_date <= cutoff_end
                and (period_status == "past" or tx.transaction_date <= ref_date)
            ]
        else:
            base_op = self._filter_operational_month_expenses(
                cat_txs,
                year,
                month,
                ref_date,
                effective_start_date=period.effective_start_date,
                effective_end_date=period.effective_end_date,
            )
            base_ids = {tx.id for tx in base_op if tx.id is not None}
            reward_in_window = [
                tx
                for tx in cat_txs
                if tx.is_reward
                and (tx.id is None or tx.id not in base_ids)
                and cutoff_date <= tx.transaction_date <= cutoff_end
                and (period_status == "past" or tx.transaction_date <= ref_date)
            ]
            op_txs = base_op + reward_in_window
        operational_spent_d = sum((to_money_decimal(tx.amount) for tx in op_txs), Decimal("0.00"))
        all_spent_d = sum((to_money_decimal(tx.amount) for tx in cat_txs), Decimal("0.00"))
        base_for_avg = op_txs if op_txs else cat_txs
        spent_for_stats_d = operational_spent_d if op_txs else all_spent_d

        avg_d = (
            (spent_for_stats_d / Decimal(len(base_for_avg))).quantize(Decimal("0.01"))
            if base_for_avg
            else Decimal("0.00")
        )
        max_d = max((to_money_decimal(tx.amount) for tx in base_for_avg), default=Decimal("0.00"))

        pct_of_target = (
            round(float((operational_spent_d * Decimal("100")) / allocated_amount_d), 1)
            if allocated_amount_d > Decimal("0.00")
            else None
        )
        pct_of_monthly_budget = (
            round(float((operational_spent_d * Decimal("100")) / monthly_budget_d), 1)
            if monthly_budget_d > Decimal("0.00")
            else 0.0
        )

        return {
            "category": cat,
            "year": int(year),
            "month": int(month),
            "month_label": format_month_year(year, month),
            "allocated_percentage": allocated_pct,
            "allocated_amount": to_money_number(allocated_amount_d),
            "allocated_amount_formatted": format_rupiah(allocated_amount_d),
            "operational_spent": to_money_number(operational_spent_d),
            "operational_spent_formatted": format_rupiah(operational_spent_d),
            "total_spent": to_money_number(all_spent_d),
            "total_spent_formatted": format_rupiah(all_spent_d),
            "tx_count": len(cat_txs),
            "operational_tx_count": len(op_txs),
            "avg_amount": to_money_number(avg_d),
            "avg_amount_formatted": format_rupiah(avg_d),
            "max_amount": to_money_number(max_d),
            "max_amount_formatted": format_rupiah(max_d),
            "pct_of_target": pct_of_target,
            "pct_of_monthly_budget": pct_of_monthly_budget,
            "transactions": cat_txs,
        }

    def get_category_analytics(
        self,
        year: int,
        month: int,
        as_of_date: date | None = None,
        *,
        months_back: int = 4,
    ) -> dict[str, Any]:
        """Menghitung analitik kategori interaktif: ranking, budget vs realisasi, MoM, tren mingguan & bulanan."""
        ref_date = as_of_date or get_today_wib()
        period, _ = self.get_or_default_budget_period(year, month)
        monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))
        allocations = self.list_budget_allocations(year, month)
        all_categories = self.list_categories(active_only=False)
        cat_lookup: dict[int, Category] = {
            int(c.id): c for c in all_categories if c.id is not None
        }
        alloc_pct_map: dict[int, float] = {
            int(a.category_id): float(a.percentage)
            for a in allocations
            if a.category_id is not None and float(a.percentage) > 0
        }

        cur_txs_all = self.list_period_transactions(year, month, include_deleted=False)
        cur_op_txs = self._filter_operational_month_expenses(
            cur_txs_all,
            year,
            month,
            ref_date,
            effective_start_date=period.effective_start_date,
            effective_end_date=period.effective_end_date,
        )

        prev_y, prev_m = shift_year_month(year, month, -1)
        prev_period = self.get_budget_period(prev_y, prev_m)
        prev_cutoff = prev_period.effective_start_date if prev_period is not None else None
        prev_cutoff_end = prev_period.effective_end_date if prev_period is not None else None
        prev_txs_all = self.list_period_transactions(prev_y, prev_m, include_deleted=False)
        _, prev_end = self.get_period_date_range(prev_y, prev_m)
        prev_op_txs = self._filter_operational_month_expenses(
            prev_txs_all,
            prev_y,
            prev_m,
            prev_end,
            effective_start_date=prev_cutoff,
            effective_end_date=prev_cutoff_end,
        )

        cur_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
        cur_counts: dict[int | None, int] = defaultdict(int)
        cur_max_tx: dict[int | None, Transaction] = {}
        cur_names: dict[int | None, str] = {}

        for tx in cur_op_txs:
            cid = int(tx.category_id) if tx.category_id is not None else None
            amt_d = to_money_decimal(tx.amount)
            cur_totals[cid] += amt_d
            cur_counts[cid] += 1
            if cid is not None and cid in cat_lookup:
                cur_names[cid] = cat_lookup[cid].name
            else:
                cur_names[cid] = tx.category_name or "Tanpa Kategori"
            prev_best = cur_max_tx.get(cid)
            if prev_best is None or amt_d > to_money_decimal(prev_best.amount):
                cur_max_tx[cid] = tx

        prev_totals: dict[int | None, Decimal] = defaultdict(lambda: Decimal("0.00"))
        prev_counts: dict[int | None, int] = defaultdict(int)
        for tx in prev_op_txs:
            cid = int(tx.category_id) if tx.category_id is not None else None
            prev_totals[cid] += to_money_decimal(tx.amount)
            prev_counts[cid] += 1
            if cid not in cur_names:
                if cid is not None and cid in cat_lookup:
                    cur_names[cid] = cat_lookup[cid].name
                else:
                    cur_names[cid] = tx.category_name or "Tanpa Kategori"

        for cid, pct in alloc_pct_map.items():
            if pct > 0 and cid not in cur_names and cid in cat_lookup:
                cur_names[cid] = cat_lookup[cid].name

        grand_cur_d = sum(cur_totals.values(), Decimal("0.00"))
        grand_prev_d = sum(prev_totals.values(), Decimal("0.00"))
        has_prev_month_data = grand_prev_d > Decimal("0.00") or len(prev_op_txs) > 0

        candidate_ids = set(cur_totals.keys()) | set(prev_totals.keys()) | set(alloc_pct_map.keys())
        category_rows: list[dict[str, Any]] = []
        for cid in candidate_ids:
            cname = cur_names.get(cid) or "Tanpa Kategori"
            cur_d = cur_totals.get(cid, Decimal("0.00"))
            prev_d = prev_totals.get(cid, Decimal("0.00"))
            cnt = cur_counts.get(cid, 0)
            prev_cnt = prev_counts.get(cid, 0)
            alloc_pct = alloc_pct_map.get(cid, 0.0) if cid is not None else 0.0
            alloc_amt_d = (
                (monthly_budget_d * Decimal(str(alloc_pct)) / Decimal("100")).quantize(Decimal("1"))
                if alloc_pct > 0 and monthly_budget_d > Decimal("0.00")
                else Decimal("0.00")
            )
            util_pct = (
                round(float((cur_d * Decimal("100")) / alloc_amt_d), 1)
                if alloc_amt_d > Decimal("0.00")
                else None
            )
            if alloc_amt_d <= Decimal("0.00"):
                alloc_status = "unallocated"
            elif util_pct is not None and util_pct > 100.0:
                alloc_status = "over_limit"
            elif util_pct is not None and util_pct >= 80.0:
                alloc_status = "near_limit"
            else:
                alloc_status = "safe"

            share_pct = (
                round(float((cur_d * Decimal("100")) / grand_cur_d), 1)
                if grand_cur_d > Decimal("0.00")
                else 0.0
            )
            avg_d = (cur_d / Decimal(cnt)).quantize(Decimal("0.01")) if cnt > 0 else Decimal("0.00")
            max_tx = cur_max_tx.get(cid)
            max_amt_d = to_money_decimal(max_tx.amount) if max_tx is not None else Decimal("0.00")

            delta_d = cur_d - prev_d
            if not has_prev_month_data or (prev_d == Decimal("0.00") and cur_d > Decimal("0.00")):
                mom_pct = None
                mom_dir = "no_prev"
            elif prev_d == Decimal("0.00") and cur_d == Decimal("0.00"):
                mom_pct = 0.0
                mom_dir = "flat"
            else:
                mom_pct = round(float((delta_d * Decimal("100")) / prev_d), 1)
                if delta_d > Decimal("0.00"):
                    mom_dir = "up"
                elif delta_d < Decimal("0.00"):
                    mom_dir = "down"
                else:
                    mom_dir = "flat"

            category_rows.append(
                {
                    "category_id": cid,
                    "category_name": cname,
                    "total_spent": to_money_number(cur_d),
                    "total_spent_formatted": format_rupiah(cur_d),
                    "share_percentage": share_pct,
                    "allocated_percentage": alloc_pct,
                    "allocated_amount": to_money_number(alloc_amt_d),
                    "allocated_amount_formatted": format_rupiah(alloc_amt_d),
                    "budget_utilization_pct": util_pct,
                    "allocation_status": alloc_status,
                    "tx_count": cnt,
                    "avg_amount": to_money_number(avg_d),
                    "avg_amount_formatted": format_rupiah(avg_d),
                    "max_amount": to_money_number(max_amt_d),
                    "max_amount_formatted": format_rupiah(max_amt_d),
                    "max_tx_description": (max_tx.description or cname) if max_tx is not None else "",
                    "max_tx_date": max_tx.transaction_date.isoformat() if max_tx is not None else None,
                    "prev_month_spent": to_money_number(prev_d),
                    "prev_month_spent_formatted": format_rupiah(prev_d),
                    "prev_month_tx_count": prev_cnt,
                    "has_prev_data": prev_d > Decimal("0.00"),
                    "mom_delta": to_money_number(delta_d),
                    "mom_delta_formatted": format_signed_rupiah(delta_d),
                    "mom_delta_pct": mom_pct,
                    "mom_direction": mom_dir,
                }
            )

        category_rows.sort(
            key=lambda r: (-float(r["total_spent"]), -float(r["allocated_amount"]), r["category_name"])
        )

        # MoM Summary keseluruhan
        mom_total_delta_d = grand_cur_d - grand_prev_d
        if not has_prev_month_data or grand_prev_d == Decimal("0.00"):
            mom_total_pct = None
            mom_direction = "no_prev" if grand_cur_d > Decimal("0.00") else "flat"
        else:
            mom_total_pct = round(float((mom_total_delta_d * Decimal("100")) / grand_prev_d), 1)
            if mom_total_delta_d > Decimal("0.00"):
                mom_direction = "up"
            elif mom_total_delta_d < Decimal("0.00"):
                mom_direction = "down"
            else:
                mom_direction = "flat"

        gainers = [r for r in category_rows if r["has_prev_data"] and r["mom_delta"] > 0]
        savers = [r for r in category_rows if r["has_prev_data"] and r["mom_delta"] < 0]
        top_gainer = max(gainers, key=lambda r: r["mom_delta"]) if gainers else None
        top_saver = min(savers, key=lambda r: r["mom_delta"]) if savers else None

        # Tren Mingguan per Kategori di periode aktif
        m_start, m_end = get_month_date_range(year, month)
        p_start, p_end = resolve_period_date_range(
            year, month, period.effective_start_date, period.effective_end_date
        )
        weekly_trends: list[dict[str, Any]] = []
        if p_start < m_start or p_end > m_end:
            for idx, (w_start, w_end) in enumerate(get_period_weeks(p_start, p_end), start=1):
                w_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
                w_total_d = Decimal("0.00")
                for tx in cur_op_txs:
                    if w_start <= tx.transaction_date <= w_end:
                        key = str(tx.category_id) if tx.category_id is not None else "none"
                        amt_d = to_money_decimal(tx.amount)
                        w_by_cat[key] += amt_d
                        w_total_d += amt_d
                w_label_range = format_period_range_short(w_start, w_end)
                weekly_trends.append(
                    {
                        "week_index": idx,
                        "label": f"M{idx} ({w_label_range})",
                        "start_date": w_start.isoformat(),
                        "end_date": w_end.isoformat(),
                        "total": to_money_number(w_total_d),
                        "total_formatted": format_rupiah(w_total_d),
                        "by_category": {k: to_money_number(v) for k, v in w_by_cat.items()},
                    }
                )
        else:
            days_in_month = get_days_in_month(year, month)
            week_ranges = [(1, 7), (8, 14), (15, 21), (22, 28)]
            if days_in_month >= 29:
                week_ranges.append((29, days_in_month))
            for idx, (start_day, end_day) in enumerate(week_ranges, start=1):
                w_start = date(year, month, start_day)
                w_end = date(year, month, min(end_day, days_in_month))
                w_by_cat = defaultdict(lambda: Decimal("0.00"))
                w_total_d = Decimal("0.00")
                for tx in cur_op_txs:
                    if w_start <= tx.transaction_date <= w_end:
                        key = str(tx.category_id) if tx.category_id is not None else "none"
                        amt_d = to_money_decimal(tx.amount)
                        w_by_cat[key] += amt_d
                        w_total_d += amt_d
                weekly_trends.append(
                    {
                        "week_index": idx,
                        "label": f"M{idx} ({start_day}-{min(end_day, days_in_month)})",
                        "start_date": w_start.isoformat(),
                        "end_date": w_end.isoformat(),
                        "total": to_money_number(w_total_d),
                        "total_formatted": format_rupiah(w_total_d),
                        "by_category": {k: to_money_number(v) for k, v in w_by_cat.items()},
                    }
                )

        # Tren Antar Bulan (multi-month) per Kategori
        monthly_trends: list[dict[str, Any]] = []
        safe_months_back = max(2, min(12, int(months_back)))
        for offset in range(-(safe_months_back - 1), 1):
            ty, tm = shift_year_month(year, month, offset)
            if ty == year and tm == month:
                m_op_txs = cur_op_txs
            else:
                t_period = self.get_budget_period(ty, tm)
                t_cutoff = t_period.effective_start_date if t_period is not None else None
                t_cutoff_end = t_period.effective_end_date if t_period is not None else None
                _, t_end = self.get_period_date_range(ty, tm)
                t_all = self.list_period_transactions(ty, tm, include_deleted=False)
                m_op_txs = self._filter_operational_month_expenses(
                    t_all,
                    ty,
                    tm,
                    min(ref_date, t_end) if (ty == ref_date.year and tm == ref_date.month) else t_end,
                    effective_start_date=t_cutoff,
                    effective_end_date=t_cutoff_end,
                )
            m_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
            m_total_d = Decimal("0.00")
            for tx in m_op_txs:
                key = str(tx.category_id) if tx.category_id is not None else "none"
                amt_d = to_money_decimal(tx.amount)
                m_by_cat[key] += amt_d
                m_total_d += amt_d
            monthly_trends.append(
                {
                    "year": ty,
                    "month": tm,
                    "label": format_month_year(ty, tm),
                    "total": to_money_number(m_total_d),
                    "total_formatted": format_rupiah(m_total_d),
                    "by_category": {k: to_money_number(v) for k, v in m_by_cat.items()},
                }
            )

        return {
            "year": int(year),
            "month": int(month),
            "month_label": format_month_year(year, month),
            "total_spent": to_money_number(grand_cur_d),
            "total_spent_formatted": format_rupiah(grand_cur_d),
            "monthly_budget": to_money_number(monthly_budget_d),
            "monthly_budget_formatted": format_rupiah(monthly_budget_d),
            "categories": category_rows,
            "mom_summary": {
                "current_month_label": format_month_year(year, month),
                "prev_month_label": format_month_year(prev_y, prev_m),
                "current_total": to_money_number(grand_cur_d),
                "current_total_formatted": format_rupiah(grand_cur_d),
                "prev_total": to_money_number(grand_prev_d),
                "prev_total_formatted": format_rupiah(grand_prev_d),
                "has_prev_month_data": has_prev_month_data,
                "delta_amount": to_money_number(mom_total_delta_d),
                "delta_amount_formatted": format_signed_rupiah(mom_total_delta_d),
                "delta_pct": mom_total_pct,
                "direction": mom_direction,
                "top_gainer": top_gainer,
                "top_saver": top_saver,
            },
            "weekly_trends": weekly_trends,
            "monthly_trends": monthly_trends,
        }



