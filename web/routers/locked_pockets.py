"""Router API untuk Pos Terkunci Non-Operasional (Tabungan/Buffer, Kewajiban, Lainnya)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from web.deps import (
    get_service,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_ledger_summary,
    serialize_locked_pocket,
    serialize_transaction,
    trigger_sheets_sync_after_write,
)
from web.schemas import LockedPocketSaveRequest, LockedPocketUseRequest

router = APIRouter(prefix="/api/locked-pockets", tags=["locked-pockets"])


@router.get("")
def list_locked_pockets(
    active_only: bool = False,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    pockets = service.list_locked_pockets(active_only=active_only)
    ledger = service.get_ledger_summary()
    cash_layers = service.get_cash_three_layers_summary(y, m, ref_date)
    return sanitize_payload(
        {
            "items": [serialize_locked_pocket(p) for p in pockets],
            "ledger_summary": serialize_ledger_summary(ledger),
            "cash_three_layers": cash_layers,
        }
    )


@router.post("")
def create_locked_pocket(
    body: LockedPocketSaveRequest,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    allocated = parse_rupiah_input(body.allocated_amount, "Nominal Pos Terkunci", allow_zero=True)
    acc_id = body.account_id if body.account_id is not None else body.source_account_id
    created = service.create_locked_pocket(
        name=body.name,
        pocket_type=body.pocket_type,
        allocated_amount=allocated,
        account_id=acc_id,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="locked_pocket")
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pos Terkunci '{created.name}' berhasil ditambahkan.",
            "item": serialize_locked_pocket(created),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "cash_three_layers": service.get_cash_three_layers_summary(y, m, ref_date),
        }
    )


@router.put("/{pocket_id}")
def update_locked_pocket(
    pocket_id: int,
    body: LockedPocketSaveRequest,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    allocated = parse_rupiah_input(body.allocated_amount, "Nominal Pos Terkunci", allow_zero=True)
    acc_id = body.account_id if body.account_id is not None else body.source_account_id
    updated = service.update_locked_pocket(
        pocket_id,
        name=body.name,
        pocket_type=body.pocket_type,
        allocated_amount=allocated,
        account_id=acc_id,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="locked_pocket")
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pos Terkunci '{updated.name}' berhasil diperbarui.",
            "item": serialize_locked_pocket(updated),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "cash_three_layers": service.get_cash_three_layers_summary(y, m, ref_date),
        }
    )


@router.post("/{pocket_id}/use")
def use_locked_pocket(
    pocket_id: int,
    body: LockedPocketUseRequest,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    amount = parse_rupiah_input(body.amount, "Nominal pemakaian Pos Terkunci", allow_zero=False)
    tx, updated_pocket = service.use_locked_pocket(
        pocket_id,
        amount=amount,
        transaction_date=body.transaction_date,
        account_id=body.account_id,
        category_id=body.category_id,
        description=body.description,
    )
    trigger_sheets_sync_after_write(service, reason="create_transaction")
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pemakaian '{updated_pocket.name}' berhasil dicatat tanpa memotong budget harian.",
            "transaction": serialize_transaction(tx),
            "item": serialize_locked_pocket(updated_pocket),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "cash_three_layers": service.get_cash_three_layers_summary(y, m, ref_date),
        }
    )


@router.post("/{pocket_id}/release")
def release_locked_pocket(
    pocket_id: int,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    res = service.release_locked_pocket(pocket_id)
    updated_pocket = res["pocket"]
    released_amount = res["released_amount"]
    trigger_sheets_sync_after_write(service, reason="locked_pocket")
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pos '{updated_pocket.name}' ditutup dan sisa dana dikembalikan ke Dana Bebas Murni.",
            "released_amount": released_amount,
            "item": serialize_locked_pocket(updated_pocket),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "cash_three_layers": service.get_cash_three_layers_summary(y, m, ref_date),
        }
    )


@router.delete("/{pocket_id}")
def delete_locked_pocket(
    pocket_id: int,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    deleted = service.delete_locked_pocket(pocket_id)
    if deleted:
        trigger_sheets_sync_after_write(service, reason="locked_pocket")
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    return sanitize_payload(
        {
            "ok": deleted,
            "message": "Pos Terkunci berhasil dihapus." if deleted else "Pos Terkunci tidak ditemukan.",
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
            "cash_three_layers": service.get_cash_three_layers_summary(y, m, ref_date),
        }
    )
