"""Router REST API untuk Template & Pengingat Transaksi Rutin Bulanan."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.formatting import format_month_year, format_rupiah
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_recurring_status_item,
    serialize_recurring_template,
    trigger_sheets_sync_after_write,
)
from web.schemas import RecurringActionRequest, RecurringTransactionSaveRequest

router = APIRouter(prefix="/api/recurring", tags=["recurring"])


@router.get("")
def list_recurring(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    status_data = service.get_recurring_status(y, m, as_of_date=ref_date)
    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_month_year(y, m),
            "pending_count": int(status_data["pending_count"]),
            "items": [serialize_recurring_status_item(it) for it in status_data["items"]],
            "reminders": [serialize_recurring_status_item(it) for it in status_data["reminders"]],
        }
    )


@router.post("", status_code=201)
def create_recurring_template(
    body: RecurringTransactionSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amount_val = parse_rupiah_input(body.amount, "Nominal transaksi rutin", allow_zero=False)
    created = service.create_recurring_template(
        name=body.name,
        tx_type=body.tx_type,
        amount=amount_val,
        category_id=body.category_id,
        account_id=body.account_id,
        locked_pocket_id=body.locked_pocket_id,
        due_day=body.due_day,
        income_source=body.income_source,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="recurring_transaction")
    return sanitize_payload(
        {
            "template": serialize_recurring_template(created),
            "message": f"Template rutin '{created.name}' ({format_rupiah(created.amount)}) berhasil disimpan.",
        }
    )


@router.put("/{template_id}")
def update_recurring_template(
    template_id: int,
    body: RecurringTransactionSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amount_val = parse_rupiah_input(body.amount, "Nominal transaksi rutin", allow_zero=False)
    updated = service.update_recurring_template(
        template_id,
        name=body.name,
        tx_type=body.tx_type,
        amount=amount_val,
        category_id=body.category_id,
        account_id=body.account_id,
        locked_pocket_id=body.locked_pocket_id,
        due_day=body.due_day,
        income_source=body.income_source,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="recurring_transaction")
    return sanitize_payload(
        {
            "template": serialize_recurring_template(updated),
            "message": f"Template rutin '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/{template_id}")
def delete_recurring_template(
    template_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_recurring_template(template_id)
    if not deleted:
        raise LookupError("Template transaksi rutin tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="recurring_transaction")
    return sanitize_payload(
        {
            "deleted": True,
            "message": "Template transaksi rutin berhasil dihapus.",
        }
    )


@router.post("/{template_id}/record")
def record_recurring_month(
    template_id: int,
    body: RecurringActionRequest | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    act_dt = (
        parse_iso_date(body.action_date, field_name="Tanggal pencatatan")
        if body and body.action_date
        else None
    )
    result = service.record_recurring_for_month(
        template_id,
        year=body.year if body else None,
        month=body.month if body else None,
        action_date=act_dt,
    )
    trigger_sheets_sync_after_write(service, reason="recurring_record")
    tpl = result["template"]
    return sanitize_payload(
        {
            "recorded": True,
            "action_date": result["action_date"].isoformat(),
            "message": f"Transaksi rutin '{tpl.name}' ({format_rupiah(tpl.amount)}) berhasil dicatat.",
        }
    )


@router.post("/{template_id}/skip")
def skip_recurring_month(
    template_id: int,
    body: RecurringActionRequest | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    act_dt = (
        parse_iso_date(body.action_date, field_name="Tanggal lewati")
        if body and body.action_date
        else None
    )
    occ = service.skip_recurring_for_month(
        template_id,
        year=body.year if body else None,
        month=body.month if body else None,
        action_date=act_dt,
    )
    trigger_sheets_sync_after_write(service, reason="recurring_transaction")
    return sanitize_payload(
        {
            "skipped": True,
            "year": occ.year,
            "month": occ.month,
            "message": f"Pengingat bulan {format_month_year(occ.year, occ.month)} dilewati.",
        }
    )
