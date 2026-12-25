"""Router REST API untuk Dompet, Saldo Akun, Pemasukan, Transfer, dan Cocokkan Saldo."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from services.budget_service import BudgetControlService
from utils.date_utils import get_month_date_range
from utils.formatting import format_month_year, format_rupiah, format_signed_rupiah, sum_money
from web.deps import (
    attach_account_cash_breakdown,
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_account,
    serialize_automation_log,
    serialize_income,
    serialize_ledger_summary,
    serialize_locked_pocket,
    serialize_reconciliation,
    serialize_reimbursement,
    serialize_transfer,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    AccountAutomationLogUpdateRequest,
    AccountAutomationRulesRequest,
    AccountAutomationRunRequest,
    AccountCreateRequest,
    AccountUpdateRequest,
    IncomeCreateRequest,
    IncomeUpdateRequest,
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
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    period = service.get_budget_period(y, m)
    period_closed = bool(period is not None and period.period_closed)

    pre_accounts = service.list_accounts(active_only=True)
    if any(a.interest_enabled or a.admin_fee_enabled for a in pre_accounts):
        auto_res = service.run_account_automation(as_of_date=ref_date)
        if auto_res.get("interest_created", 0) > 0 or auto_res.get("admin_fee_created", 0) > 0:
            trigger_sheets_sync_after_write(service, as_of_date=ref_date, reason="account_automation")

    ledger = service.get_ledger_summary()
    cash_layers = service.get_cash_three_layers_summary(y, m, ref_date)
    all_accounts = service.list_accounts(active_only=False)

    mutation_counts = service.get_account_mutation_counts()
    accounts_payload = []
    for acc in all_accounts:
        item = serialize_account(acc)
        ref_count = 0
        if acc.id is not None and service.account_repo is not None:
            refs = service.account_repo.count_references(acc.id)
            ref_count = sum(refs.values())
        item["reference_count"] = int(ref_count)
        item["mutation_count"] = int(mutation_counts.get(acc.id, 0)) if acc.id is not None else 0
        item["can_delete"] = ref_count == 0
        accounts_payload.append(item)
    accounts_payload = attach_account_cash_breakdown(accounts_payload, cash_layers)

    ledger_payload = serialize_ledger_summary(ledger)
    ledger_payload["accounts"] = attach_account_cash_breakdown(ledger_payload["accounts"], cash_layers)

    incomes = service.list_period_incomes(y, m, include_deleted=False)
    incomes.sort(key=lambda i: (i.entry_date, i.id or 0), reverse=True)

    start_d, end_d = service.get_period_date_range(y, m)
    month_transfers = service.list_transfers(start_date=start_d, end_date=end_d)
    all_transfers = service.list_transfers()
    transfers = month_transfers if month_transfers else all_transfers[:20]

    recons = service.list_reconciliations()[:20]
    auto_logs = service.list_account_automation_logs(include_skipped=False)[:30]
    incomes_total = sum_money(i.amount for i in incomes)

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_month_year(y, m),
            "period_closed": period_closed,
            "ledger_summary": ledger_payload,
            "cash_three_layers": cash_layers,
            "accounts": accounts_payload,
            "incomes": [serialize_income(i) for i in incomes],
            "incomes_total": incomes_total,
            "incomes_total_formatted": format_rupiah(incomes_total),
            "transfers": [serialize_transfer(t) for t in transfers],
            "reconciliations": [serialize_reconciliation(r) for r in recons],
            "automation_logs": [serialize_automation_log(l) for l in auto_logs],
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


@router.put("/incomes/{income_id}")
def update_income(
    income_id: int,
    body: IncomeUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    entry_dt = parse_iso_date(body.entry_date, field_name="Tanggal pemasukan")
    amt = parse_rupiah_input(body.amount, "Nominal pemasukan", allow_zero=False)
    updated = service.update_income(
        income_id,
        account_id=body.account_id,
        entry_date=entry_dt,
        amount=amt,
        source=body.source,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="update_income")
    return sanitize_payload(
        {
            "income": serialize_income(updated),
            "message": f"Pemasukan {format_rupiah(updated.amount)} berhasil diperbarui.",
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


@router.put("/transfers/{transfer_id}")
def update_transfer(
    transfer_id: int,
    body: TransferCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tr_dt = parse_iso_date(body.transfer_date, field_name="Tanggal transfer")
    amt = parse_rupiah_input(body.amount, "Nominal transfer", allow_zero=False)
    fee = parse_rupiah_input(body.fee_amount, "Biaya admin", allow_zero=True)
    updated = service.update_transfer(
        transfer_id,
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        transfer_date=tr_dt,
        amount=amt,
        fee_amount=fee,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="update_transfer")
    return sanitize_payload(
        {
            "ok": True,
            "transfer": serialize_transfer(updated),
            "message": "Transfer berhasil diperbarui dan saldo kedua dompet disesuaikan.",
        }
    )


@router.get("/accounts/{account_id}/mutations")
def get_account_mutations(
    account_id: int,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    mutation_type: str = Query(default="all"),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    _, _, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    data = service.get_account_mutations(
        account_id,
        year=year,
        month=month,
        mutation_type=mutation_type,
    )
    cash_layers = service.get_cash_three_layers_summary(ref_date.year, ref_date.month, ref_date)
    acc_ser = attach_account_cash_breakdown([serialize_account(data["account"])], cash_layers)[0]
    return sanitize_payload(
        {
            "account": acc_ser,
            "locked_amount": data["locked_amount"],
            "locked_amount_formatted": data["locked_amount_formatted"],
            "free_amount": data["free_amount"],
            "free_amount_formatted": data["free_amount_formatted"],
            "linked_pockets": [serialize_locked_pocket(p) for p in data["linked_pockets"]],
            "orphan_count": int(data.get("orphan_count", 0)),
            "orphan_total": data.get("orphan_total", 0),
            "orphan_total_formatted": data.get("orphan_total_formatted", "Rp0"),
            "orphans": [serialize_reimbursement(o) for o in data.get("orphans", [])],
            "summary": data["summary"],
            "mutations": data["mutations"],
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


@router.delete("/reconciliations/{reconciliation_id}")
def delete_reconciliation(
    reconciliation_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_reconciliation(reconciliation_id)
    if not deleted:
        raise LookupError("Riwayat Cocokkan Saldo tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_reconciliation")
    return sanitize_payload(
        {
            "deleted": True,
            "message": "Entri Cocokkan Saldo berhasil dihapus dan saldo rekening dihitung ulang.",
        }
    )


@router.delete("/transfers/{transfer_id}")
def delete_transfer(
    transfer_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_transfer(transfer_id)
    if not deleted:
        raise LookupError("Riwayat transfer tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_transfer")
    return sanitize_payload(
        {
            "deleted": True,
            "message": "Riwayat transfer dihapus dan saldo dompet sumber/tujuan dipulihkan.",
        }
    )


@router.put("/accounts/{account_id}/automation")
def update_account_automation_rules(
    account_id: int,
    body: AccountAutomationRulesRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    start_dt = (
        parse_iso_date(body.interest_start_date, field_name="Tanggal mulai bunga")
        if body.interest_start_date and str(body.interest_start_date).strip()
        else None
    )
    admin_fee_val = parse_rupiah_input(
        body.monthly_admin_fee, "Biaya admin bulanan", allow_zero=True
    )
    updated = service.update_account_automation_rules(
        account_id,
        interest_enabled=body.interest_enabled,
        interest_rate_pa=body.interest_rate_pa,
        interest_frequency=body.interest_frequency,
        interest_day=body.interest_day,
        interest_day_count=body.interest_day_count,
        interest_rounding=body.interest_rounding,
        interest_start_date=start_dt,
        interest_tax_mode=body.interest_tax_mode,
        interest_tax_rate=body.interest_tax_rate,
        admin_fee_enabled=body.admin_fee_enabled,
        monthly_admin_fee=admin_fee_val,
        admin_fee_day=body.admin_fee_day,
        admin_fee_affects_budget=body.admin_fee_affects_budget,
    )
    auto_res = None
    if body.run_immediately and (updated.interest_enabled or updated.admin_fee_enabled):
        auto_res = service.run_account_automation(account_id=account_id)
        refreshed = service.get_account(account_id)
        if refreshed is not None:
            updated = refreshed
    trigger_sheets_sync_after_write(service, reason="account_automation")
    return sanitize_payload(
        {
            "account": serialize_account(updated),
            "automation_run": (
                {
                    "interest_created": int(auto_res["interest_created"]),
                    "admin_fee_created": int(auto_res["admin_fee_created"]),
                }
                if auto_res
                else None
            ),
            "message": f"Aturan otomatis untuk '{updated.name}' berhasil disimpan.",
        }
    )


@router.post("/automation/run")
def run_account_automation(
    body: AccountAutomationRunRequest | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    ref_dt = (
        parse_iso_date(body.as_of_date, field_name="Tanggal acuan")
        if body and body.as_of_date
        else None
    )
    res = service.run_account_automation(
        as_of_date=ref_dt,
        account_id=body.account_id if body else None,
    )
    if res.get("interest_created", 0) > 0 or res.get("admin_fee_created", 0) > 0:
        trigger_sheets_sync_after_write(service, as_of_date=ref_dt, reason="account_automation")
    created_cnt = int(res["interest_created"]) + int(res["admin_fee_created"])
    msg = (
        f"Diproses: {res['interest_created']} entri bunga dan {res['admin_fee_created']} biaya admin."
        if created_cnt > 0
        else "Semua aturan bunga & biaya admin hingga hari ini sudah tercatat (tidak ada entri baru)."
    )
    return sanitize_payload(
        {
            "processed_date": res["processed_date"],
            "interest_created": int(res["interest_created"]),
            "admin_fee_created": int(res["admin_fee_created"]),
            "skipped_existing": int(res["skipped_existing"]),
            "created_logs": [serialize_automation_log(l) for l in res["created_logs"]],
            "message": msg,
        }
    )


@router.put("/automation-logs/{log_id}")
def update_account_automation_log(
    log_id: int,
    body: AccountAutomationLogUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amt = parse_rupiah_input(body.amount, "Nominal riwayat otomatis", allow_zero=False)
    tax_amt = parse_rupiah_input(body.tax_amount, "Pajak bunga", allow_zero=True)
    updated = service.update_account_automation_log(
        log_id,
        amount=amt,
        tax_amount=tax_amt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="account_automation")
    return sanitize_payload(
        {
            "log": serialize_automation_log(updated),
            "message": "Riwayat bunga/biaya otomatis diperbarui dan saldo rekening dihitung ulang.",
        }
    )


@router.delete("/automation-logs/{log_id}")
def delete_account_automation_log(
    log_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_account_automation_log(log_id)
    if not deleted:
        raise LookupError("Riwayat bunga/biaya otomatis tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_automation_log")
    return sanitize_payload(
        {
            "deleted": True,
            "message": "Entri dihapus, saldo dikembalikan, dan tanggal ini ditandai dilewati agar tidak digenerate ulang.",
        }
    )

