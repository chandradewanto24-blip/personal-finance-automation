"""Router API untuk Split Bill ala GoPay (OCR Struk per Item, Kalkulasi Porsi, & Buku Utang/Piutang)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from services.budget_service import BudgetControlService
from services.receipt_scanner import (
    ReceiptScannerError,
    calculate_split_bill_shares,
    format_split_bill_share_text,
    scan_split_bill_receipt,
)
from utils.date_utils import get_today_wib
from web.deps import (
    MAX_IMAGE_UPLOAD_BYTES,
    parse_iso_date,
    parse_rupiah_input,
    get_service,
    read_upload_file_limited,
    sanitize_payload,
    serialize_ledger_summary,
    serialize_reimbursement,
    serialize_split_bill,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    SplitBillCalculateRequest,
    SplitBillCreateRequest,
    SplitBillUpdateRequest,
)

router = APIRouter(prefix="/api/split-bills", tags=["split-bills"])


@router.post("/parse-receipt")
async def parse_split_bill_receipt(
    file: UploadFile = File(...),
    reference_date: str | None = Form(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    """Membaca foto struk dengan Gemini Vision API menjadi daftar item terstruktur siap Split Bill."""
    image_bytes = await read_upload_file_limited(
        file,
        max_bytes=MAX_IMAGE_UPLOAD_BYTES,
        label="file gambar struk",
    )
    ref_dt = parse_iso_date(reference_date, fallback=get_today_wib(), field_name="Tanggal acuan")
    categories = service.list_categories(active_only=True)
    accounts = service.list_accounts(active_only=True)
    recent_txs = service.list_recent_transactions(limit=20)
    model_override = service.get_ai_model_override()

    try:
        result = scan_split_bill_receipt(
            image_bytes,
            mime_type=file.content_type or "image/jpeg",
            categories=categories,
            account_names=accounts,
            recent_transactions=recent_txs,
            model_override=model_override,
            reference_date=ref_dt,
        )
    except ReceiptScannerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return sanitize_payload(result)


@router.post("/calculate")
def calculate_split_bill(
    body: SplitBillCalculateRequest,
) -> dict[str, Any]:
    """Menghitung pembagian item + pajak/service/ongkir/diskon per partisipan secara presisi 2 desimal."""
    tax_amt = parse_rupiah_input(body.tax_amount, "Pajak", allow_zero=True)
    service_amt = parse_rupiah_input(body.service_amount, "Biaya layanan", allow_zero=True)
    fee_amt = parse_rupiah_input(body.fee_amount, "Biaya tambahan", allow_zero=True)
    discount_amt = parse_rupiah_input(body.discount_amount, "Diskon", allow_zero=True)

    raw_items = [item.model_dump() for item in body.items]
    computed = calculate_split_bill_shares(
        items=raw_items,
        participants=body.participants,
        tax_amount=tax_amt,
        service_amount=service_amt,
        fee_amount=fee_amt,
        discount_amount=discount_amt,
        distribution_mode=body.distribution_mode,
    )
    share_payload = {
        **computed,
        "merchant": body.merchant,
        "transaction_date": body.transaction_date or get_today_wib().isoformat(),
        "payer_type": body.payer_type,
        "payer_name": body.payer_name,
        "destination_account_info": body.destination_account_info,
        "notes": body.notes,
    }
    computed["share_text"] = format_split_bill_share_text(share_payload)
    return sanitize_payload(computed)


@router.get("/participants")
def list_split_bill_participants(
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    return sanitize_payload(
        {
            "participants": service.list_split_bill_participants(),
            "known_people": [
                {"display_name": p["display_name"], "aliases": p["aliases"]}
                for p in service.list_known_people()
            ],
        }
    )


@router.get("")
def list_split_bills(
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    items = service.list_split_bills()
    participants = service.list_split_bill_participants()
    return sanitize_payload(
        {
            "items": [serialize_split_bill(sb) for sb in items],
            "known_participants": participants,
        }
    )


@router.get("/{split_bill_id}")
def get_split_bill_detail(
    split_bill_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    item = service.get_split_bill(split_bill_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Catatan Split Bill tidak ditemukan.")
    return sanitize_payload({"item": serialize_split_bill(item)})


@router.post("")
def create_split_bill(
    body: SplitBillCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    tax_amt = parse_rupiah_input(body.tax_amount, "Pajak", allow_zero=True)
    service_amt = parse_rupiah_input(body.service_amount, "Biaya layanan", allow_zero=True)
    fee_amt = parse_rupiah_input(body.fee_amount, "Biaya tambahan", allow_zero=True)
    discount_amt = parse_rupiah_input(body.discount_amount, "Diskon", allow_zero=True)

    result = service.create_split_bill(
        transaction_date=body.transaction_date,
        merchant=body.merchant,
        items=[item.model_dump() for item in body.items],
        participants=body.participants,
        category_id=body.category_id,
        payer_type=body.payer_type,
        payer_name=body.payer_name,
        account_id=body.account_id,
        tax_amount=tax_amt,
        service_amount=service_amt,
        fee_amount=fee_amt,
        discount_amount=discount_amt,
        distribution_mode=body.distribution_mode,
        destination_account_info=body.destination_account_info,
        notes=body.notes,
        due_date=body.due_date,
    )
    sb = result["split_bill"]
    trigger_sheets_sync_after_write(service, as_of_date=sb.transaction_date, reason="split_bill")
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Split Bill '{sb.merchant}' berhasil disimpan dan tersinkron ke Buku Utang/Piutang.",
            "item": serialize_split_bill(sb),
            "reimbursements": [serialize_reimbursement(r) for r in result["reimbursements"]],
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )


@router.put("/{split_bill_id}")
def update_split_bill(
    split_bill_id: int,
    body: SplitBillUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    tax_amt = parse_rupiah_input(body.tax_amount, "Pajak", allow_zero=True)
    service_amt = parse_rupiah_input(body.service_amount, "Biaya layanan", allow_zero=True)
    fee_amt = parse_rupiah_input(body.fee_amount, "Biaya tambahan", allow_zero=True)
    discount_amt = parse_rupiah_input(body.discount_amount, "Diskon", allow_zero=True)

    result = service.update_split_bill(
        split_bill_id,
        transaction_date=body.transaction_date,
        merchant=body.merchant,
        items=[item.model_dump() for item in body.items],
        participants=body.participants,
        category_id=body.category_id,
        payer_type=body.payer_type,
        payer_name=body.payer_name,
        account_id=body.account_id,
        tax_amount=tax_amt,
        service_amount=service_amt,
        fee_amount=fee_amt,
        discount_amount=discount_amt,
        distribution_mode=body.distribution_mode,
        destination_account_info=body.destination_account_info,
        notes=body.notes,
        due_date=body.due_date,
    )
    sb = result["split_bill"]
    trigger_sheets_sync_after_write(service, as_of_date=sb.transaction_date, reason="update_split_bill")
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Split Bill '{sb.merchant}' beserta seluruh talangan & saldo dompet berhasil diperbarui.",
            "item": serialize_split_bill(sb),
            "reimbursements": [serialize_reimbursement(r) for r in result["reimbursements"]],
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )


@router.delete("/{split_bill_id}")
def delete_split_bill(
    split_bill_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    existing = service.get_split_bill(split_bill_id)
    deleted = service.delete_split_bill(split_bill_id)
    if deleted:
        trigger_sheets_sync_after_write(
            service,
            as_of_date=existing.transaction_date if existing else get_today_wib(),
            reason="delete_split_bill",
        )
    return sanitize_payload(
        {
            "ok": deleted,
            "message": "Split Bill dan seluruh catatan tertaut berhasil dihapus." if deleted else "Split Bill tidak ditemukan.",
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )
