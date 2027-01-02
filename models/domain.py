"""Definisi dataclass domain dan hasil perhitungan budgeting serta kekayaan.

Seluruh nilai moneter mendukung presisi 2 angka desimal (sen) yang dihitung
dengan `Decimal` dan disimpan sebagai `int | float` bersih tanpa error floating-point.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

MoneyAmount = int | float


@dataclass
class BudgetPeriod:
    """Konfigurasi budget untuk satu bulan kalender tertentu (unik per year-month)."""

    id: int | None
    year: int
    month: int
    monthly_budget: MoneyAmount
    default_daily_budget: MoneyAmount
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: MoneyAmount = 100_000
    period_closed: bool = False
    closed_at: datetime | None = None
    rollover_release_percentage: int = 100
    max_daily_rollover_cap: MoneyAmount | None = None
    protected_savings_buffer: MoneyAmount = 0
    reward_disbursed_at: datetime | None = None
    funding_mode: str = "manual"  # "manual" | "accounts"
    effective_start_date: date | None = None
    effective_end_date: date | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class Category:
    """Kategori transaksi pengeluaran."""

    id: int | None
    name: str
    transaction_type: str = "expense"
    is_active: bool = True
    budget_scope: str = "daily"
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class LockedPocket:
    """Amplop alokasi non-operasional (Kos, Subscription, Gift, Buffer, Tabungan)."""

    id: int | None
    name: str
    pocket_type: str = "savings_buffer"  # "savings_buffer" | "routine_obligation" | "other"
    allocated_amount: MoneyAmount = 0
    account_id: int | None = None
    notes: str = ""
    is_active: bool = True
    spent_amount: MoneyAmount = 0
    remaining_amount: MoneyAmount = 0
    account_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class Transaction:
    """Entitas transaksi sumber (source of truth untuk seluruh perhitungan budget)."""

    id: int | None
    transaction_date: date
    transaction_type: str
    amount: MoneyAmount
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
    locked_pocket_id: int | None = None
    locked_pocket_name: str | None = None
    split_bill_id: int | None = None
    category_budget_scope: str = "daily"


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
    daily_base_budget: MoneyAmount
    opening_rollover: MoneyAmount
    available_before_monthly_cap: MoneyAmount
    monthly_remaining_before_today: MoneyAmount
    effective_available_today: MoneyAmount
    actual_today: MoneyAmount
    reward_spending_today: MoneyAmount
    closing_rollover: MoneyAmount
    is_monthly_cap_applied: bool
    guardrail_message: str | None
    is_elapsed: bool
    is_adherent: bool | None
    status_label: str
    status_tone: str  # "green" | "yellow" | "red" | "neutral"
    total_cash_outflow_today: MoneyAmount = 0
    usable_opening_rollover: MoneyAmount = 0
    rollover_guardrail_applied: bool = False
    is_before_cutoff: bool = False
    locked_pocket_spending_today: MoneyAmount = 0
    is_custom_override: bool = False
    is_after_cutoff: bool = False


@dataclass(frozen=True)
class WeeklyBudgetSummary:
    """Ringkasan agregasi mingguan berdasarkan minggu kalender Senin sampai Minggu."""

    week_number: int
    start_date: date
    end_date: date
    days_in_week: int
    is_partial_week: bool
    completed_days_count: int
    adherent_days_count: int
    planned_base_budget: MoneyAmount
    opening_rollover: MoneyAmount
    total_available: MoneyAmount
    actual_expenses: MoneyAmount
    closing_rollover: MoneyAmount
    variance: MoneyAmount
    adherence_percentage: float | None
    status_label: str
    status_tone: str
    reward_expenses: MoneyAmount = 0
    total_cash_outflow: MoneyAmount = 0
    locked_pocket_expenses: MoneyAmount = 0


@dataclass(frozen=True)
class ForecastSummary:
    """Hasil proyeksi pengeluaran akhir bulan."""

    reference_date: date
    period_status: str  # "past" | "current" | "future"
    total_days_in_month: int
    elapsed_days: int
    remaining_days: int
    actual_to_date: MoneyAmount
    average_daily_spending: MoneyAmount
    projected_end_of_month_spending: MoneyAmount
    projected_surplus_or_deficit: MoneyAmount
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
    monthly_budget: MoneyAmount
    default_daily_budget: MoneyAmount
    expenses_to_date: MoneyAmount
    reward_expenses_to_date: MoneyAmount
    remaining_budget: MoneyAmount
    budget_utilization_pct: float
    total_days_in_month: int
    elapsed_days: int
    remaining_days: int
    time_elapsed_pct: float
    pacing_index: float | None
    pacing_status_label: str
    pacing_status_tone: str
    average_daily_spending: MoneyAmount
    required_daily_spending_limit: MoneyAmount | None
    projected_end_of_month_spending: MoneyAmount
    projected_surplus_or_deficit: MoneyAmount
    accumulated_rollover: MoneyAmount
    adherent_days_count: int
    daily_adherence_pct: float | None
    daily_adherence_status_label: str
    daily_adherence_status_tone: str
    weekly_adherence_pct: float | None
    weekly_adherence_status_label: str
    weekly_adherence_status_tone: str
    active_transaction_count: int
    core_budget_expense: MoneyAmount = 0
    reward_expense: MoneyAmount = 0
    total_cash_outflow: MoneyAmount = 0
    total_cash_inflow: MoneyAmount = 0
    net_cash_flow: MoneyAmount = 0
    effective_start_date: date | None = None
    active_days_in_month: int = 0
    locked_pocket_expense: MoneyAmount = 0
    effective_end_date: date | None = None


@dataclass
class Account:
    """Entitas akun keuangan (bank, e-wallet, tunai, tabungan, atau dompet reward)."""

    id: int | None
    name: str
    account_type: str  # "bank" | "ewallet" | "cash" | "savings" | "reward_wallet"
    initial_balance: MoneyAmount = 0
    current_balance: MoneyAmount = 0
    is_active: bool = True
    interest_enabled: bool = False
    interest_rate_pa: float = 0.0
    interest_frequency: str = "daily"  # "daily" | "monthly"
    interest_day: int = 1
    interest_day_count: int = 365
    interest_rounding: str = "floor_rupiah"  # "floor_rupiah" | "ceil_rupiah" | "two_decimals"
    interest_start_date: date | None = None
    interest_tax_mode: str = "auto_id_7_5m"  # "auto_id_7_5m" | "custom_rate" | "none"
    interest_tax_rate: float = 0.0
    admin_fee_enabled: bool = False
    monthly_admin_fee: MoneyAmount = 0
    admin_fee_day: int = 1
    admin_fee_affects_budget: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class IncomeEntry:
    """Entitas catatan pemasukan kas yang menambah saldo akun dan total_cash_inflow."""

    id: int | None
    period_id: int | None
    account_id: int
    entry_date: date
    amount: MoneyAmount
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
    amount: MoneyAmount
    fee_amount: MoneyAmount = 0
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
    system_balance: MoneyAmount
    actual_balance: MoneyAmount
    discrepancy_amount: MoneyAmount
    notes: str = ""
    created_at: datetime | None = None
    account_name: str | None = None


@dataclass(frozen=True)
class LedgerSummary:
    """Ringkasan agregat seluruh akun personal ledger dan informasi pos terkunci."""

    total_net_worth: MoneyAmount
    liquid_balance: MoneyAmount
    savings_balance: MoneyAmount
    reward_wallet_balance: MoneyAmount
    active_account_count: int
    accounts: list[Account] = field(default_factory=list)
    locked_savings_buffer_total: MoneyAmount = 0
    locked_obligation_total: MoneyAmount = 0
    locked_other_total: MoneyAmount = 0
    locked_pocket_total: MoneyAmount = 0
    free_liquid_balance: MoneyAmount = 0
    active_receivables_total: MoneyAmount = 0
    active_payables_total: MoneyAmount = 0


@dataclass(frozen=True)
class RewardDisbursementResult:
    """Hasil penyaluran alokasi tabungan dan reward periode tertutup ke akun tujuan."""

    period: BudgetPeriod
    savings_amount: MoneyAmount
    reward_amount: MoneyAmount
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
    verified_monthly_savings: MoneyAmount
    savings_allocation: MoneyAmount
    reward_allowance: MoneyAmount
    next_month_buffer: MoneyAmount
    projected_savings_allocation: MoneyAmount
    projected_reward_allowance: MoneyAmount
    projected_next_month_buffer: MoneyAmount
    maximum_reward: MoneyAmount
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
    total_amount: MoneyAmount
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
    allocated_amount: MoneyAmount = 0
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
    drawn_amount: MoneyAmount = 0
    account_name: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class ProjectionInsights:
    """Analitik proyeksi otomatis bulan berjalan (jatah aman adaptif, burn rate, estimasi habis/surplus)."""

    period_status: str
    remaining_days: int
    adaptive_daily_safe_limit: MoneyAmount
    delta_vs_base_daily: MoneyAmount
    burn_rate_daily: MoneyAmount
    burn_rate_pct_of_base: float
    outcome_status: str  # "surplus" | "depleting" | "depleted" | "not_started" | "completed"
    outcome_tone: str  # "green" | "yellow" | "red" | "neutral"
    outcome_label: str
    estimated_depletion_date: date | None
    days_until_depleted: int | None
    projected_end_balance: MoneyAmount
    headline: str
    detail: str


@dataclass
class ReimbursementPayment:
    """Riwayat cicilan atau pelunasan utang dan piutang."""

    id: int | None
    reimbursement_id: int
    account_id: int | None
    payment_date: date
    amount: MoneyAmount
    notes: str = ""
    account_name: str | None = None
    created_at: datetime | None = None


@dataclass
class ReimbursementEntry:
    """Catatan utang dan piutang (manual maupun otomatis dari Split Bill)."""

    id: int | None
    direction: str  # "receivable" (Piutang) | "payable" (Utang)
    transaction_date: date
    counterparty: str
    description: str
    category_id: int | None
    total_amount: MoneyAmount
    personal_share: MoneyAmount
    reimbursable_amount: MoneyAmount
    split_count: int = 1
    account_id: int | None = None
    linked_transaction_id: int | None = None
    status: str = "open"  # "open" | "partial" | "settled"
    settlement_account_id: int | None = None
    settlement_date: date | None = None
    settled_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None
    category_name: str | None = None
    account_name: str | None = None
    settlement_account_name: str | None = None
    paid_amount: MoneyAmount = 0
    due_date: date | None = None
    debt_category: str = ""
    split_bill_id: int | None = None
    payments: list[ReimbursementPayment] = field(default_factory=list)


@dataclass
class PersonProfile:
    """Profil kontak orang dengan nama utama, daftar alias custom, dan catatan rekening opsional."""

    id: int | None
    canonical_name: str
    normalized_key: str = ""
    aliases: list[str] = field(default_factory=list)
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class SplitBillItem:
    """Satu baris item pada struk Split Bill."""

    id: int | None
    split_bill_id: int | None
    item_name: str
    qty: float = 1.0
    unit_price: MoneyAmount = 0
    subtotal: MoneyAmount = 0
    assignments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SplitBill:
    """Catatan Split Bill bergaya GoPay lengkap dengan item dan porsi tiap orang."""

    id: int | None
    transaction_date: date
    merchant: str
    category_id: int | None
    payer_type: str = "self"  # "self" | "other"
    payer_name: str = "Saya"
    account_id: int | None = None
    subtotal: MoneyAmount = 0
    tax_amount: MoneyAmount = 0
    service_amount: MoneyAmount = 0
    fee_amount: MoneyAmount = 0
    discount_amount: MoneyAmount = 0
    grand_total: MoneyAmount = 0
    personal_share: MoneyAmount = 0
    distribution_mode: str = "proportional"  # "proportional" | "equal"
    participants: list[str] = field(default_factory=list)
    shares: list[dict[str, Any]] = field(default_factory=list)
    linked_transaction_id: int | None = None
    destination_account_info: str = ""
    notes: str = ""
    category_name: str | None = None
    account_name: str | None = None
    items: list[SplitBillItem] = field(default_factory=list)
    deleted_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class WealthCustomCategory:
    """Kategori custom untuk Aset, Utang, atau Target Finansial pada Mode Kekayaan."""

    id: int | None
    entity_type: str  # "asset" | "liability" | "goal"
    name: str
    parent_group: str  # "liquid"|"investment"|"fixed" | "short_term"|"long_term" | "goal"
    is_active: bool = True
    created_at: datetime | None = None


@dataclass
class WealthAsset:
    """Item aset kas likuid, investasi, atau aset tetap untuk Kekayaan Bersih (Net Worth)."""

    id: int | None
    asset_group: str  # "liquid" | "investment" | "fixed"
    category: str
    name: str
    current_value: MoneyAmount
    acquisition_value: MoneyAmount = 0
    updated_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class WealthAssetMovement:
    """Riwayat aksi Top-Up, Tarik, atau Update Nilai Pasar pada satu item aset."""

    id: int | None
    asset_id: int
    movement_type: str  # "topup" | "withdraw" | "revalue"
    amount: MoneyAmount = 0
    previous_value: MoneyAmount = 0
    new_value: MoneyAmount = 0
    delta_value: MoneyAmount = 0
    account_id: int | None = None
    account_name: str | None = None
    movement_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None


@dataclass
class WealthLiability:
    """Item utang jangka pendek atau jangka panjang beserta cicilan bulanan."""

    id: int | None
    liability_group: str  # "short_term" | "long_term"
    category: str
    name: str
    remaining_amount: MoneyAmount
    monthly_installment: MoneyAmount = 0
    due_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class WealthLiabilityPayment:
    """Riwayat pembayaran atau cicilan utang manual pada Mode Kekayaan."""

    id: int | None
    liability_id: int
    amount: MoneyAmount
    account_id: int | None = None
    account_name: str | None = None
    liability_name: str | None = None
    payment_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None


@dataclass
class NetWorthSnapshot:
    """Snapshot kekayaan bersih bulanan untuk melacak pertumbuhan (% growth) antar bulan."""

    id: int | None
    year: int
    month: int
    snapshot_date: date
    cash_assets: MoneyAmount
    investment_assets: MoneyAmount
    fixed_assets: MoneyAmount
    total_assets: MoneyAmount
    short_term_liabilities: MoneyAmount
    long_term_liabilities: MoneyAmount
    total_liabilities: MoneyAmount
    net_worth: MoneyAmount
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class FinancialGoal:
    """Target finansial (Dana Darurat, Target Net Worth, DP Rumah, Liburan, dll.)."""

    id: int | None
    name: str
    category: str
    target_amount: MoneyAmount
    current_amount: MoneyAmount = 0
    monthly_contribution: MoneyAmount = 0
    target_date: date | None = None
    notes: str = ""
    linked_account_id: int | None = None
    linked_pocket_id: int | None = None
    linked_asset_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class FinancialGoalContribution:
    """Riwayat penambahan dana langsung pada Target Finansial."""

    id: int | None
    goal_id: int
    amount: MoneyAmount
    account_id: int | None = None
    account_name: str | None = None
    contribution_date: date | None = None
    notes: str = ""
    created_at: datetime | None = None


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
    monthly_income: MoneyAmount
    monthly_living_expense: MoneyAmount
    monthly_debt_payment: MoneyAmount
    monthly_saving_investment: MoneyAmount
    net_cash_flow: MoneyAmount
    emergency_fund_balance: MoneyAmount
    emergency_expense_basis: MoneyAmount
    total_assets: MoneyAmount
    total_liabilities: MoneyAmount
    income_source_note: str
    saving_source_note: str
    emergency_source_note: str
    ratios: list[FinancialRatioResult] = field(default_factory=list)


@dataclass
class AccountAutomationLog:
    """Riwayat eksekusi bunga otomatis atau biaya admin bulanan per rekening."""

    id: int | None
    account_id: int
    rule_type: str  # "interest" | "admin_fee"
    effective_date: date
    status: str = "applied"  # "applied" | "skipped"
    base_balance: MoneyAmount = 0
    gross_amount: MoneyAmount = 0
    tax_amount: MoneyAmount = 0
    net_amount: MoneyAmount = 0
    affects_budget: bool = False
    linked_transaction_id: int | None = None
    notes: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    account_name: str | None = None


@dataclass
class RecurringTransaction:
    """Template transaksi rutin bulanan (tagihan kos, internet, langganan, atau pemasukan rutin)."""

    id: int | None
    name: str
    tx_type: str  # "pengeluaran" | "pemasukan" | "pos_terkunci"
    amount: MoneyAmount
    category_id: int | None = None
    account_id: int | None = None
    locked_pocket_id: int | None = None
    due_day: int = 1
    income_source: str = "Lainnya"
    notes: str = ""
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None
    category_name: str | None = None
    account_name: str | None = None
    locked_pocket_name: str | None = None


@dataclass
class RecurringOccurrence:
    """Status eksekusi per bulan untuk template transaksi rutin agar tidak tercatat ganda."""

    id: int | None
    template_id: int
    year: int
    month: int
    status: str  # "recorded" | "skipped"
    action_date: date | None = None
    linked_transaction_id: int | None = None
    linked_income_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class DailyBudgetOverride:
    """Override jatah harian custom untuk tanggal tertentu pada periode bulan aktif."""

    id: int | None
    year: int
    month: int
    target_date: date
    custom_amount: MoneyAmount
    notes: str = ""
    updated_at: datetime | None = None


@dataclass
class CategoryKeyword:
    """Aturan kamus keyword otomatis untuk memetakan kata kunci deskripsi ke kategori."""

    id: int | None
    keyword: str
    category_id: int
    category_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


