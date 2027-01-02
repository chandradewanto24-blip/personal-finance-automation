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
    locked_pocket_id: int | None = None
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
    locked_pocket_id: int | None = None
    description: str = ""
    is_reward: bool = False
    is_complete: bool = True


class TransactionUpdateRequest(BaseModel):
    transaction_date: str
    amount: int | float | str
    category_id: int | None = None
    account_id: int | None = None
    locked_pocket_id: int | None = None
    clear_locked_pocket: bool = False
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


class IncomeUpdateRequest(BaseModel):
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
    effective_start_date: str | None = None
    update_effective_start_date: bool = False
    effective_end_date: str | None = None
    update_effective_end_date: bool = False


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


class AiConfigSaveRequest(BaseModel):
    model_override: str = ""


class CategoryCreateRequest(BaseModel):
    name: str
    budget_scope: str = "daily"


class CategoryUpdateRequest(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    budget_scope: str | None = None


class LockedPocketSaveRequest(BaseModel):
    name: str
    pocket_type: str = "savings_buffer"
    allocated_amount: int | float | str = 0
    account_id: int | None = None
    source_account_id: int | None = None
    notes: str = ""
    is_active: bool = True


class LockedPocketUseRequest(BaseModel):
    amount: int | float | str
    transaction_date: str | None = None
    account_id: int | None = None
    category_id: int | None = None
    description: str = ""


class DailyOverridesSaveRequest(BaseModel):
    year: int
    month: int
    dates: list[str]
    custom_amount: int | float | str | None = None
    reset_to_auto: bool = False
    notes: str = ""


class DailyOverridePresetRequest(BaseModel):
    year: int
    month: int
    preset_type: str = "weekday_weekend"
    weekday_amount: int | float | str | None = None
    weekend_amount: int | float | str | None = None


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
    percentage: int = Field(default=0, ge=0, le=100)
    allocated_amount: int | float | str | None = None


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
    effective_start_date: str | None = None
    update_effective_start_date: bool = False
    effective_end_date: str | None = None
    update_effective_end_date: bool = False


class StartNewPeriodRequest(BaseModel):
    start_date: str
    end_date: str | None = None
    monthly_budget: int | float | str | None = None
    copy_previous_plan: bool = True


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
    due_date: str | None = None
    debt_category: str = ""
    split_bill_id: int | None = None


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
    due_date: str | None = None
    debt_category: str = ""
    split_bill_id: int | None = None


class ReimbursementSettleRequest(BaseModel):
    settlement_account_id: int
    settlement_date: str | None = None


class ReimbursementPaymentRequest(BaseModel):
    account_id: int
    amount: int | float | str
    payment_date: str | None = None
    notes: str = ""


class PersonSettleRequest(BaseModel):
    person_key: str
    mode: str = "net_settle"  # net_settle | installment
    account_id: int | None = None
    amount: int | float | str | None = None
    direction: str | None = None
    payment_date: str | None = None
    notes: str = ""
    target_reimb_id: int | None = None


class PersonMergeRequest(BaseModel):
    source_names: list[str]
    target_name: str
    notes: str = ""


class PersonProfileSaveRequest(BaseModel):
    canonical_name: str
    aliases: list[str] | str | None = None
    notes: str = ""


class SplitBillItemAssignmentInput(BaseModel):
    participant: str
    qty: float = 1.0
    amount: int | float | str | None = None


class SplitBillItemInput(BaseModel):
    item_name: str
    qty: float = 1.0
    unit_price: int | float | str = 0
    subtotal: int | float | str | None = None
    assignments: list[SplitBillItemAssignmentInput | str] = Field(default_factory=list)


class SplitBillCalculateRequest(BaseModel):
    items: list[SplitBillItemInput] = Field(default_factory=list)
    participants: list[str] = Field(default_factory=lambda: ["Saya"])
    tax_amount: int | float | str = 0
    service_amount: int | float | str = 0
    fee_amount: int | float | str = 0
    discount_amount: int | float | str = 0
    distribution_mode: str = "proportional"
    merchant: str = ""
    transaction_date: str | None = None
    payer_type: str = "self"
    payer_name: str = "Saya"
    destination_account_info: str = ""
    notes: str = ""


class SplitBillCreateRequest(BaseModel):
    transaction_date: str
    merchant: str
    items: list[SplitBillItemInput]
    participants: list[str]
    category_id: int | None = None
    payer_type: str = "self"
    payer_name: str = "Saya"
    account_id: int | None = None
    tax_amount: int | float | str = 0
    service_amount: int | float | str = 0
    fee_amount: int | float | str = 0
    discount_amount: int | float | str = 0
    distribution_mode: str = "proportional"
    destination_account_info: str = ""
    notes: str = ""
    due_date: str | None = None


class SplitBillUpdateRequest(SplitBillCreateRequest):
    pass


class OrphanCleanupRequest(BaseModel):
    reimbursement_ids: list[int] | None = None
    account_id: int | None = None


class WealthCustomCategorySaveRequest(BaseModel):
    entity_type: str = "asset"  # asset | liability | goal
    name: str
    parent_group: str = ""


class WealthAssetSaveRequest(BaseModel):
    asset_group: str = "investment"  # liquid | investment | fixed
    category: str
    name: str
    current_value: int | float | str
    acquisition_value: int | float | str = 0
    updated_date: str | None = None
    notes: str = ""


class WealthAssetMovementRequest(BaseModel):
    amount: int | float | str
    movement_date: str | None = None
    account_id: int | None = None
    notes: str = ""


class WealthAssetRevalueRequest(BaseModel):
    new_value: int | float | str
    movement_date: str | None = None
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
    linked_account_id: int | None = None
    linked_pocket_id: int | None = None
    linked_asset_id: int | None = None


class FinancialGoalContributeRequest(BaseModel):
    amount: int | float | str
    contribution_date: str | None = None
    account_id: int | None = None
    notes: str = ""


class WealthLiabilityPaymentRequest(BaseModel):
    amount: int | float | str
    payment_date: str | None = None
    account_id: int | None = None
    notes: str = ""


class WealthSettingsSaveRequest(BaseModel):
    include_receivables: bool = True
    include_payables: bool = True


class AccountAutomationRulesRequest(BaseModel):
    interest_enabled: bool = False
    interest_rate_pa: int | float | str = 0
    interest_frequency: str = "daily"
    interest_day: int = 1
    interest_day_count: int = 365
    interest_rounding: str = "floor_rupiah"
    interest_start_date: str | None = None
    interest_tax_mode: str = "auto_id_7_5m"
    interest_tax_rate: int | float | str = 0
    admin_fee_enabled: bool = False
    monthly_admin_fee: int | float | str = 0
    admin_fee_day: int = 1
    admin_fee_affects_budget: bool = False
    run_immediately: bool = False


class AccountAutomationRunRequest(BaseModel):
    as_of_date: str | None = None
    account_id: int | None = None


class AccountAutomationLogUpdateRequest(BaseModel):
    amount: int | float | str
    tax_amount: int | float | str = 0
    notes: str = ""


class RecurringTransactionSaveRequest(BaseModel):
    name: str
    tx_type: str = "pengeluaran"
    amount: int | float | str
    category_id: int | None = None
    account_id: int | None = None
    locked_pocket_id: int | None = None
    due_day: int = 1
    income_source: str = "Lainnya"
    notes: str = ""
    is_active: bool = True


class RecurringActionRequest(BaseModel):
    year: int | None = None
    month: int | None = None
    action_date: str | None = None


class TransactionCategoryPatchRequest(BaseModel):
    category_id: int


class CategoryKeywordSaveRequest(BaseModel):
    keyword: str
    category_id: int


class DismissDataCheckHintRequest(BaseModel):
    hint_key: str
