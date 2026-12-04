"""Definisi dataclass domain dan hasil perhitungan budgeting Phase 1.

Seluruh nilai moneter menggunakan tipe `int` (integer rupiah), bukan `float`,
untuk menghindari kesalahan pembulatan floating-point.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class BudgetPeriod:
    """Konfigurasi budget untuk satu bulan kalender tertentu (unik per year-month)."""

    id: int | None
    year: int
    month: int
    monthly_budget: int
    default_daily_budget: int
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: int = 100_000
    period_closed: bool = False
    closed_at: datetime | None = None
    rollover_release_percentage: int = 100
    max_daily_rollover_cap: int | None = None
    protected_savings_buffer: int = 0
    reward_disbursed_at: datetime | None = None
    funding_mode: str = "manual"  # "manual" | "accounts"
    created_at: datetime | None = None
    updated_at: datetime | None = None



@dataclass
class Category:
    """Kategori transaksi pengeluaran."""

    id: int | None
    name: str
    transaction_type: str = "expense"
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class Transaction:
    """Entitas transaksi sumber (source of truth untuk seluruh perhitungan budget)."""

    id: int | None
    transaction_date: date
    transaction_type: str
    amount: int
    category_id: int | None
    description: str = ""
    is_reward: bool = False
    is_complete: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None
    category_name: str | None = None
    account_id: int | None = None
    account_name: str | None = None
    idempotency_hash: str | None = None


@dataclass
class ApplicationSetting:
    """Konfigurasi aplikasi key-value yang tersimpan di database."""

    key: str
    value: str
    description: str = ""
    updated_at: datetime | None = None


@dataclass(frozen=True)
class DailyBudgetSummary:
    """Ringkasan perhitungan budget untuk satu hari kalender."""

    target_date: date
    daily_base_budget: int
    opening_rollover: int
    available_before_monthly_cap: int
    monthly_remaining_before_today: int
    effective_available_today: int
    actual_today: int
    reward_spending_today: int
    closing_rollover: int
    is_monthly_cap_applied: bool
    guardrail_message: str | None
    is_elapsed: bool
    is_adherent: bool | None
    status_label: str
    status_tone: str  # "green" | "yellow" | "red" | "neutral"
    total_cash_outflow_today: int = 0
    usable_opening_rollover: int = 0
    rollover_guardrail_applied: bool = False


@dataclass(frozen=True)
class WeeklyBudgetSummary:
    """Ringkasan agregasi mingguan berdasarkan minggu kalender Senin–Minggu."""

    week_number: int
    start_date: date
    end_date: date
    days_in_week: int
    is_partial_week: bool
    completed_days_count: int
    adherent_days_count: int
    planned_base_budget: int
    opening_rollover: int
    total_available: int
    actual_expenses: int
    closing_rollover: int
    variance: int
    adherence_percentage: float | None
    status_label: str
    status_tone: str
    reward_expenses: int = 0
    total_cash_outflow: int = 0


@dataclass(frozen=True)
class ForecastSummary:
    """Hasil proyeksi pengeluaran akhir bulan."""

    reference_date: date
    period_status: str  # "past" | "current" | "future"
    total_days_in_month: int
    elapsed_days: int
    remaining_days: int
    actual_to_date: int
    average_daily_spending: int
    projected_end_of_month_spending: int
    projected_surplus_or_deficit: int
    is_projected_deficit: bool
    status_label: str
    status_tone: str
    explanation: str


@dataclass(frozen=True)
class MonthlyBudgetSummary:
    """Ringkasan lengkap budget bulanan."""

    year: int
    month: int
    reference_date: date
    period_status: str
    monthly_budget: int
    default_daily_budget: int
    expenses_to_date: int
    reward_expenses_to_date: int
    remaining_budget: int
    budget_utilization_pct: float
    total_days_in_month: int
    elapsed_days: int
    remaining_days: int
    time_elapsed_pct: float
    pacing_index: float | None
    pacing_status_label: str
    pacing_status_tone: str
    average_daily_spending: int
    required_daily_spending_limit: int | None
    projected_end_of_month_spending: int
    projected_surplus_or_deficit: int
    accumulated_rollover: int
    adherent_days_count: int
    daily_adherence_pct: float | None
    daily_adherence_status_label: str
    daily_adherence_status_tone: str
    weekly_adherence_pct: float | None
    weekly_adherence_status_label: str
    weekly_adherence_status_tone: str
    active_transaction_count: int
    core_budget_expense: int = 0
    reward_expense: int = 0
    total_cash_outflow: int = 0
    total_cash_inflow: int = 0
    net_cash_flow: int = 0


@dataclass
class Account:
    """Entitas akun keuangan (bank, e-wallet, tunai, tabungan, atau dompet reward)."""

    id: int | None
    name: str
    account_type: str  # "bank" | "ewallet" | "cash" | "savings" | "reward_wallet"
    initial_balance: int = 0
    current_balance: int = 0
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class IncomeEntry:
    """Entitas catatan pemasukan kas yang menambah saldo akun dan total_cash_inflow."""

    id: int | None
    period_id: int | None
    account_id: int
    entry_date: date
    amount: int
    source: str
    notes: str = ""
    is_deleted: bool = False
    created_at: datetime | None = None
    account_name: str | None = None
    idempotency_hash: str | None = None


@dataclass
class AccountTransfer:
    """Entitas perpindahan dana antar-akun dengan dukungan biaya admin (fee_amount)."""

    id: int | None
    from_account_id: int
    to_account_id: int
    transfer_date: date
    amount: int
    fee_amount: int = 0
    notes: str = ""
    fee_transaction_id: int | None = None
    created_at: datetime | None = None
    from_account_name: str | None = None
    to_account_name: str | None = None


@dataclass
class BalanceReconciliation:
    """Entitas rekonsiliasi saldo sistem terhadap saldo aktual akun."""

    id: int | None
    account_id: int
    reconciliation_date: date
    system_balance: int
    actual_balance: int
    discrepancy_amount: int
    notes: str = ""
    created_at: datetime | None = None
    account_name: str | None = None


@dataclass(frozen=True)
class LedgerSummary:
    """Ringkasan agregat seluruh akun personal ledger."""

    total_net_worth: int
    liquid_balance: int  # bank + ewallet + cash
    savings_balance: int  # savings
    reward_wallet_balance: int  # reward_wallet
    active_account_count: int
    accounts: list[Account] = field(default_factory=list)


@dataclass(frozen=True)
class RewardDisbursementResult:
    """Hasil penyaluran alokasi tabungan dan reward periode tertutup ke akun tujuan."""

    period: BudgetPeriod
    savings_amount: int
    reward_amount: int
    savings_transfer: AccountTransfer | None
    reward_transfer: AccountTransfer | None


@dataclass(frozen=True)
class KpiMetric:
    """Representasi terstruktur satu KPI dengan nilai, status, penjelasan, dan formula."""

    key: str
    label: str
    raw_value: int | float | None
    formatted_value: str
    status_label: str
    status_tone: str
    explanation: str
    formula: str


@dataclass(frozen=True)
class KpiReport:
    """Kumpulan seluruh KPI budgeting utama untuk periode aktif."""

    budget_utilization: KpiMetric
    time_elapsed: KpiMetric
    pacing_index: KpiMetric
    daily_adherence: KpiMetric
    weekly_adherence: KpiMetric
    forecast_variance: KpiMetric
    remaining_monthly_budget: KpiMetric
    closing_rollover: KpiMetric

    def as_list(self) -> list[KpiMetric]:
        """Mengembalikan seluruh KPI dalam urutan baku untuk ditampilkan atau diaudit."""
        return [
            self.budget_utilization,
            self.time_elapsed,
            self.pacing_index,
            self.daily_adherence,
            self.weekly_adherence,
            self.forecast_variance,
            self.remaining_monthly_budget,
            self.closing_rollover,
        ]


@dataclass(frozen=True)
class RewardEvaluation:
    """Hasil evaluasi kelayakan dan alokasi reward bulanan."""

    year: int
    month: int
    is_unlocked: bool
    status_label: str
    status_tone: str
    verified_monthly_savings: int
    savings_allocation: int
    reward_allowance: int
    next_month_buffer: int
    projected_savings_allocation: int
    projected_reward_allowance: int
    projected_next_month_buffer: int
    maximum_reward: int
    savings_percentage: int
    reward_percentage: int
    next_month_buffer_percentage: int
    min_adherence_required_pct: float
    actual_daily_adherence_pct: float | None
    incomplete_transaction_count: int
    uncategorized_transaction_count: int
    reward_cap_applied: bool
    period_closed: bool = False
    closed_at: datetime | None = None
    savings_label: str = "Surplus berdasarkan transaksi tercatat"
    lock_reasons: list[str] = field(default_factory=list)
    passed_checks: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CategoryBreakdownItem:
    """Ringkasan pengeluaran bulanan per kategori."""

    category_id: int | None
    category_name: str
    total_amount: int
    transaction_count: int
    percentage_of_expenses: float


@dataclass(frozen=True)
class DashboardSnapshot:
    """Agregasi lengkap satu periode bulan untuk UI dan audit layanan."""

    budget_period: BudgetPeriod
    reference_date: date
    focus_day: DailyBudgetSummary | None
    daily_summaries: list[DailyBudgetSummary]
    weekly_summaries: list[WeeklyBudgetSummary]
    monthly_summary: MonthlyBudgetSummary
    forecast: ForecastSummary
    kpi_report: KpiReport
    reward_evaluation: RewardEvaluation
    category_breakdown: list[CategoryBreakdownItem]
    transactions: list[Transaction]
    incomes: list[IncomeEntry] = field(default_factory=list)
    ledger_summary: LedgerSummary | None = None


@dataclass
class BudgetAllocation:
    """Alokasi persentase dan nominal bulanan per kategori pada Visual Budget Planner."""

    id: int | None
    year: int
    month: int
    category_id: int
    percentage: int
    allocated_amount: int = 0
    category_name: str | None = None
    updated_at: datetime | None = None


@dataclass
class BudgetFundingSource:
    """Sumber dana budget bulanan yang ditarik berdasarkan persentase saldo akun."""

    id: int | None
    year: int
    month: int
    account_id: int
    percentage: int
    drawn_amount: int = 0
    account_name: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class ProjectionInsights:
    """Analitik proyeksi otomatis bulan berjalan (jatah aman adaptif, burn rate, estimasi habis/surplus)."""

    period_status: str
    remaining_days: int
    adaptive_daily_safe_limit: int
    delta_vs_base_daily: int
    burn_rate_daily: int
    burn_rate_pct_of_base: float
    outcome_status: str  # "surplus" | "depleting" | "depleted" | "not_started" | "completed"
    outcome_tone: str  # "green" | "yellow" | "red" | "neutral"
    outcome_label: str
    estimated_depletion_date: date | None
    days_until_depleted: int | None
    projected_end_balance: int
    headline: str
    detail: str


@dataclass
class ReimbursementEntry:
    """Catatan talangan, reimburse, dan split bill 2 arah (piutang / utang)."""

    id: int | None
    direction: str  # "receivable" (Saya Talangin) | "payable" (Ditalangin Teman)
    transaction_date: date
    counterparty: str
    description: str
    category_id: int | None
    total_amount: int
    personal_share: int
    reimbursable_amount: int
    split_count: int = 1
    account_id: int | None = None
    linked_transaction_id: int | None = None
    status: str = "open"  # "open" | "settled"
    settlement_account_id: int | None = None
    settlement_date: date | None = None
    settled_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None
    category_name: str | None = None
    account_name: str | None = None
    settlement_account_name: str | None = None


@dataclass
class WealthAsset:
    """Item aset investasi atau aset tetap untuk perhitungan Kekayaan Bersih (Net Worth)."""

    id: int | None
    asset_group: str  # "investment" | "fixed"
    category: str
    name: str
    current_value: int
    acquisition_value: int = 0
    updated_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class WealthLiability:
    """Item utang jangka pendek atau jangka panjang beserta cicilan bulanan."""

    id: int | None
    liability_group: str  # "short_term" | "long_term"
    category: str
    name: str
    remaining_amount: int
    monthly_installment: int = 0
    due_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class NetWorthSnapshot:
    """Snapshot kekayaan bersih bulanan untuk melacak pertumbuhan (% growth) antar bulan."""

    id: int | None
    year: int
    month: int
    snapshot_date: date
    cash_assets: int
    investment_assets: int
    fixed_assets: int
    total_assets: int
    short_term_liabilities: int
    long_term_liabilities: int
    total_liabilities: int
    net_worth: int
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class FinancialRatioResult:
    """Hasil evaluasi satu rasio pada Financial Checkup otomatis."""

    key: str
    label: str
    raw_value: float | int | None
    formatted_value: str
    target_label: str
    status_label: str  # "Sehat" | "Waspada" | "Perlu Perbaikan" | "Belum Ada Data"
    status_tone: str  # "green" | "yellow" | "red" | "neutral"
    score: int | None  # 100 | 60 | 20 | None
    summary: str
    tip: str
    formula: str


@dataclass(frozen=True)
class FinancialCheckupReport:
    """Laporan lengkap Arus Kas & 6 Rasio Financial Checkup otomatis."""

    overall_score: int
    overall_status_label: str
    overall_status_tone: str
    monthly_income: int
    monthly_living_expense: int
    monthly_debt_payment: int
    monthly_saving_investment: int
    net_cash_flow: int
    emergency_fund_balance: int
    emergency_expense_basis: int
    total_assets: int
    total_liabilities: int
    income_source_note: str
    saving_source_note: str
    emergency_source_note: str
    ratios: list[FinancialRatioResult] = field(default_factory=list)

