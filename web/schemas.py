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
    amount: int | str
    description: str = ""
    category_id: int | None = None
    account_id: int | None = None
    is_reward: bool = False
    income_source: str | None = None
    from_account_id: int | None = None
    to_account_id: int | None = None
    fee_amount: int | str = 0


class TransactionCreateRequest(BaseModel):
    transaction_date: str
    amount: int | str
    category_id: int | None = None
    account_id: int | None = None
    description: str = ""
    is_reward: bool = False
    is_complete: bool = True


class TransactionUpdateRequest(BaseModel):
    transaction_date: str
    amount: int | str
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
    initial_balance: int | str = 0


class AccountUpdateRequest(BaseModel):
    name: str
    account_type: str
    initial_balance: int | str = 0
    is_active: bool = True


class IncomeCreateRequest(BaseModel):
    account_id: int
    entry_date: str
    amount: int | str
    source: str
    notes: str = ""


class TransferCreateRequest(BaseModel):
    from_account_id: int
    to_account_id: int
    transfer_date: str
    amount: int | str
    fee_amount: int | str = 0
    notes: str = ""


class ReconciliationCreateRequest(BaseModel):
    account_id: int
    reconciliation_date: str | None = None
    actual_balance: int | str
    notes: str = ""


class BudgetPeriodSaveRequest(BaseModel):
    monthly_budget: int | str
    default_daily_budget: int | str
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: int | str = 100_000
    rollover_release_percentage: int = 100
    max_daily_rollover_cap: int | str | None = 0
    protected_savings_buffer: int | str = 0


class SystemDefaultsSaveRequest(BaseModel):
    default_monthly_budget: int | str
    default_daily_budget: int | str
    default_savings_percentage: int = 80
    default_reward_percentage: int = 10
    default_next_month_buffer_percentage: int = 10
    default_maximum_reward: int | str = 100_000
    reward_min_adherence_pct: float = Field(default=80.0)
    default_rollover_release_percentage: int = 100
    default_max_daily_rollover_cap: int | str = 0
    default_protected_savings_buffer: int | str = 0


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
