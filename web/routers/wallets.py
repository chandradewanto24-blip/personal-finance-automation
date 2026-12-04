"""Router REST API untuk Dompet, Saldo Akun, Pemasukan, Transfer, dan Cocokkan Saldo."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from services.budget_service import BudgetControlService
from utils.date_utils import get_month_date_range
from utils.formatting import format_month_year, format_rupiah, format_signed_rupiah, sum_money
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_account,
    serialize_income,
    serialize_ledger_summary,
    serialize_reconciliation,
    serialize_transfer,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    AccountCreateRequest,
    AccountUpdateRequest,
    IncomeCreateRequest,
    ReconciliationCreateRequest,
    TransferCreateRequest,
)

router = APIRouter(prefix="/api/wallets", tags=["wallets"])


@router.get("")
def get_wallets(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, _ = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    period = service.get_budget_period(y, m)
    period_closed = bool(period is not None and period.period_closed)

    ledger = service.get_ledger_summary()
    all_accounts = service.list_accounts(active_only=False)

    accounts_payload = []
    for acc in all_accounts:
        item = serialize_account(acc)
        ref_count = 0
        if acc.id is not None and service.account_repo is not None:
            refs = service.account_repo.count_references(acc.id)
            ref_count = sum(refs.values())
        item["reference_count"] = int(ref_count)
        item["can_delete"] = ref_count == 0
        accounts_payload.append(item)

    incomes = service.list_month_incomes(y, m, include_deleted=False)
    incomes.sort(key=lambda i: (i.entry_date, i.id or 0), reverse=True)

    start_d, end_d = get_month_date_range(y, m)
    month_transfers = service.list_transfers(start_date=start_d, end_date=end_d)
    all_transfers = service.list_transfers()
    transfers = month_transfers if month_transfers else all_transfers[:20]

    recons = service.list_reconciliations()[:20]
    incomes_total = sum_money(i.amount for i in incomes)

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_month_year(y, m),
            "period_closed": period_closed,
            "ledger_summary": serialize_ledger_summary(ledger),
            "accounts": accounts_payload,
            "incomes": [serialize_income(i) for i in incomes],
            "incomes_total": incomes_total,
            "incomes_total_formatted": format_rupiah(incomes_total),
            "transfers": [serialize_transfer(t) for t in transfers],
            "reconciliations": [serialize_reconciliation(r) for r in recons],
        }
    )


@router.post("/accounts")
def create_account(
    body: AccountCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    init_bal = parse_rupiah_input(body.initial_balance, "Saldo awal", allow_zero=True)
    created = service.create_account(
        name=body.name,
        account_type=body.account_type,
        initial_balance=init_bal,
    )
    trigger_sheets_sync_after_write(service, reason="create_account")
    return sanitize_payload(
        {
            "account": serialize_account(created),
            "message": f"Akun '{created.name}' dengan saldo {format_rupiah(created.current_balance)} berhasil ditambahkan.",
        }
    )


@router.put("/accounts/{account_id}")
def update_account(
    account_id: int,
    body: AccountUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    init_bal = parse_rupiah_input(body.initial_balance, "Saldo awal", allow_zero=True)
    updated = service.update_account(
        account_id,
        name=body.name,
        account_type=body.account_type,
        initial_balance=init_bal,
        is_active=bool(body.is_active),
    )
    trigger_sheets_sync_after_write(service, reason="update_account")
    return sanitize_payload(
        {
            "account": serialize_account(updated),
            "message": f"Perubahan akun '{updated.name}' berhasil disimpan.",
        }
    )


@router.delete("/accounts/{account_id}")
def delete_account(
    account_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_account(account_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Akun tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_account")
    return sanitize_payload(
        {
            "deleted": True,
            "id": account_id,
            "message": "Akun berhasil dihapus permanen.",
        }
    )


@router.post("/incomes")
def create_income(
    body: IncomeCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    entry_dt = parse_iso_date(body.entry_date, field_name="Tanggal pemasukan")
    amt = parse_rupiah_input(body.amount, "Nominal pemasukan", allow_zero=False)
    created = service.record_income(
        account_id=body.account_id,
        entry_date=entry_dt,
        amount=amt,
        source=body.source,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="create_income")
    return sanitize_payload(
        {
            "income": serialize_income(created),
            "message": f"Pemasukan {format_rupiah(created.amount)} berhasil dicatat.",
        }
    )


@router.delete("/incomes/{income_id}")
def delete_income(
    income_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.soft_delete_income(income_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Catatan pemasukan tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_income")
    return sanitize_payload(
        {
            "deleted": True,
            "id": income_id,
            "message": "Catatan pemasukan berhasil dihapus dan saldo akun diperbarui.",
        }
    )


@router.post("/incomes/{income_id}/restore")
def restore_income(
    income_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    restored = service.restore_income(income_id)
    if not restored:
        raise HTTPException(status_code=404, detail="Catatan pemasukan tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="restore_income")
    return sanitize_payload(
        {
            "restored": True,
            "id": income_id,
            "message": "Catatan pemasukan berhasil dipulihkan.",
        }
    )


@router.post("/transfers")
def create_transfer(
    body: TransferCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tr_dt = parse_iso_date(body.transfer_date, field_name="Tanggal transfer")
    amt = parse_rupiah_input(body.amount, "Nominal transfer", allow_zero=False)
    fee = parse_rupiah_input(body.fee_amount, "Biaya admin", allow_zero=True)
    created = service.record_transfer(
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        transfer_date=tr_dt,
        amount=amt,
        fee_amount=fee,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="create_transfer")
    return sanitize_payload(
        {
            "transfer": serialize_transfer(created),
            "message": (
                f"Transfer {format_rupiah(created.amount)} berhasil dicatat"
                + (f" (biaya admin {format_rupiah(created.fee_amount)})." if created.fee_amount > 0 else ".")
            ),
        }
    )


@router.post("/reconciliations")
def create_reconciliation(
    body: ReconciliationCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    rec_dt = (
        parse_iso_date(body.reconciliation_date, field_name="Tanggal pencocokan")
        if body.reconciliation_date
        else None
    )
    actual_bal = parse_rupiah_input(
        body.actual_balance, "Saldo asli", allow_zero=True, allow_negative=True
    )
    created = service.reconcile_account_balance(
        account_id=body.account_id,
        actual_balance=actual_bal,
        reconciliation_date=rec_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="create_reconciliation")
    return sanitize_payload(
        {
            "reconciliation": serialize_reconciliation(created),
            "message": (
                f"Saldo dicocokkan ke {format_rupiah(created.actual_balance)} "
                f"(selisih {format_signed_rupiah(created.discrepancy_amount)})."
            ),
        }
    )
