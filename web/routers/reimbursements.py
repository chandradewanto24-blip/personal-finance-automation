"""Router REST API untuk fitur Talangan, Reimburse & Split Bill (2 Arah + Pelunasan 1 Klik)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.formatting import format_rupiah
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    sanitize_payload,
    serialize_account,
    serialize_ledger_summary,
    serialize_person_ledger_group,
    serialize_person_profile,
    serialize_reimbursement,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    OrphanCleanupRequest,
    PersonMergeRequest,
    PersonProfileSaveRequest,
    PersonSettleRequest,
    ReimbursementCreateRequest,
    ReimbursementPaymentRequest,
    ReimbursementSettleRequest,
    ReimbursementUpdateRequest,
)

router = APIRouter(prefix="/api/reimbursements", tags=["reimbursements"])


def _build_reimbursement_summary(service: BudgetControlService) -> dict:
    """Ringkasan KPI berbasis saldo bersih per orang (auto-netting)."""
    return dict(service.get_person_ledger()["summary"])


def _filter_people(
    people: list[dict],
    *,
    status: str | None,
    direction: str | None,
    search: str | None,
) -> list[dict]:
    needle = (search or "").strip().lower()
    out: list[dict] = []
    for grp in people:
        if status == "settled" and grp["active_item_count"] > 0:
            continue
        if status in ("open", "partial") and grp["active_item_count"] == 0:
            continue
        if direction == "receivable" and grp["net_direction"] != "receivable":
            continue
        if direction == "payable" and grp["net_direction"] != "payable":
            continue
        if needle:
            hay = " ".join([grp["display_name"], *grp.get("aliases", []), *grp.get("raw_variants", [])]).lower()
            if needle not in hay:
                continue
        out.append(grp)
    return out


@router.get("")
def list_reimbursements(
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    search: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    clean_status = status if status in ("open", "partial", "settled") else None
    clean_direction = direction if direction in ("receivable", "payable") else None
    items = service.list_reimbursements(status=clean_status, direction=clean_direction)
    accounts = service.list_accounts(active_only=True)
    profiles = service.list_person_profiles()
    ledger = service.get_person_ledger(profiles=profiles)
    people = _filter_people(
        ledger["people"], status=clean_status, direction=clean_direction, search=search
    )
    return sanitize_payload(
        {
            "items": [serialize_reimbursement(item) for item in items],
            "people": [serialize_person_ledger_group(g) for g in people],
            "profiles": [serialize_person_profile(p) for p in profiles],
            "known_people": [
                {
                    "person_key": p["person_key"],
                    "display_name": p["display_name"],
                    "aliases": p["aliases"],
                }
                for p in service.list_known_people()
            ],
            "summary": ledger["summary"],
            "accounts": [serialize_account(a) for a in accounts],
        }
    )


@router.get("/orphans")
def list_orphan_reimbursements(
    account_id: int | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    detected = service.find_orphan_split_bill_records(account_id=account_id)
    total_amt = detected["total_amount"]
    return sanitize_payload(
        {
            "count": int(detected["count"]),
            "total_amount": total_amt,
            "total_amount_formatted": format_rupiah(total_amt),
            "items": [serialize_reimbursement(item) for item in detected["orphan_reimbursements"]],
        }
    )


@router.post("/cleanup-orphans")
def cleanup_orphan_reimbursements(
    body: OrphanCleanupRequest | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    reimb_ids = body.reimbursement_ids if body is not None else None
    account_id = body.account_id if body is not None else None
    result = service.cleanup_orphan_split_bill_records(
        reimbursement_ids=reimb_ids,
        account_id=account_id,
    )
    if result["cleaned_count"] > 0:
        trigger_sheets_sync_after_write(service, reason="cleanup_orphan_reimbursements")
        msg = (
            f"{result['cleaned_count']} data sisa Talangan/Piutang ({result['cleaned_total_formatted']}) "
            f"berhasil dibersihkan dan saldo dompet telah dipulihkan."
        )
    else:
        msg = "Tidak ada data sisa Talangan/Piutang Split Bill yang perlu dibersihkan."
    return sanitize_payload(
        {
            "cleaned_count": int(result["cleaned_count"]),
            "cleaned_ids": result["cleaned_ids"],
            "deleted_reimbursement_ids": result["deleted_reimbursement_ids"],
            "deleted_split_bill_ids": result["deleted_split_bill_ids"],
            "cleaned_total": result["cleaned_total"],
            "cleaned_total_formatted": result["cleaned_total_formatted"],
            "touched_account_ids": result["touched_account_ids"],
            "updated_accounts": [serialize_account(a) for a in result["updated_accounts"]],
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": msg,
        }
    )


@router.post("/persons/settle")
@router.post("/settle-person")
def settle_person(
    body: PersonSettleRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    pay_dt = (
        parse_iso_date(body.payment_date, field_name="Tanggal pembayaran")
        if body.payment_date and str(body.payment_date).strip()
        else None
    )
    amt = (
        parse_rupiah_input(body.amount, "Nominal cicilan", allow_zero=False)
        if body.amount is not None and str(body.amount).strip() != ""
        else None
    )
    result = service.settle_person(
        person_key=body.person_key,
        mode=body.mode,
        account_id=body.account_id,
        amount=amt,
        direction=body.direction,
        payment_date=pay_dt,
        notes=body.notes,
        target_reimb_id=body.target_reimb_id,
    )
    trigger_sheets_sync_after_write(service, reason="settle_person")
    name = result["display_name"]
    cash = result["cash_amount"]
    offset = result["offset_amount"]
    if result["mode"] == "installment":
        if result["net_direction"] == "receivable":
            msg = f"Cicilan {format_rupiah(cash)} dari {name} dicatat dan dialokasikan ke item terlama."
        else:
            msg = f"Pembayaran cicilan {format_rupiah(cash)} ke {name} dicatat dan dialokasikan ke item terlama."
    elif cash > 0 and offset > 0:
        verb = "diterima dari" if result["net_direction"] == "receivable" else "dibayar ke"
        msg = (
            f"Lunas bersih. {format_rupiah(offset)} saling dikompensasi, "
            f"sisa {format_rupiah(cash)} {verb} {name} lewat dompet pilihan."
        )
    elif cash > 0:
        verb = "diterima dari" if result["net_direction"] == "receivable" else "dibayar ke"
        msg = f"Lunas bersih. {format_rupiah(cash)} {verb} {name} lewat dompet pilihan."
    else:
        msg = f"Impas (Rp0). Seluruh catatan {name} ditandai Lunas tanpa mengubah saldo dompet."
    return sanitize_payload(
        {
            "result": result,
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": msg,
        }
    )


@router.post("/merge-person")
def merge_person(
    body: PersonMergeRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    result = service.merge_persons(
        source_names=list(body.source_names),
        target_name=body.target_name,
        notes=body.notes if body.notes.strip() else None,
    )
    trigger_sheets_sync_after_write(service, reason="merge_person")
    profile = result.get("profile")
    return sanitize_payload(
        {
            "target_name": result["target_name"],
            "person_key": result["person_key"],
            "aliases": result["aliases"],
            "profile": serialize_person_profile(profile) if profile is not None else None,
            "updated_reimbursements": result["updated_reimbursements"],
            "updated_split_bills": result["updated_split_bills"],
            "summary": _build_reimbursement_summary(service),
            "message": (
                f"Nama digabungkan ke {result['target_name']}. "
                f"{result['updated_reimbursements']} catatan dipindahkan dan alias tersimpan permanen."
            ),
        }
    )


@router.get("/profiles")
def list_profiles(service: BudgetControlService = Depends(get_service)) -> dict:
    return sanitize_payload(
        {"profiles": [serialize_person_profile(p) for p in service.list_person_profiles()]}
    )


@router.post("/profiles")
def create_profile(
    body: PersonProfileSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    created = service.create_person_profile(
        canonical_name=body.canonical_name, aliases=body.aliases or [], notes=body.notes
    )
    trigger_sheets_sync_after_write(service, reason="person_profile")
    return sanitize_payload(
        {
            "profile": serialize_person_profile(created),
            "message": f"Profil {created.canonical_name} tersimpan.",
        }
    )


@router.put("/profiles/{profile_id}")
def update_profile(
    profile_id: int,
    body: PersonProfileSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    updated = service.update_person_profile(
        profile_id, canonical_name=body.canonical_name, aliases=body.aliases or [], notes=body.notes
    )
    trigger_sheets_sync_after_write(service, reason="person_profile")
    return sanitize_payload(
        {
            "profile": serialize_person_profile(updated),
            "summary": _build_reimbursement_summary(service),
            "message": f"Profil {updated.canonical_name} diperbarui.",
        }
    )


@router.delete("/profiles/{profile_id}")
def delete_profile(
    profile_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    if not service.delete_person_profile(profile_id):
        raise LookupError("Profil orang tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="person_profile")
    return sanitize_payload(
        {
            "deleted": True,
            "summary": _build_reimbursement_summary(service),
            "message": "Profil dihapus. Catatan utang/piutang tetap tersimpan.",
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
    elif created.account_id is not None:
        msg = (
            f"Pinjaman dari {created.counterparty} ({format_rupiah(created.reimbursable_amount)}) "
            f"masuk ke {created.account_name or 'dompet'} dan tercatat sebagai utang aktif (budget harian aman Rp0)."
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


@router.delete("/{reimb_id}/payments/{payment_id}")
def delete_reimbursement_payment(
    reimb_id: int,
    payment_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    updated = service.delete_reimbursement_payment(reimb_id, payment_id)
    trigger_sheets_sync_after_write(service, reason="delete_reimbursement_payment")
    return sanitize_payload(
        {
            "item": serialize_reimbursement(updated),
            "summary": _build_reimbursement_summary(service),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "message": "Riwayat cicilan/pelunasan dihapus dan saldo dompet dikembalikan.",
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
