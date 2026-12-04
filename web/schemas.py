"""Skema payload request Pydantic untuk REST API Catatan Keuangan."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ClosePeriodRequest(BaseModel):
    confirmed: bool = False
    as_of_date: str | None = None


class DisburseRequest(BaseModel):
    source_account_id: int | None = None
    savings_account_id: int | None = None
    reward_account_id: int | None = None
    disbursement_date: str | None = None
    as_of_date: str | None = None


class QuickInputParseRequest(BaseModel):
    text: str = ""
    reference_date: str | None = None


class QuickInputCommitRequest(BaseModel):
    kind: str = "expense"  # expense | income | transfer
    entry_date: str
    amount: int | float | str
    description: str = ""
    category_id: int | None = None
    account_id: int | None = None
    is_reward: bool = False
    income_source: str | None = None
    from_account_id: int | None = None
    to_account_id: int | None = None
    fee_amount: int | float | str = 0


class TransactionCreateRequest(BaseModel):
    transaction_date: str
    amount: int | float | str
    category_id: int | None = None
    account_id: int | None = None
    description: str = ""
    is_reward: bool = False
    is_complete: bool = True


class TransactionUpdateRequest(BaseModel):
    transaction_date: str
    amount: int | float | str
    category_id: int | None = None
    account_id: int | None = None
    description: str = ""
    is_reward: bool = False
    is_complete: bool = True


class CsvCommitRequest(BaseModel):
    csv_content: str | None = None
    use_sample: bool = False
    account_id: int | None = None
    date_col: str | None = None
    description_col: str | None = None
    amount_col: str | None = None
    debit_col: str | None = None
    credit_col: str | None = None
    type_col: str | None = None
    category_col: str | None = None
    reward_col: str | None = None
    selected_row_numbers: list[int] | None = None
    reference_date: str | None = None


class AccountCreateRequest(BaseModel):
    name: str
    account_type: str
    initial_balance: int | float | str = 0


class AccountUpdateRequest(BaseModel):
    name: str
    account_type: str
    initial_balance: int | float | str = 0
    is_active: bool = True


class IncomeCreateRequest(BaseModel):
    account_id: int
    entry_date: str
    amount: int | float | str
    source: str
    notes: str = ""


class TransferCreateRequest(BaseModel):
    from_account_id: int
    to_account_id: int
    transfer_date: str
    amount: int | float | str
    fee_amount: int | float | str = 0
    notes: str = ""


class ReconciliationCreateRequest(BaseModel):
    account_id: int
    reconciliation_date: str | None = None
    actual_balance: int | float | str
    notes: str = ""


class BudgetPeriodSaveRequest(BaseModel):
    monthly_budget: int | float | str
    default_daily_budget: int | float | str
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: int | float | str = 100_000
    rollover_release_percentage: int = 100
    max_daily_rollover_cap: int | float | str | None = 0
    protected_savings_buffer: int | float | str = 0


class SystemDefaultsSaveRequest(BaseModel):
    default_monthly_budget: int | float | str
    default_daily_budget: int | float | str
    default_savings_percentage: int = 80
    default_reward_percentage: int = 10
    default_next_month_buffer_percentage: int = 10
    default_maximum_reward: int | float | str = 100_000
    reward_min_adherence_pct: float = Field(default=80.0)
    default_rollover_release_percentage: int = 100
    default_max_daily_rollover_cap: int | float | str = 0
    default_protected_savings_buffer: int | float | str = 0


class CategoryCreateRequest(BaseModel):
    name: str


class CategoryUpdateRequest(BaseModel):
    name: str
    is_active: bool = True


class LoadDemoRequest(BaseModel):
    reference_date: str | None = None


class SheetsSyncNowRequest(BaseModel):
    direction: str = "pull"  # pull | push | both
    as_of_date: str | None = None


class SheetsWebhookRequest(BaseModel):
    sheet_name: str | None = None
    range: str | None = None
    source: str | None = None
    secret: str | None = None


class FundingSourceInput(BaseModel):
    account_id: int
    percentage: int = Field(ge=0, le=100)


class CategoryAllocationInput(BaseModel):
    category_id: int
    percentage: int = Field(ge=0, le=100)


class BudgetPlannerSaveRequest(BaseModel):
    funding_mode: str = "manual"
    monthly_budget: int | float | str | None = None
    default_daily_budget: int | float | str | None = None
    funding_sources: list[FundingSourceInput] | None = None
    category_allocations: list[CategoryAllocationInput] | None = None
    savings_percentage: int | None = None
    reward_percentage: int | None = None
    next_month_buffer_percentage: int | None = None
    maximum_reward: int | float | str | None = None
    rollover_release_percentage: int | None = None
    max_daily_rollover_cap: int | float | str | None = None
    protected_savings_buffer: int | float | str | None = None
    update_rollover_cap: bool = False


class ReimbursementCreateRequest(BaseModel):
    direction: str = "receivable"  # receivable | payable
    transaction_date: str
    counterparty: str
    description: str = ""
    category_id: int | None = None
    total_amount: int | float | str
    personal_share: int | float | str = 0
    reimbursable_amount: int | float | str | None = None
    split_count: int = 1
    account_id: int | None = None


class ReimbursementUpdateRequest(BaseModel):
    direction: str = "receivable"
    transaction_date: str
    counterparty: str
    description: str = ""
    category_id: int | None = None
    total_amount: int | float | str
    personal_share: int | float | str = 0
    reimbursable_amount: int | float | str | None = None
    split_count: int = 1
    account_id: int | None = None


class ReimbursementSettleRequest(BaseModel):
    settlement_account_id: int
    settlement_date: str | None = None


class WealthAssetSaveRequest(BaseModel):
    asset_group: str = "investment"  # investment | fixed
    category: str
    name: str
    current_value: int | float | str
    acquisition_value: int | float | str = 0
    updated_date: str | None = None
    notes: str = ""


class WealthLiabilitySaveRequest(BaseModel):
    liability_group: str = "short_term"  # short_term | long_term
    category: str
    name: str
    remaining_amount: int | float | str
    monthly_installment: int | float | str = 0
    due_date: str | None = None
    notes: str = ""


class NetWorthSnapshotCaptureRequest(BaseModel):
    year: int | None = None
    month: int | None = None
    snapshot_date: str | None = None
    notes: str = ""


class NetWorthSnapshotSaveRequest(BaseModel):
    year: int
    month: int
    snapshot_date: str | None = None
    cash_assets: int | float | str = 0
    investment_assets: int | float | str = 0
    fixed_assets: int | float | str = 0
    short_term_liabilities: int | float | str = 0
    long_term_liabilities: int | float | str = 0
    notes: str = ""


class CheckupAssumptionsSaveRequest(BaseModel):
    emergency_fund_override: int | float | str | None = None
    monthly_income_override: int | float | str | None = None
    monthly_saving_override: int | float | str | None = None
    monthly_expense_override: int | float | str | None = None


class FinancialGoalSaveRequest(BaseModel):
    name: str
    category: str = "Target Lainnya"
    target_amount: int | float | str
    current_amount: int | float | str = 0
    monthly_contribution: int | float | str = 0
    target_date: str | None = None
    notes: str = ""

