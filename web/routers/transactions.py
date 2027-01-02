"""Router REST API untuk Catat Cepat, Transaksi Manual, CRUD Riwayat, dan Impor CSV."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile

from models.validators import ValidationError
from services.budget_service import _KEEP_EXISTING, BudgetControlService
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
from utils.date_utils import get_month_date_range, resolve_period_date_range
from utils.formatting import format_indonesian_date, format_rupiah, sum_money, to_money_number
from web.deps import (
    MAX_CSV_UPLOAD_BYTES,
    MAX_IMAGE_UPLOAD_BYTES,
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    read_upload_file_limited,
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
    TransactionCategoryPatchRequest,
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
    image_bytes = await read_upload_file_limited(
        file,
        max_bytes=MAX_IMAGE_UPLOAD_BYTES,
        label="file gambar struk",
    )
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
    custom_keywords = service.list_category_keywords()
    history_signals = service.get_category_history_signals()
    parsed = parse_quick_input(
        body.text,
        categories=categories,
        accounts=accounts,
        reference_date=ref_date,
        custom_keywords=custom_keywords,
        history_signals=history_signals,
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
            "category_suggestions": parsed.category_suggestions,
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


_AUTO_BANK_EXPENSE_KEYWORDS: tuple[str, ...] = (
    "biaya admin bulanan",
    "biaya admin bank",
    "biaya administrasi bank",
    "biaya administrasi bulanan",
    "biaya admin rekening",
    "biaya admin otomatis",
    "pajak bunga",
    "pph bunga",
)
_AUTO_BANK_INCOME_SOURCES: frozenset[str] = frozenset(
    {
        "bunga",
        "bunga bank",
        "bunga tabungan",
        "bunga harian",
        "bunga bulanan",
        "bunga rekening",
        "pajak bunga",
        "interest",
        "bank interest",
    }
)
_AUTO_BANK_INCOME_KEYWORDS: tuple[str, ...] = (
    "bunga bank",
    "bunga tabungan",
    "bunga harian",
    "bunga bulanan",
    "bunga rekening",
    "bunga otomatis",
    "pajak bunga",
    "pph bunga",
    "interest credit",
    "bank interest",
)


def _is_auto_bank_expense(tx, auto_linked_tx_ids: set[int]) -> bool:
    if tx.id is not None and int(tx.id) in auto_linked_tx_ids:
        return True
    desc_l = (tx.description or "").strip().lower()
    if "transfer" in desc_l:
        return False
    return any(kw in desc_l for kw in _AUTO_BANK_EXPENSE_KEYWORDS)


def _is_auto_bank_income(inc) -> bool:
    src_l = (inc.source or "").strip().lower()
    if src_l in _AUTO_BANK_INCOME_SOURCES:
        return True
    hay = f"{inc.source or ''} {inc.notes or ''}".lower()
    return any(kw in hay for kw in _AUTO_BANK_INCOME_KEYWORDS)


@router.get("/transactions")
def list_transactions(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    account_id: int | None = Query(default=None),
    hide_auto_bank: bool = Query(default=True),
    kind: str = Query(default="all"),
    search: str = Query(default=""),
    include_deleted: bool = Query(default=False),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    scope: str = Query(default="period"),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, _ = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    clean_scope = "all" if str(scope or "").strip().lower() == "all" else "period"

    parsed_from = (
        parse_iso_date(date_from, fallback=None, field_name="Tanggal awal")
        if date_from and str(date_from).strip()
        else None
    )
    parsed_to = (
        parse_iso_date(date_to, fallback=None, field_name="Tanggal akhir")
        if date_to and str(date_to).strip()
        else None
    )
    if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
        raise HTTPException(
            status_code=400,
            detail="Tanggal awal tidak boleh melewati tanggal akhir.",
        )

    closed_ranges: list[tuple[date, date]] = []
    if clean_scope == "all":
        period_closed = False
        query_start = parsed_from or date(2000, 1, 1)
        query_end = parsed_to or date(2100, 12, 31)
        for bp in service.list_budget_periods():
            if bp.period_closed:
                closed_ranges.append(
                    resolve_period_date_range(
                        bp.year, bp.month, bp.effective_start_date, bp.effective_end_date
                    )
                )
        raw_txs = service.transaction_repo.list_by_date_range(
            query_start, query_end, include_deleted=include_deleted
        )
        raw_incomes = (
            service.income_repo.list_by_date_range(
                query_start, query_end, include_deleted=include_deleted
            )
            if service.income_repo is not None
            else []
        )
    else:
        period = service.get_budget_period(y, m)
        period_closed = bool(period is not None and period.period_closed)
        month_start, month_end = service.get_period_date_range(y, m)
        query_start = max(month_start, parsed_from) if parsed_from is not None else month_start
        query_end = min(month_end, parsed_to) if parsed_to is not None else month_end
        if query_start <= query_end:
            raw_txs = [
                tx
                for tx in service.list_period_transactions(y, m, include_deleted=include_deleted)
                if query_start <= tx.transaction_date <= query_end
            ]
            raw_incomes = [
                inc
                for inc in service.list_period_incomes(y, m, include_deleted=include_deleted)
                if query_start <= inc.entry_date <= query_end
            ]
        else:
            raw_txs = []
            raw_incomes = []

    def _is_in_closed_period(target_date: date) -> bool:
        if clean_scope == "all":
            return any(cs <= target_date <= ce for cs, ce in closed_ranges)
        return False

    clean_kind = (kind or "all").strip().lower()
    q = search.strip().lower()

    auto_linked_tx_ids: set[int] = set()
    if query_start <= query_end:
        for lg in service.list_account_automation_logs(include_skipped=False):
            if (
                lg.status == "applied"
                and lg.linked_transaction_id is not None
                and query_start <= lg.effective_date <= query_end
            ):
                auto_linked_tx_ids.add(int(lg.linked_transaction_id))

    timeline_items: list[dict] = []
    hidden_auto_bank_count = 0

    # 1. Pengeluaran (`transactions`: Harian & Non-Harian)
    active_expense_rows = []
    for tx in raw_txs:
        if account_id is not None and tx.account_id != account_id:
            continue
        if tx.deleted_at is None:
            active_expense_rows.append(tx)
        is_locked = getattr(tx, "locked_pocket_id", None) is not None
        is_special = getattr(tx, "category_budget_scope", "daily") == "special"
        is_non_daily = bool(is_locked or tx.is_reward or is_special)
        if is_locked:
            entry_kind = "locked"
            badge_label = "Non-Harian"
            badge_tone = "amber"
        elif tx.is_reward:
            entry_kind = "reward"
            badge_label = "Non-Harian"
            badge_tone = "amber"
        elif is_special:
            entry_kind = "special"
            badge_label = "Non-Harian"
            badge_tone = "amber"
        else:
            entry_kind = "budget"
            badge_label = "Harian"
            badge_tone = "red"

        if category_id is not None and tx.category_id != category_id:
            continue
        if clean_kind == "expense":
            pass
        elif clean_kind in ("non_daily", "special", "reward"):
            if not is_non_daily:
                continue
        elif clean_kind in ("daily", "budget"):
            if is_non_daily:
                continue
        elif clean_kind == "locked":
            if not is_locked:
                continue
        elif clean_kind != "all" and entry_kind != clean_kind:
            continue

        ser = serialize_transaction(tx)
        if q:
            haystack = " ".join(
                [
                    ser["description"],
                    ser["category_name"],
                    ser["account_name"],
                    ser["locked_pocket_name"],
                    ser["transaction_date"],
                    badge_label,
                ]
            ).lower()
            if q not in haystack:
                continue

        is_auto_bank = _is_auto_bank_expense(tx, auto_linked_tx_ids)
        if hide_auto_bank and is_auto_bank:
            hidden_auto_bank_count += 1
            continue

        tx_closed = _is_in_closed_period(tx.transaction_date)
        timeline_items.append(
            {
                **ser,
                "entry_kind": entry_kind,
                "is_non_daily": is_non_daily,
                "scope_label": "Non-Harian" if is_non_daily else "Harian",
                "is_auto_bank": is_auto_bank,
                "entity_type": "transaction",
                "entity_id": tx.id,
                "timeline_key": f"tx-{tx.id}",
                "badge_label": badge_label,
                "badge_tone": badge_tone,
                "direction_sign": "-",
                "editable": (not ser["is_deleted"]) and (not tx_closed),
                "deletable": not tx_closed,
                "sort_priority": 30,
            }
        )

    # 2. Transfer antar rekening (0% dampak ke budget harian)
    transfers = (
        service.list_transfers(start_date=query_start, end_date=query_end)
        if query_start <= query_end
        else []
    )
    transfer_sum_d = []
    if category_id is None:
        for tr in transfers:
            if (
                account_id is not None
                and tr.from_account_id != account_id
                and tr.to_account_id != account_id
            ):
                continue
            amt = to_money_number(tr.amount)
            transfer_sum_d.append(amt)
            if clean_kind not in ("all", "transfer"):
                continue
            tr_ser = serialize_transfer(tr)
            route_label = f"{tr_ser['from_account_name']} -> {tr_ser['to_account_name']}"
            fee_txt = (
                f" | Admin {tr_ser['fee_amount_formatted']}"
                if to_money_number(tr.fee_amount) > 0
                else ""
            )
            desc = (tr_ser["notes"] or "Transfer antar dompet") + fee_txt
            if q:
                haystack = " ".join(
                    [
                        route_label,
                        desc,
                        tr_ser["from_account_name"],
                        tr_ser["to_account_name"],
                        tr_ser["transfer_date"],
                        "transfer",
                    ]
                ).lower()
                if q not in haystack:
                    continue
            tr_closed = _is_in_closed_period(tr.transfer_date)
            timeline_items.append(
                {
                    **tr_ser,
                    "transaction_date": tr_ser["transfer_date"],
                    "account_id": tr.from_account_id,
                    "account_name": route_label,
                    "category_id": None,
                    "category_name": "Transfer Dompet",
                    "locked_pocket_id": None,
                    "locked_pocket_name": "",
                    "split_bill_id": None,
                    "description": desc,
                    "is_reward": False,
                    "is_non_daily": False,
                    "scope_label": "Transfer",
                    "is_auto_bank": False,
                    "is_complete": True,
                    "is_deleted": False,
                    "deleted_at": None,
                    "entry_kind": "transfer",
                    "entity_type": "transfer",
                    "entity_id": tr.id,
                    "timeline_key": f"tr-{tr.id}",
                    "badge_label": "Transfer",
                    "badge_tone": "neutral",
                    "direction_sign": "~",
                    "route_label": route_label,
                    "editable": not tr_closed,
                    "deletable": not tr_closed,
                    "sort_priority": 20,
                }
            )

    # 3. Pemasukan (`income_entries`)
    filtered_incomes = [
        inc for inc in raw_incomes if account_id is None or inc.account_id == account_id
    ]
    income_sum_d = [to_money_number(i.amount) for i in filtered_incomes if not i.is_deleted]
    if category_id is None:
        for inc in filtered_incomes:
            if clean_kind not in ("all", "income"):
                continue
            inc_ser = serialize_income(inc)
            desc = inc_ser["notes"] or inc_ser["source"] or "Pemasukan kas"
            if q:
                haystack = " ".join(
                    [
                        inc_ser["source"],
                        desc,
                        inc_ser["account_name"],
                        inc_ser["entry_date"],
                        "pemasukan",
                    ]
                ).lower()
                if q not in haystack:
                    continue
            is_auto_bank = _is_auto_bank_income(inc)
            if hide_auto_bank and is_auto_bank:
                hidden_auto_bank_count += 1
                continue
            inc_closed = _is_in_closed_period(inc.entry_date)
            timeline_items.append(
                {
                    **inc_ser,
                    "transaction_date": inc_ser["entry_date"],
                    "category_id": None,
                    "category_name": inc_ser["source"] or "Pemasukan",
                    "locked_pocket_id": None,
                    "locked_pocket_name": "",
                    "split_bill_id": None,
                    "description": desc,
                    "is_reward": False,
                    "is_non_daily": False,
                    "scope_label": "Pemasukan",
                    "is_auto_bank": is_auto_bank,
                    "is_complete": True,
                    "deleted_at": None,
                    "entry_kind": "income",
                    "entity_type": "income",
                    "entity_id": inc.id,
                    "timeline_key": f"inc-{inc.id}",
                    "badge_label": "Pemasukan",
                    "badge_tone": "green",
                    "direction_sign": "+",
                    "editable": (not inc_ser["is_deleted"]) and (not inc_closed),
                    "deletable": (not inc_ser["is_deleted"]) and (not inc_closed),
                    "sort_priority": 10,
                }
            )

    # 4. Pelunasan Utang / Piutang (`reimbursement_payments` non-impas)
    settlement_sum_d = []
    if category_id is None and query_start <= query_end:
        for r in service.list_reimbursements(include_deleted=False):
            for pay in getattr(r, "payments", []) or []:
                if pay.account_id is None:
                    continue
                if account_id is not None and pay.account_id != account_id:
                    continue
                if pay.payment_date < query_start or pay.payment_date > query_end:
                    continue
                p_amt = to_money_number(pay.amount)
                settlement_sum_d.append(p_amt)
                if clean_kind not in ("all", "settlement"):
                    continue
                is_in = r.direction == "receivable"
                cp_name = r.counterparty or "Pihak lain"
                acc_label = pay.account_name or f"Akun #{pay.account_id}"
                desc = pay.notes or (f"Pelunasan piutang dari {cp_name}" if is_in else f"Bayar utang ke {cp_name}")
                if q:
                    haystack = " ".join(
                        [
                            cp_name,
                            desc,
                            acc_label,
                            r.description or "",
                            pay.payment_date.isoformat(),
                            "pelunasan utang piutang",
                        ]
                    ).lower()
                    if q not in haystack:
                        continue
                pay_closed = _is_in_closed_period(pay.payment_date)
                timeline_items.append(
                    {
                        "id": pay.id,
                        "transaction_date": pay.payment_date.isoformat(),
                        "date_label": format_indonesian_date(pay.payment_date),
                        "amount": p_amt,
                        "amount_formatted": format_rupiah(p_amt),
                        "category_id": None,
                        "category_name": "Pelunasan Piutang" if is_in else "Bayar Utang",
                        "account_id": pay.account_id,
                        "account_name": acc_label,
                        "locked_pocket_id": None,
                        "locked_pocket_name": "",
                        "split_bill_id": None,
                        "description": f"{cp_name}: {desc}",
                        "is_reward": False,
                        "is_non_daily": False,
                        "scope_label": "Pelunasan",
                        "is_auto_bank": False,
                        "is_complete": True,
                        "is_deleted": False,
                        "deleted_at": None,
                        "entry_kind": "settlement",
                        "entity_type": "reimbursement_payment",
                        "entity_id": pay.id,
                        "parent_id": r.id,
                        "counterparty": cp_name,
                        "direction": r.direction,
                        "badge_label": "Pelunasan Masuk" if is_in else "Bayar Utang",
                        "badge_tone": "green" if is_in else "blue",
                        "direction_sign": "+" if is_in else "-",
                        "timeline_key": f"pay-{pay.id}",
                        "editable": False,
                        "deletable": not pay_closed,
                        "sort_priority": 25,
                    }
                )

    # 5. Mutasi Kekayaan (Top-up/Tarik Aset, Setor Target, Bayar Utang Kekayaan)
    wealth_flow_sum_d = []
    if category_id is None and query_start <= query_end and service.wealth_repo is not None:
        asset_by_id = {int(a.id): a for a in service.list_wealth_assets() if a.id is not None}
        goal_by_id = {int(g.id): g for g in service.list_financial_goals() if g.id is not None}
        liab_by_id = {int(l.id): l for l in service.list_wealth_liabilities() if l.id is not None}

        for mv in service.list_wealth_asset_movements():
            if mv.account_id is None or mv.movement_type not in ("topup", "withdraw"):
                continue
            mv_dt = mv.movement_date
            if mv_dt is None or mv_dt < query_start or mv_dt > query_end:
                continue
            if account_id is not None and mv.account_id != account_id:
                continue
            m_amt = to_money_number(mv.amount)
            wealth_flow_sum_d.append(m_amt)
            if clean_kind not in ("all", "transfer", "wealth_flow"):
                continue
            is_topup = mv.movement_type == "topup"
            asset_obj = asset_by_id.get(int(mv.asset_id))
            asset_name = asset_obj.name if asset_obj is not None else f"Aset #{mv.asset_id}"
            acc_label = mv.account_name or f"Akun #{mv.account_id}"
            badge_label = "Investasi" if is_topup else "Tarik Aset"
            desc = mv.notes or (f"Top up aset {asset_name}" if is_topup else f"Tarik dana aset {asset_name}")
            if q:
                haystack = " ".join(
                    [asset_name, desc, acc_label, mv_dt.isoformat(), badge_label, "kekayaan"]
                ).lower()
                if q not in haystack:
                    continue
            mv_closed = _is_in_closed_period(mv_dt)
            timeline_items.append(
                {
                    "id": mv.id,
                    "transaction_date": mv_dt.isoformat(),
                    "date_label": format_indonesian_date(mv_dt),
                    "amount": m_amt,
                    "amount_formatted": format_rupiah(m_amt),
                    "category_id": None,
                    "category_name": badge_label,
                    "account_id": mv.account_id,
                    "account_name": acc_label,
                    "locked_pocket_id": None,
                    "locked_pocket_name": "",
                    "split_bill_id": None,
                    "description": desc,
                    "is_reward": False,
                    "is_non_daily": False,
                    "scope_label": "Kekayaan",
                    "is_auto_bank": False,
                    "is_complete": True,
                    "is_deleted": False,
                    "deleted_at": None,
                    "entry_kind": "wealth_flow",
                    "entity_type": "wealth_asset_movement",
                    "entity_id": mv.id,
                    "parent_id": mv.asset_id,
                    "badge_label": badge_label,
                    "badge_tone": "teal" if is_topup else "green",
                    "direction_sign": "-" if is_topup else "+",
                    "timeline_key": f"wmv-{mv.id}",
                    "editable": False,
                    "deletable": not mv_closed,
                    "sort_priority": 22,
                }
            )

        for gc in service.list_goal_contributions():
            if gc.account_id is None:
                continue
            gc_dt = gc.contribution_date
            if gc_dt is None or gc_dt < query_start or gc_dt > query_end:
                continue
            if account_id is not None and gc.account_id != account_id:
                continue
            g_amt = to_money_number(gc.amount)
            wealth_flow_sum_d.append(g_amt)
            if clean_kind not in ("all", "transfer", "wealth_flow"):
                continue
            goal_obj = goal_by_id.get(int(gc.goal_id))
            goal_name = goal_obj.name if goal_obj is not None else f"Target #{gc.goal_id}"
            acc_label = gc.account_name or f"Akun #{gc.account_id}"
            badge_label = "Setor Target"
            desc = gc.notes or f"Setoran target {goal_name}"
            if q:
                haystack = " ".join(
                    [goal_name, desc, acc_label, gc_dt.isoformat(), badge_label, "kekayaan"]
                ).lower()
                if q not in haystack:
                    continue
            gc_closed = _is_in_closed_period(gc_dt)
            timeline_items.append(
                {
                    "id": gc.id,
                    "transaction_date": gc_dt.isoformat(),
                    "date_label": format_indonesian_date(gc_dt),
                    "amount": g_amt,
                    "amount_formatted": format_rupiah(g_amt),
                    "category_id": None,
                    "category_name": badge_label,
                    "account_id": gc.account_id,
                    "account_name": acc_label,
                    "locked_pocket_id": None,
                    "locked_pocket_name": "",
                    "split_bill_id": None,
                    "description": desc,
                    "is_reward": False,
                    "is_non_daily": False,
                    "scope_label": "Kekayaan",
                    "is_auto_bank": False,
                    "is_complete": True,
                    "is_deleted": False,
                    "deleted_at": None,
                    "entry_kind": "wealth_flow",
                    "entity_type": "goal_contribution",
                    "entity_id": gc.id,
                    "parent_id": gc.goal_id,
                    "badge_label": badge_label,
                    "badge_tone": "teal",
                    "direction_sign": "-",
                    "timeline_key": f"wgc-{gc.id}",
                    "editable": False,
                    "deletable": not gc_closed,
                    "sort_priority": 21,
                }
            )

        for lp in service.list_wealth_liability_payments():
            if lp.account_id is None:
                continue
            lp_dt = lp.payment_date
            if lp_dt is None or lp_dt < query_start or lp_dt > query_end:
                continue
            if account_id is not None and lp.account_id != account_id:
                continue
            l_amt = to_money_number(lp.amount)
            wealth_flow_sum_d.append(l_amt)
            if clean_kind not in ("all", "transfer", "wealth_flow", "settlement"):
                continue
            liab_obj = liab_by_id.get(int(lp.liability_id))
            liab_name = lp.liability_name or (liab_obj.name if liab_obj is not None else f"Utang #{lp.liability_id}")
            acc_label = lp.account_name or f"Akun #{lp.account_id}"
            badge_label = "Bayar Utang"
            desc = lp.notes or f"Bayar utang {liab_name}"
            if q:
                haystack = " ".join(
                    [liab_name, desc, acc_label, lp_dt.isoformat(), badge_label, "kekayaan"]
                ).lower()
                if q not in haystack:
                    continue
            lp_closed = _is_in_closed_period(lp_dt)
            timeline_items.append(
                {
                    "id": lp.id,
                    "transaction_date": lp_dt.isoformat(),
                    "date_label": format_indonesian_date(lp_dt),
                    "amount": l_amt,
                    "amount_formatted": format_rupiah(l_amt),
                    "category_id": None,
                    "category_name": badge_label,
                    "account_id": lp.account_id,
                    "account_name": acc_label,
                    "locked_pocket_id": None,
                    "locked_pocket_name": "",
                    "split_bill_id": None,
                    "description": desc,
                    "is_reward": False,
                    "is_non_daily": False,
                    "scope_label": "Kekayaan",
                    "is_auto_bank": False,
                    "is_complete": True,
                    "is_deleted": False,
                    "deleted_at": None,
                    "entry_kind": "wealth_flow",
                    "entity_type": "wealth_liability_payment",
                    "entity_id": lp.id,
                    "parent_id": lp.liability_id,
                    "badge_label": badge_label,
                    "badge_tone": "amber",
                    "direction_sign": "-",
                    "timeline_key": f"wlp-{lp.id}",
                    "editable": False,
                    "deletable": not lp_closed,
                    "sort_priority": 23,
                }
            )

    # Urutkan terbaru di atas
    timeline_items.sort(
        key=lambda it: (it["transaction_date"], int(it.get("sort_priority", 0)), int(it.get("entity_id") or 0)),
        reverse=True,
    )

    # Total pengeluaran harian TIDAK pernah tercemar pokok Transfer, Pemasukan, Pelunasan, atau penyaringan tampilan
    core_sum = sum_money(
        t.amount
        for t in active_expense_rows
        if not t.is_reward and getattr(t, "locked_pocket_id", None) is None
    )
    reward_sum = sum_money(t.amount for t in active_expense_rows if t.is_reward)
    locked_sum = sum_money(
        t.amount for t in active_expense_rows if getattr(t, "locked_pocket_id", None) is not None
    )
    daily_sum = sum_money(
        t.amount
        for t in active_expense_rows
        if not (
            t.is_reward
            or getattr(t, "locked_pocket_id", None) is not None
            or getattr(t, "category_budget_scope", "daily") == "special"
        )
    )
    non_daily_sum = sum_money(
        t.amount
        for t in active_expense_rows
        if (
            t.is_reward
            or getattr(t, "locked_pocket_id", None) is not None
            or getattr(t, "category_budget_scope", "daily") == "special"
        )
    )
    total_sum = sum_money((core_sum, reward_sum, locked_sum))
    transfer_total = sum_money(transfer_sum_d)
    income_total = sum_money(income_sum_d)
    settlement_total = sum_money(settlement_sum_d)
    wealth_flow_total = sum_money(wealth_flow_sum_d)

    active_timeline_count = sum(1 for it in timeline_items if not it.get("is_deleted"))

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "scope": clean_scope,
            "date_from": parsed_from.isoformat() if parsed_from is not None else None,
            "date_to": parsed_to.isoformat() if parsed_to is not None else None,
            "period_closed": period_closed,
            "hidden_auto_bank_count": hidden_auto_bank_count,
            "totals": {
                "count": active_timeline_count,
                "expense_count": len(active_expense_rows),
                "core_budget_expense": core_sum,
                "core_budget_expense_formatted": format_rupiah(core_sum),
                "daily_expense": daily_sum,
                "daily_expense_formatted": format_rupiah(daily_sum),
                "non_daily_expense": non_daily_sum,
                "non_daily_expense_formatted": format_rupiah(non_daily_sum),
                "reward_expense": reward_sum,
                "reward_expense_formatted": format_rupiah(reward_sum),
                "locked_pocket_expense": locked_sum,
                "locked_pocket_expense_formatted": format_rupiah(locked_sum),
                "total_cash_outflow": total_sum,
                "total_cash_outflow_formatted": format_rupiah(total_sum),
                "transfer_total": transfer_total,
                "transfer_total_formatted": format_rupiah(transfer_total),
                "income_total": income_total,
                "income_total_formatted": format_rupiah(income_total),
                "settlement_total": settlement_total,
                "settlement_total_formatted": format_rupiah(settlement_total),
                "wealth_flow_total": wealth_flow_total,
                "wealth_flow_total_formatted": format_rupiah(wealth_flow_total),
            },
            "items": timeline_items,
        }
    )


def _try_auto_learn_keyword(
    service: BudgetControlService,
    description: str | None,
    category_id: int | None,
) -> bool:
    """Mempelajari keyword dari deskripsi transaksi secara aman tanpa menggagalkan penyimpanan."""
    if not description or category_id is None:
        return False
    try:
        return bool(
            service.learn_category_keyword_from_transaction(description, int(category_id))
        )
    except Exception:
        return False


def _trigger_tx_sheets_sync(
    service: BudgetControlService,
    *,
    reason: str,
    learned_keyword: bool = False,
) -> None:
    if not learned_keyword:
        trigger_sheets_sync_after_write(service, reason=reason)
        return
    from services.google_sheets_sync import (
        TAB_SETTINGS,
        resolve_tabs_for_reason,
    )
    from services.google_sheets_sync import (
        trigger_sheets_sync_after_write as _enqueue_sync_with_tabs,
    )

    base_tabs = resolve_tabs_for_reason(reason)
    merged_tabs = base_tabs if TAB_SETTINGS in base_tabs else (*base_tabs, TAB_SETTINGS)
    _enqueue_sync_with_tabs(service, reason=reason, tabs=merged_tabs)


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
    learned = _try_auto_learn_keyword(service, created.description, created.category_id)
    _trigger_tx_sheets_sync(service, reason="create_transaction", learned_keyword=learned)
    return sanitize_payload(
        {
            "transaction": serialize_transaction(created),
            "message": f"Pengeluaran {format_rupiah(created.amount)} berhasil disimpan.",
        }
    )


def _resolve_tx_sync_reason(
    service: BudgetControlService,
    tx_id: int,
    *,
    action: str,
    default_reason: str,
    include_deleted: bool = False,
) -> tuple[str, bool]:
    """Tentukan reason sync Google Sheets dan apakah transaksi tertaut ke Split Bill."""
    existing_tx = service.transaction_repo.get_by_id(tx_id, include_deleted=include_deleted)
    if existing_tx is not None and getattr(existing_tx, "split_bill_id", None) is not None:
        if action == "delete":
            return "delete_split_bill", True
        if action == "restore":
            return "split_bill", True
        return "update_split_bill", True
    if service.reimbursement_repo is not None:
        for r in service.reimbursement_repo.list_all(include_deleted=True):
            if r.linked_transaction_id == tx_id:
                if action == "delete":
                    return "delete_reimbursement", False
                if action == "restore":
                    return "create_reimbursement", False
                return "update_reimbursement", False
    return default_reason, False


@router.put("/transactions/{tx_id}")
def update_transaction(
    tx_id: int,
    body: TransactionUpdateRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    tx_date = parse_iso_date(body.transaction_date, field_name="Tanggal transaksi")
    amount_val = parse_rupiah_input(body.amount, "Nominal", allow_zero=False)
    prev_tx = service.transaction_repo.get_by_id(tx_id, include_deleted=False)
    sync_reason, is_split = _resolve_tx_sync_reason(
        service, tx_id, action="update", default_reason="update_transaction"
    )
    locked_pocket_arg = (
        None
        if body.clear_locked_pocket
        else (
            body.locked_pocket_id
            if "locked_pocket_id" in body.model_fields_set
            else _KEEP_EXISTING
        )
    )
    updated = service.update_expense(
        tx_id,
        transaction_date=tx_date,
        amount=amount_val,
        category_id=body.category_id,
        description=body.description,
        is_reward=bool(body.is_reward),
        is_complete=bool(body.is_complete),
        account_id=body.account_id,
        locked_pocket_id=locked_pocket_arg,
        clear_locked_pocket=bool(body.clear_locked_pocket),
    )
    learned = False
    if (
        prev_tx is None
        or prev_tx.category_id != updated.category_id
        or (prev_tx.description or "").strip() != (updated.description or "").strip()
    ):
        learned = _try_auto_learn_keyword(service, updated.description, updated.category_id)
    _trigger_tx_sheets_sync(service, reason=sync_reason, learned_keyword=learned)
    msg = (
        f"Perubahan Split Bill ({format_rupiah(updated.amount)}) beserta talangan & saldo dompet berhasil diperbarui."
        if is_split
        else f"Perubahan transaksi ({format_rupiah(updated.amount)}) berhasil disimpan."
    )
    return sanitize_payload(
        {
            "transaction": serialize_transaction(updated),
            "message": msg,
        }
    )


@router.post("/transactions/{transaction_id}/mark-non-daily")
def mark_transaction_non_daily_endpoint(
    transaction_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    sync_reason, _ = _resolve_tx_sync_reason(
        service, transaction_id, action="update", default_reason="update_transaction"
    )
    try:
        updated = service.mark_transaction_non_daily(transaction_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    trigger_sheets_sync_after_write(service, reason=sync_reason)
    return sanitize_payload(
        {
            "transaction": serialize_transaction(updated),
            "message": "Dipindahkan ke Non-Harian. Jatah hari ini diperbarui.",
        }
    )


@router.patch("/transactions/{tx_id}/category")
def patch_transaction_category(
    tx_id: int,
    body: TransactionCategoryPatchRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    sync_reason, _ = _resolve_tx_sync_reason(
        service, tx_id, action="update", default_reason="update_transaction_category"
    )
    result = service.update_transaction_category(tx_id, body.category_id)
    saved = result["transaction"]
    cat = result["category"]
    suggested_kw = result["suggested_keyword"]
    learned = _try_auto_learn_keyword(
        service, saved.description, int(cat.id) if cat.id is not None else None
    )
    _trigger_tx_sheets_sync(service, reason=sync_reason, learned_keyword=learned)
    return sanitize_payload(
        {
            "transaction": serialize_transaction(saved),
            "category_id": int(cat.id) if cat.id is not None else None,
            "category_name": cat.name,
            "suggested_keyword": suggested_kw,
            "message": f"Kategori diubah menjadi '{cat.name}'.",
        }
    )


@router.delete("/transactions/{tx_id}")
def delete_transaction(
    tx_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    sync_reason, is_split = _resolve_tx_sync_reason(
        service, tx_id, action="delete", default_reason="delete_transaction"
    )
    deleted = service.soft_delete_transaction(tx_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan atau sudah dihapus.")
    trigger_sheets_sync_after_write(service, reason=sync_reason)
    msg = (
        "Split Bill beserta seluruh talangan/piutang tertaut berhasil dihapus dan saldo dompet dipulihkan."
        if is_split
        else "Transaksi berhasil dihapus. Kamu bisa pulihkan kapan saja."
    )
    return sanitize_payload(
        {
            "deleted": True,
            "id": tx_id,
            "message": msg,
        }
    )


@router.post("/transactions/{tx_id}/restore")
def restore_transaction(
    tx_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    sync_reason, is_split = _resolve_tx_sync_reason(
        service,
        tx_id,
        action="restore",
        default_reason="restore_transaction",
        include_deleted=True,
    )
    restored = service.restore_transaction(tx_id)
    if not restored:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan atau sudah aktif.")
    trigger_sheets_sync_after_write(service, reason=sync_reason)
    msg = (
        "Split Bill beserta seluruh talangan/piutang tertaut berhasil dipulihkan kembali."
        if is_split
        else "Transaksi berhasil dipulihkan kembali."
    )
    return sanitize_payload(
        {
            "restored": True,
            "id": tx_id,
            "message": msg,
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
        content_bytes = await read_upload_file_limited(
            file,
            max_bytes=MAX_CSV_UPLOAD_BYTES,
            label="file CSV mutasi",
        )
        raw_text = content_bytes.decode("utf-8-sig", errors="replace")
    elif csv_content is not None:
        if len(csv_content.encode("utf-8")) > MAX_CSV_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Ukuran data CSV mutasi terlalu besar (maksimal 5 MB).",
            )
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
        if len(body.csv_content.encode("utf-8")) > MAX_CSV_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Ukuran data CSV mutasi terlalu besar (maksimal 5 MB).",
            )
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
