"""Router API untuk Pos Terkunci Non-Operasional (Tabungan/Buffer, Kewajiban, Lainnya)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from services.budget_service import BudgetControlService
from web.deps import (
    get_service,
    parse_rupiah_input,
    sanitize_payload,
    serialize_ledger_summary,
    serialize_locked_pocket,
    trigger_sheets_sync_after_write,
)
from web.schemas import LockedPocketSaveRequest

router = APIRouter(prefix="/api/locked-pockets", tags=["locked-pockets"])


@router.get("")
def list_locked_pockets(
    active_only: bool = False,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    pockets = service.list_locked_pockets(active_only=active_only)
    ledger = service.get_ledger_summary()
    return sanitize_payload(
        {
            "items": [serialize_locked_pocket(p) for p in pockets],
            "ledger_summary": serialize_ledger_summary(ledger),
        }
    )


@router.post("")
def create_locked_pocket(
    body: LockedPocketSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    allocated = parse_rupiah_input(body.allocated_amount, "Nominal Pos Terkunci", allow_zero=True)
    created = service.create_locked_pocket(
        name=body.name,
        pocket_type=body.pocket_type,
        allocated_amount=allocated,
        account_id=body.account_id,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="locked_pocket")
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pos Terkunci '{created.name}' berhasil ditambahkan.",
            "item": serialize_locked_pocket(created),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )


@router.put("/{pocket_id}")
def update_locked_pocket(
    pocket_id: int,
    body: LockedPocketSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    allocated = parse_rupiah_input(body.allocated_amount, "Nominal Pos Terkunci", allow_zero=True)
    updated = service.update_locked_pocket(
        pocket_id,
        name=body.name,
        pocket_type=body.pocket_type,
        allocated_amount=allocated,
        account_id=body.account_id,
        notes=body.notes,
        is_active=body.is_active,
    )
    trigger_sheets_sync_after_write(service, reason="locked_pocket")
    return sanitize_payload(
        {
            "ok": True,
            "message": f"Pos Terkunci '{updated.name}' berhasil diperbarui.",
            "item": serialize_locked_pocket(updated),
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )


@router.delete("/{pocket_id}")
def delete_locked_pocket(
    pocket_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict[str, Any]:
    deleted = service.delete_locked_pocket(pocket_id)
    if deleted:
        trigger_sheets_sync_after_write(service, reason="locked_pocket")
    return sanitize_payload(
        {
            "ok": deleted,
            "message": "Pos Terkunci berhasil dihapus." if deleted else "Pos Terkunci tidak ditemukan.",
            "ledger_summary": serialize_ledger_summary(service.get_ledger_summary()),
        }
    )
