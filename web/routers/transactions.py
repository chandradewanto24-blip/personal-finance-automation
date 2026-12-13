"""Router REST API untuk Catat Cepat, Transaksi Manual, CRUD Riwayat, dan Impor CSV."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile

from models.validators import ValidationError
from services.budget_service import BudgetControlService
from services.receipt_scanner import (
    ReceiptScannerError,
    ReceiptScannerNotConfiguredError,
    scan_receipt_image,
)
from services.smart_parser import parse_quick_input
from services.statement_importer import (
    CsvColumnMapping,
    commit_csv_import,
    generate_sample_statement_csv,
    preview_csv_import,
)
from utils.formatting import format_indonesian_date, format_rupiah, sum_money, to_money_number
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_income,
    serialize_transaction,
    serialize_transfer,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    CsvCommitRequest,
    QuickInputCommitRequest,
    QuickInputParseRequest,
    TransactionCreateRequest,
    TransactionUpdateRequest,
)

router = APIRouter(prefix="/api", tags=["transactions"])


@router.post("/transactions/parse-screenshot")
async def parse_receipt_screenshot(
    file: UploadFile = File(...),
    reference_date: str | None = Form(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    """Membaca struk belanja / QRIS / screenshot m-Banking via Gemini Vision dan memetakan ke akun & kategori aktif."""
    ref_dt = (
        parse_iso_date(reference_date, fallback=None, field_name="Tanggal acuan")
        if reference_date
        else None
    )
    image_bytes = await file.read()
    mime_type = (file.content_type or "").strip().lower()
    if not mime_type and file.filename:
        lower_name = file.filename.lower()
        if lower_name.endswith(".png"):
            mime_type = "image/png"
        elif lower_name.endswith(".webp"):
            mime_type = "image/webp"
        elif lower_name.endswith(".heic"):
            mime_type = "image/heic"
        elif lower_name.endswith(".heif"):
            mime_type = "image/heif"
        elif lower_name.endswith(".gif"):
            mime_type = "image/gif"
        else:
            mime_type = "image/jpeg"

    accounts = service.list_accounts(active_only=True)
    categories = service.list_categories(active_only=True)
    recent_txs = service.list_recent_transactions(limit=20)
    model_override = service.get_ai_model_override()
    try:
        result = scan_receipt_image(
            image_bytes,
            mime_type,
            accounts=accounts,
            categories=categories,
            recent_transactions=recent_txs,
            model_override=model_override,
            reference_date=ref_dt,
        )
    except ReceiptScannerNotConfiguredError as exc:
        return sanitize_payload(
            {
                "ok": False,
                "configured": False,
                "message": str(exc),
            }
        )
    except ReceiptScannerError as exc:
        raise ValidationError(str(exc)) from exc

    return sanitize_payload(result)


@router.post("/quick-input/parse")
def quick_input_parse(
    body: QuickInputParseRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    ref_date = (
        parse_iso_date(body.reference_date, fallback=None, field_name="Tanggal acuan")
        if body.reference_date
        else None
    )
    categories = service.list_categories(active_only=True)
    accounts = service.list_accounts(active_only=True)
    parsed = parse_quick_input(
        body.text,
        categories=categories,
        accounts=accounts,
        reference_date=ref_date,
    )
    parsed_amt = to_money_number(parsed.amount) if parsed.amount is not None else None
    parsed_fee = to_money_number(parsed.fee_amount)
    return sanitize_payload(
        {
            "raw_text": parsed.raw_text,
            "kind": parsed.kind,
            "entry_date": parsed.entry_date.isoformat(),
            "amount": parsed_amt,
            "amount_formatted": format_rupiah(parsed_amt) if parsed_amt is not None else "Rp0",
            "fee_amount": parsed_fee,
            "description": parsed.description,
            "category_id": parsed.category_id,
            "category_name": parsed.category_name,
            "income_source": parsed.income_source,
            "account_id": parsed.account_id,
            "account_name": parsed.account_name,
            "from_account_id": parsed.from_account_id,
            "from_account_name": parsed.from_account_name,
            "to_account_id": parsed.to_account_id,
            "to_account_name": parsed.to_account_name,
            "is_reward": bool(parsed.is_reward),
            "confidence": parsed.confidence,
            "is_ready": bool(parsed.is_ready),
            "warnings": [sanitize_copy(w) for w in parsed.warnings],
        }
    )


@router.post("/quick-input/commit")
def quick_input_commit(
    body: QuickInputCommitRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    entry_dt = parse_iso_date(body.entry_date, field_name="Tanggal")
    amount_val = parse_rupiah_input(body.amount, "Nominal", allow_zero=False)

    if body.kind == "expense":
        saved = service.record_expense(
            transaction_date=entry_dt,
            amount=amount_val,
            category_id=body.category_id,
            description=body.description,
            is_reward=bool(body.is_reward),
            is_complete=True,
            account_id=body.account_id,
            locked_pocket_id=body.locked_pocket_id,
        )
        trigger_sheets_sync_after_write(service, reason="quick_expense")
        return sanitize_payload(
            {
                "kind": "expense",
                "record": serialize_transaction(saved),
                "message": (
                    f"Pengeluaran {format_rupiah(saved.amount)} untuk "
                    f"{format_indonesian_date(saved.transaction_date)} berhasil disimpan."
                ),
            }
        )

    if body.kind == "income":
        if body.account_id is None:
            raise ValidationError("Pilih akun tujuan pemasukan dulu.")
        saved_inc = service.record_income(
            account_id=body.account_id,
            entry_date=entry_dt,
            amount=amount_val,
            source=body.income_source or "Lainnya",
            notes=body.description,
        )
        trigger_sheets_sync_after_write(service, reason="quick_income")
        return sanitize_payload(
            {
                "kind": "income",
                "record": serialize_income(saved_inc),
                "message": f"Pemasukan {format_rupiah(saved_inc.amount)} berhasil dicatat.",
            }
        )

    if body.kind == "transfer":
        if body.from_account_id is None or body.to_account_id is None:
            raise ValidationError("Pilih akun asal dan akun tujuan transfer dulu.")
        fee_val = parse_rupiah_input(body.fee_amount, "Biaya admin", allow_zero=True)
        saved_tr = service.record_transfer(
            from_account_id=body.from_account_id,
            to_account_id=body.to_account_id,
            transfer_date=entry_dt,
            amount=amount_val,
            fee_amount=fee_val,
            notes=body.description,
        )
        trigger_sheets_sync_after_write(service, reason="quick_transfer")
        return sanitize_payload(
            {
                "kind": "transfer",
                "record": serialize_transfer(saved_tr),
                "message": f"Transfer {format_rupiah(saved_tr.amount)} berhasil dicatat.",
            }
        )

    raise ValidationError("Jenis catatan cepat harus pengeluaran, pemasukan, atau transfer.")


@router.get("/transactions")
def list_transactions(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    kind: str = Query(default="all"),
    search: str = Query(default=""),
    include_deleted: bool = Query(default=False),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, _ = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    period = service.get_budget_period(y, m)
    period_closed = bool(period is not None and period.period_closed)

    txs = service.list_month_transactions(y, m, include_deleted=include_deleted)
    q = search.strip().lower()

    filtered = []
    for tx in txs:
        if category_id is not None and tx.category_id != category_id:
            continue
        is_locked = getattr(tx, "locked_pocket_id", None) is not None
        if kind == "budget" and (tx.is_reward or is_locked):
            continue
        if kind == "reward" and not tx.is_reward:
            continue
        if kind == "locked" and not is_locked:
            continue
        if q:
            haystack = " ".join(
                [
                    tx.description or "",
                    tx.category_name or "",
                    tx.account_name or "",
                    getattr(tx, "locked_pocket_name", None) or "",
                    tx.transaction_date.isoformat(),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(tx)

    # Urutkan terbaru di atas
    filtered.sort(key=lambda t: (t.transaction_date, t.id or 0), reverse=True)

    active_filtered = [t for t in filtered if t.deleted_at is None]
    core_sum = sum_money(
        t.amount for t in active_filtered if not t.is_reward and getattr(t, "locked_pocket_id", None) is None
    )
    reward_sum = sum_money(t.amount for t in active_filtered if t.is_reward)
    locked_sum = sum_money(
        t.amount for t in active_filtered if getattr(t, "locked_pocket_id", None) is not None
    )
    total_sum = sum_money((core_sum, reward_sum, locked_sum))

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "period_closed": period_closed,
            "totals": {
                "count": len(active_filtered),
                "core_budget_expense": core_sum,
                "core_budget_expense_formatted": format_rupiah(core_sum),
                "reward_expense": reward_sum,
                "reward_expense_formatted": format_rupiah(reward_sum),
                "locked_pocket_expense": locked_sum,
                "locked_pocket_expense_formatted": format_rupiah(locked_sum),
                "total_cash_outflow": total_sum,
                "total_cash_outflow_formatted": format_rupiah(total_sum),
            },
            "items": [serialize_transaction(t) for t in filtered],
        }
    )


@router.post("/transactions")
def create_transaction(
    body: TransactionCreateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tx_date = parse_iso_date(body.transaction_date, field_name="Tanggal transaksi")
    amount_val = parse_rupiah_input(body.amount, "Nominal", allow_zero=False)
    created = service.record_expense(
        transaction_date=tx_date,
        amount=amount_val,
        category_id=body.category_id,
        description=body.description,
        is_reward=bool(body.is_reward),
        is_complete=bool(body.is_complete),
        account_id=body.account_id,
        locked_pocket_id=body.locked_pocket_id,
    )
    trigger_sheets_sync_after_write(service, reason="create_transaction")
    return sanitize_payload(
        {
            "transaction": serialize_transaction(created),
            "message": f"Pengeluaran {format_rupiah(created.amount)} berhasil disimpan.",
        }
    )


@router.put("/transactions/{tx_id}")
def update_transaction(
    tx_id: int,
    body: TransactionUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tx_date = parse_iso_date(body.transaction_date, field_name="Tanggal transaksi")
    amount_val = parse_rupiah_input(body.amount, "Nominal", allow_zero=False)
    updated = service.update_expense(
        tx_id,
        transaction_date=tx_date,
        amount=amount_val,
        category_id=body.category_id,
        description=body.description,
        is_reward=bool(body.is_reward),
        is_complete=bool(body.is_complete),
        account_id=body.account_id,
        locked_pocket_id=body.locked_pocket_id,
    )
    trigger_sheets_sync_after_write(service, reason="update_transaction")
    return sanitize_payload(
        {
            "transaction": serialize_transaction(updated),
            "message": f"Perubahan transaksi ({format_rupiah(updated.amount)}) berhasil disimpan.",
        }
    )


@router.delete("/transactions/{tx_id}")
def delete_transaction(
    tx_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.soft_delete_transaction(tx_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan atau sudah dihapus.")
    trigger_sheets_sync_after_write(service, reason="delete_transaction")
    return sanitize_payload(
        {
            "deleted": True,
            "id": tx_id,
            "message": "Transaksi berhasil dihapus. Kamu bisa pulihkan kapan saja.",
        }
    )


@router.post("/transactions/{tx_id}/restore")
def restore_transaction(
    tx_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    restored = service.restore_transaction(tx_id)
    if not restored:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan atau sudah aktif.")
    trigger_sheets_sync_after_write(service, reason="restore_transaction")
    return sanitize_payload(
        {
            "restored": True,
            "id": tx_id,
            "message": "Transaksi berhasil dipulihkan kembali.",
        }
    )


@router.get("/transactions/csv/sample")
def download_csv_sample(as_of_date: str | None = Query(default=None)) -> Response:
    ref_date = parse_iso_date(as_of_date, fallback=None, field_name="Tanggal acuan") if as_of_date else None
    csv_text = generate_sample_statement_csv(reference_date=ref_date)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="contoh_mutasi.csv"'},
    )


@router.post("/transactions/csv/preview")
async def preview_csv(
    file: UploadFile | None = File(default=None),
    csv_content: str | None = Form(default=None),
    use_sample: bool = Form(default=False),
    account_id: int | None = Form(default=None),
    date_col: str | None = Form(default=None),
    description_col: str | None = Form(default=None),
    amount_col: str | None = Form(default=None),
    debit_col: str | None = Form(default=None),
    credit_col: str | None = Form(default=None),
    type_col: str | None = Form(default=None),
    category_col: str | None = Form(default=None),
    reward_col: str | None = Form(default=None),
    reference_date: str | None = Form(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    raw_text = ""
    if use_sample:
        ref_dt = parse_iso_date(reference_date, fallback=None, field_name="Tanggal acuan") if reference_date else None
        raw_text = generate_sample_statement_csv(reference_date=ref_dt)
    elif file is not None:
        content_bytes = await file.read()
        raw_text = content_bytes.decode("utf-8-sig", errors="replace")
    elif csv_content is not None:
        raw_text = csv_content
    else:
        raise ValidationError("Unggah file CSV mutasi atau gunakan contoh CSV bawaan terlebih dahulu.")

    custom_mapping = None
    if any([date_col, description_col, amount_col, debit_col, credit_col, type_col, category_col, reward_col]):
        custom_mapping = CsvColumnMapping(
            date_col=date_col or None,
            description_col=description_col or None,
            amount_col=amount_col or None,
            debit_col=debit_col or None,
            credit_col=credit_col or None,
            type_col=type_col or None,
            category_col=category_col or None,
            reward_col=reward_col or None,
        )

    preview = preview_csv_import(
        raw_text,
        service=service,
        account_id=account_id,
        mapping=custom_mapping,
    )

    return sanitize_payload(
        {
            "csv_content": raw_text,
            "headers": preview.headers,
            "delimiter": preview.delimiter,
            "account_id": preview.account_id,
            "mapping": {
                "date_col": preview.mapping.date_col,
                "description_col": preview.mapping.description_col,
                "amount_col": preview.mapping.amount_col,
                "debit_col": preview.mapping.debit_col,
                "credit_col": preview.mapping.credit_col,
                "type_col": preview.mapping.type_col,
                "category_col": preview.mapping.category_col,
                "reward_col": preview.mapping.reward_col,
            },
            "summary": {
                "total_rows": len(preview.rows),
                "ready_count": preview.ready_count,
                "duplicate_count": preview.duplicate_count,
                "closed_period_count": preview.closed_period_count,
                "error_count": preview.error_count,
                "total_ready_expense": to_money_number(preview.total_ready_expense),
                "total_ready_expense_formatted": format_rupiah(preview.total_ready_expense),
                "total_ready_income": to_money_number(preview.total_ready_income),
                "total_ready_income_formatted": format_rupiah(preview.total_ready_income),
            },
            "rows": [
                {
                    "row_number": r.row_number,
                    "status": r.status,
                    "kind": r.kind,
                    "entry_date": r.entry_date.isoformat() if r.entry_date else None,
                    "amount": to_money_number(r.amount) if r.amount is not None else None,
                    "amount_formatted": format_rupiah(r.amount) if r.amount is not None else "-",
                    "description": r.description,
                    "category_id": r.category_id,
                    "category_name": r.category_name,
                    "income_source": r.income_source,
                    "is_reward": bool(r.is_reward),
                    "message": sanitize_copy(r.message),
                }
                for r in preview.rows
            ],
        }
    )


@router.post("/transactions/csv/commit")
def commit_csv(
    body: CsvCommitRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    if body.use_sample:
        ref_dt = (
            parse_iso_date(body.reference_date, fallback=None, field_name="Tanggal acuan")
            if body.reference_date
            else None
        )
        raw_text = generate_sample_statement_csv(reference_date=ref_dt)
    elif body.csv_content:
        raw_text = body.csv_content
    else:
        raise ValidationError("Data CSV tidak ditemukan. Lakukan pratinjau dulu sebelum menyimpan.")

    custom_mapping = None
    if any(
        [
            body.date_col,
            body.description_col,
            body.amount_col,
            body.debit_col,
            body.credit_col,
            body.type_col,
            body.category_col,
            body.reward_col,
        ]
    ):
        custom_mapping = CsvColumnMapping(
            date_col=body.date_col or None,
            description_col=body.description_col or None,
            amount_col=body.amount_col or None,
            debit_col=body.debit_col or None,
            credit_col=body.credit_col or None,
            type_col=body.type_col or None,
            category_col=body.category_col or None,
            reward_col=body.reward_col or None,
        )

    preview = preview_csv_import(
        raw_text,
        service=service,
        account_id=body.account_id,
        mapping=custom_mapping,
    )
    selected = set(body.selected_row_numbers) if body.selected_row_numbers is not None else None
    result = commit_csv_import(preview, service=service, selected_row_numbers=selected)
    if result.imported_expenses > 0 or result.imported_incomes > 0:
        trigger_sheets_sync_after_write(service, reason="csv_import")

    return sanitize_payload(
        {
            "imported_expenses": int(result.imported_expenses),
            "imported_incomes": int(result.imported_incomes),
            "skipped_duplicates": int(result.skipped_duplicates),
            "skipped_closed_period": int(result.skipped_closed_period),
            "skipped_errors": int(result.skipped_errors),
            "errors": [sanitize_copy(e) for e in result.errors],
            "message": (
                f"Impor selesai: {result.imported_expenses} pengeluaran dan "
                f"{result.imported_incomes} pemasukan tersimpan "
                f"({result.skipped_duplicates} ganda dilewati)."
            ),
        }
    )
