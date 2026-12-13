"""Router REST API untuk fitur Talangan, Reimburse & Split Bill (2 Arah + Pelunasan 1 Klik)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.formatting import format_rupiah, format_signed_rupiah, sum_money, to_money_decimal, to_money_number
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    sanitize_payload,
    serialize_account,
    serialize_ledger_summary,
    serialize_reimbursement,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    ReimbursementCreateRequest,
    ReimbursementPaymentRequest,
    ReimbursementSettleRequest,
    ReimbursementUpdateRequest,
)

router = APIRouter(prefix="/api/reimbursements", tags=["reimbursements"])


def _build_reimbursement_summary(service: BudgetControlService) -> dict:
    all_items = service.list_reimbursements()
    open_items = [r for r in all_items if r.status in ("open", "partial")]
    settled_items = [r for r in all_items if r.status == "settled"]

    def _rem(entry) -> float | int:
        rem_d = max(
            to_money_decimal(0),
            to_money_decimal(entry.reimbursable_amount) - to_money_decimal(getattr(entry, "paid_amount", 0)),
        )
        return to_money_number(rem_d)

    rec_open = sum_money(_rem(r) for r in open_items if r.direction == "receivable")
    pay_open = sum_money(_rem(r) for r in open_items if r.direction == "payable")
    net_open = to_money_number(to_money_decimal(rec_open) - to_money_decimal(pay_open))
    return {
        "total_count": len(all_items),
        "open_count": len(open_items),
        "partial_count": sum(1 for r in all_items if r.status == "partial"),
        "settled_count": len(settled_items),
        "receivable_open_count": sum(1 for r in open_items if r.direction == "receivable"),
        "payable_open_count": sum(1 for r in open_items if r.direction == "payable"),
        "receivable_open_total": rec_open,
        "receivable_open_formatted": format_rupiah(rec_open),
        "payable_open_total": pay_open,
        "payable_open_formatted": format_rupiah(pay_open),
        "net_open_total": net_open,
        "net_open_formatted": format_signed_rupiah(net_open),
    }


@router.get("")
def list_reimbursements(
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    clean_status = status if status in ("open", "partial", "settled") else None
    clean_direction = direction if direction in ("receivable", "payable") else None
    items = service.list_reimbursements(status=clean_status, direction=clean_direction)
    accounts = service.list_accounts(active_only=True)
    return sanitize_payload(
        {
            "items": [serialize_reimbursement(item) for item in items],
            "summary": _build_reimbursement_summary(service),
            "accounts": [serialize_account(a) for a in accounts],
        }
    )


@router.post("")
def create_reimbursement(
    body: ReimbursementCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tx_date = parse_iso_date(body.transaction_date, field_name="Tanggal transaksi")
    total_amt = parse_rupiah_input(body.total_amount, "Total tagihan", allow_zero=False)
    personal_amt = parse_rupiah_input(body.personal_share, "Porsi pribadi", allow_zero=True)
    reimb_amt = (
        parse_rupiah_input(body.reimbursable_amount, "Nominal talangan", allow_zero=False)
        if body.reimbursable_amount is not None and str(body.reimbursable_amount).strip() != ""
        else None
    )
    due_dt = (
        parse_iso_date(body.due_date, field_name="Tanggal jatuh tempo")
        if body.due_date and str(body.due_date).strip()
        else None
    )
    created = service.create_reimbursement(
        direction=body.direction,
        transaction_date=tx_date,
        counterparty=body.counterparty,
        description=body.description,
        category_id=body.category_id,
        total_amount=total_amt,
        personal_share=personal_amt,
        reimbursable_amount=reimb_amt,
        split_count=body.split_count,
        account_id=body.account_id,
        due_date=due_dt,
        debt_category=body.debt_category,
        split_bill_id=body.split_bill_id,
    )
    trigger_sheets_sync_after_write(service, reason="create_reimbursement")
    if created.direction == "receivable":
        msg = (
            f"Piutang ke {created.counterparty} ({format_rupiah(created.reimbursable_amount)}) tersimpan. "
            + (
                f"Porsi pribadi {format_rupiah(created.personal_share)} masuk budget harian."
                if created.personal_share > 0
                else "Budget harian aman (Rp0)."
            )
        )
    else:
        msg = (
            f"Catatan utang ke {created.counterparty} ({format_rupiah(created.reimbursable_amount)}) tersimpan."
        )
    return sanitize_payload(
        {
            "item": serialize_reimbursement(created),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": msg,
        }
    )


@router.put("/{reimb_id}")
def update_reimbursement(
    reimb_id: int,
    body: ReimbursementUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tx_date = parse_iso_date(body.transaction_date, field_name="Tanggal transaksi")
    total_amt = parse_rupiah_input(body.total_amount, "Total tagihan", allow_zero=False)
    personal_amt = parse_rupiah_input(body.personal_share, "Porsi pribadi", allow_zero=True)
    reimb_amt = (
        parse_rupiah_input(body.reimbursable_amount, "Nominal talangan", allow_zero=False)
        if body.reimbursable_amount is not None and str(body.reimbursable_amount).strip() != ""
        else None
    )
    due_dt = (
        parse_iso_date(body.due_date, field_name="Tanggal jatuh tempo")
        if body.due_date and str(body.due_date).strip()
        else None
    )
    updated = service.update_reimbursement(
        reimb_id,
        direction=body.direction,
        transaction_date=tx_date,
        counterparty=body.counterparty,
        description=body.description,
        category_id=body.category_id,
        total_amount=total_amt,
        personal_share=personal_amt,
        reimbursable_amount=reimb_amt,
        split_count=body.split_count,
        account_id=body.account_id,
        due_date=due_dt,
        debt_category=body.debt_category,
        split_bill_id=body.split_bill_id,
    )
    trigger_sheets_sync_after_write(service, reason="update_reimbursement")
    return sanitize_payload(
        {
            "item": serialize_reimbursement(updated),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": "Catatan utang/piutang berhasil diperbarui.",
        }
    )


@router.post("/{reimb_id}/payments")
def add_reimbursement_payment(
    reimb_id: int,
    body: ReimbursementPaymentRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    pay_amt = parse_rupiah_input(body.amount, "Nominal pembayaran", allow_zero=False)
    pay_dt = (
        parse_iso_date(body.payment_date, field_name="Tanggal pembayaran")
        if body.payment_date and str(body.payment_date).strip()
        else None
    )
    updated = service.add_reimbursement_payment(
        reimb_id,
        account_id=body.account_id,
        amount=pay_amt,
        payment_date=pay_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="reimbursement_payment")
    is_done = updated.status == "settled"
    if updated.direction == "receivable":
        msg = (
            f"Pelunasan {format_rupiah(pay_amt)} dari {updated.counterparty} dicatat ke dompet tujuan tanpa merusak gaji/budget."
            if is_done
            else f"Cicilan {format_rupiah(pay_amt)} dari {updated.counterparty} dicatat. Sisa belum dibayar diperbarui."
        )
    else:
        msg = (
            f"Pembayaran utang {format_rupiah(pay_amt)} ke {updated.counterparty} berhasil dicatat dan saldo dompet diperbarui."
        )
    return sanitize_payload(
        {
            "item": serialize_reimbursement(updated),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": msg,
        }
    )


@router.post("/{reimb_id}/settle")
def settle_reimbursement(
    reimb_id: int,
    body: ReimbursementSettleRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    settle_dt = (
        parse_iso_date(body.settlement_date, field_name="Tanggal pelunasan")
        if body.settlement_date
        else None
    )
    settled = service.settle_reimbursement(
        reimb_id,
        settlement_account_id=body.settlement_account_id,
        settlement_date=settle_dt,
    )
    trigger_sheets_sync_after_write(service, reason="settle_reimbursement")
    if settled.direction == "receivable":
        msg = (
            f"Lunas! Sisa piutang dari {settled.counterparty} "
            f"langsung masuk ke {settled.settlement_account_name or 'akun pilihan'} tanpa dihitung sebagai gaji."
        )
    else:
        msg = (
            f"Lunas! Pembayaran sisa utang ke {settled.counterparty} "
            f"dipotong dari {settled.settlement_account_name or 'akun pilihan'}."
        )
    return sanitize_payload(
        {
            "item": serialize_reimbursement(settled),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": msg,
        }
    )


@router.post("/{reimb_id}/unsettle")
def unsettle_reimbursement(
    reimb_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    reopened = service.unsettle_reimbursement(reimb_id)
    trigger_sheets_sync_after_write(service, reason="unsettle_reimbursement")
    return sanitize_payload(
        {
            "item": serialize_reimbursement(reopened),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": "Status utang/piutang dikembalikan ke Belum Lunas dan saldo akun disesuaikan.",
        }
    )


@router.delete("/{reimb_id}")
def delete_reimbursement(
    reimb_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_reimbursement(reimb_id)
    if not deleted:
        raise LookupError("Catatan talangan tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_reimbursement")
    return sanitize_payload(
        {
            "deleted": True,
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": "Catatan utang/piutang berhasil dihapus dan saldo akun dipulihkan.",
        }
    )
