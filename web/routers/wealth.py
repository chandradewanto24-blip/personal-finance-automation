"""Router REST API untuk Mode Kekayaan & Financial Checkup (Net Worth, Progress, 6 Rasio)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.formatting import format_month_year, format_rupiah, format_signed_rupiah
from web.deps import (
    get_service,
    parse_iso_date,
    parse_optional_rupiah_input,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_account,
    serialize_financial_checkup,
    serialize_net_worth_snapshot,
    serialize_reimbursement,
    serialize_wealth_asset,
    serialize_wealth_liability,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    CheckupAssumptionsSaveRequest,
    NetWorthSnapshotCaptureRequest,
    NetWorthSnapshotSaveRequest,
    WealthAssetSaveRequest,
    WealthLiabilitySaveRequest,
)

router = APIRouter(prefix="/api/wealth", tags=["wealth"])


@router.get("/overview")
def get_wealth_overview(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    overview = service.get_wealth_overview(y, m, as_of_date=ref_date)

    nw = overview["net_worth"]
    total_assets = max(1, int(nw["total_assets"]))
    wallet_cash = int(nw["wallet_cash_balance"])
    receivable_talangan = int(nw["active_receivables"])
    payable_talangan = int(nw["active_payables"])
    monthly_debt_inst = int(nw["monthly_installments_total"])
    nw_payload = {
        **nw,
        "wallet_cash": wallet_cash,
        "wallet_cash_formatted": format_rupiah(wallet_cash),
        "receivable_talangan": receivable_talangan,
        "receivable_talangan_formatted": format_rupiah(receivable_talangan),
        "cash_assets_formatted": format_rupiah(int(nw["cash_assets"])),
        "investment_assets_formatted": format_rupiah(int(nw["investment_assets"])),
        "fixed_assets_formatted": format_rupiah(int(nw["fixed_assets"])),
        "total_assets_formatted": format_rupiah(int(nw["total_assets"])),
        "payable_talangan": payable_talangan,
        "payable_talangan_formatted": format_rupiah(payable_talangan),
        "manual_short_term_liabilities_formatted": format_rupiah(int(nw["manual_short_term_liabilities"])),
        "short_term_liabilities_formatted": format_rupiah(int(nw["short_term_liabilities"])),
        "long_term_liabilities_formatted": format_rupiah(int(nw["long_term_liabilities"])),
        "total_liabilities_formatted": format_rupiah(int(nw["total_liabilities"])),
        "monthly_debt_installment": monthly_debt_inst,
        "monthly_debt_installment_formatted": format_rupiah(monthly_debt_inst),
        "net_worth_formatted": format_rupiah(int(nw["net_worth"])),
        "cash_share_pct": round((max(0, int(nw["cash_assets"])) / total_assets) * 100.0, 1) if nw["total_assets"] > 0 else 0.0,
        "investment_share_pct": round((int(nw["investment_assets"]) / total_assets) * 100.0, 1) if nw["total_assets"] > 0 else 0.0,
        "fixed_share_pct": round((int(nw["fixed_assets"]) / total_assets) * 100.0, 1) if nw["total_assets"] > 0 else 0.0,
    }

    snapshots_series = []
    for row in overview["snapshots"]:
        delta_amt = row.get("delta_amount")
        growth_pct = row.get("growth_pct")
        snapshots_series.append(
            {
                **row,
                "label": format_month_year(int(row["year"]), int(row["month"])),
                "cash_assets_formatted": format_rupiah(int(row["cash_assets"])),
                "investment_assets_formatted": format_rupiah(int(row["investment_assets"])),
                "fixed_assets_formatted": format_rupiah(int(row["fixed_assets"])),
                "total_assets_formatted": format_rupiah(int(row["total_assets"])),
                "short_term_liabilities_formatted": format_rupiah(int(row["short_term_liabilities"])),
                "long_term_liabilities_formatted": format_rupiah(int(row["long_term_liabilities"])),
                "total_liabilities_formatted": format_rupiah(int(row["total_liabilities"])),
                "net_worth_formatted": format_rupiah(int(row["net_worth"])),
                "mom_delta": delta_amt,
                "mom_delta_formatted": format_signed_rupiah(int(delta_amt)) if delta_amt is not None else "-",
                "mom_growth_pct": growth_pct,
                "mom_growth_formatted": (
                    f"{'+' if float(growth_pct) >= 0 else ''}{float(growth_pct):.1f}%"
                    if growth_pct is not None
                    else "Awal"
                ),
            }
        )

    latest_snap = snapshots_series[-1] if snapshots_series else None
    assumptions = overview["assumptions"]
    ledger_summary = overview["ledger_summary"]
    cash_accounts = ledger_summary.accounts if ledger_summary is not None else []

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_month_year(y, m),
            "reference_date": ref_date.isoformat(),
            "net_worth": nw_payload,
            "cash_accounts": [serialize_account(a) for a in cash_accounts],
            "open_receivables": [serialize_reimbursement(r) for r in overview["open_receivables"]],
            "open_payables": [serialize_reimbursement(r) for r in overview["open_payables"]],
            "assets": [serialize_wealth_asset(a) for a in overview["assets"]],
            "investment_assets": [
                serialize_wealth_asset(a) for a in overview["assets"] if a.asset_group == "investment"
            ],
            "fixed_assets": [
                serialize_wealth_asset(a) for a in overview["assets"] if a.asset_group == "fixed"
            ],
            "liabilities": [serialize_wealth_liability(item) for item in overview["liabilities"]],
            "short_term_liabilities": [
                serialize_wealth_liability(item)
                for item in overview["liabilities"]
                if item.liability_group == "short_term"
            ],
            "long_term_liabilities": [
                serialize_wealth_liability(item)
                for item in overview["liabilities"]
                if item.liability_group == "long_term"
            ],
            "snapshots": snapshots_series,
            "latest_growth": {
                "mom_delta": latest_snap["mom_delta"] if latest_snap else None,
                "mom_delta_formatted": latest_snap["mom_delta_formatted"] if latest_snap else "-",
                "mom_growth_pct": latest_snap["mom_growth_pct"] if latest_snap else None,
                "mom_growth_formatted": latest_snap["mom_growth_formatted"] if latest_snap else "Belum ada",
            },
            "checkup": serialize_financial_checkup(overview["checkup"], assumptions=assumptions),
            "assumptions": assumptions,
        }
    )


@router.post("/assets")
def create_wealth_asset(
    body: WealthAssetSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    curr_val = parse_rupiah_input(body.current_value, "Nilai aset saat ini", allow_zero=True)
    acq_val = parse_rupiah_input(body.acquisition_value, "Nilai perolehan", allow_zero=True)
    upd_dt = parse_iso_date(body.updated_date, fallback=date.today(), field_name="Tanggal pembaruan")
    created = service.create_wealth_asset(
        asset_group=body.asset_group,
        category=body.category,
        name=body.name,
        current_value=curr_val,
        acquisition_value=acq_val,
        updated_date=upd_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_asset")
    return sanitize_payload(
        {
            "asset": serialize_wealth_asset(created),
            "message": f"Aset '{created.name}' ({format_rupiah(created.current_value)}) berhasil ditambahkan.",
        }
    )


@router.put("/assets/{asset_id}")
def update_wealth_asset(
    asset_id: int,
    body: WealthAssetSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    curr_val = parse_rupiah_input(body.current_value, "Nilai aset saat ini", allow_zero=True)
    acq_val = parse_rupiah_input(body.acquisition_value, "Nilai perolehan", allow_zero=True)
    upd_dt = parse_iso_date(body.updated_date, fallback=date.today(), field_name="Tanggal pembaruan")
    updated = service.update_wealth_asset(
        asset_id,
        asset_group=body.asset_group,
        category=body.category,
        name=body.name,
        current_value=curr_val,
        acquisition_value=acq_val,
        updated_date=upd_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_asset")
    return sanitize_payload(
        {
            "asset": serialize_wealth_asset(updated),
            "message": f"Aset '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/assets/{asset_id}")
def delete_wealth_asset(
    asset_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_wealth_asset(asset_id)
    if not deleted:
        raise LookupError("Item aset tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_wealth_asset")
    return sanitize_payload({"deleted": True, "message": "Item aset berhasil dihapus."})


@router.post("/liabilities")
def create_wealth_liability(
    body: WealthLiabilitySaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    rem_val = parse_rupiah_input(body.remaining_amount, "Sisa utang", allow_zero=True)
    inst_val = parse_rupiah_input(body.monthly_installment, "Cicilan bulanan", allow_zero=True)
    due_dt = (
        parse_iso_date(body.due_date, field_name="Tanggal jatuh tempo")
        if body.due_date and str(body.due_date).strip()
        else None
    )
    created = service.create_wealth_liability(
        liability_group=body.liability_group,
        category=body.category,
        name=body.name,
        remaining_amount=rem_val,
        monthly_installment=inst_val,
        due_date=due_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_liability")
    return sanitize_payload(
        {
            "liability": serialize_wealth_liability(created),
            "message": f"Utang '{created.name}' ({format_rupiah(created.remaining_amount)}) berhasil ditambahkan.",
        }
    )


@router.put("/liabilities/{liability_id}")
def update_wealth_liability(
    liability_id: int,
    body: WealthLiabilitySaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    rem_val = parse_rupiah_input(body.remaining_amount, "Sisa utang", allow_zero=True)
    inst_val = parse_rupiah_input(body.monthly_installment, "Cicilan bulanan", allow_zero=True)
    due_dt = (
        parse_iso_date(body.due_date, field_name="Tanggal jatuh tempo")
        if body.due_date and str(body.due_date).strip()
        else None
    )
    updated = service.update_wealth_liability(
        liability_id,
        liability_group=body.liability_group,
        category=body.category,
        name=body.name,
        remaining_amount=rem_val,
        monthly_installment=inst_val,
        due_date=due_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_liability")
    return sanitize_payload(
        {
            "liability": serialize_wealth_liability(updated),
            "message": f"Utang '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/liabilities/{liability_id}")
def delete_wealth_liability(
    liability_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_wealth_liability(liability_id)
    if not deleted:
        raise LookupError("Item utang tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_wealth_liability")
    return sanitize_payload({"deleted": True, "message": "Item utang berhasil dihapus."})


@router.post("/snapshots/capture")
def capture_net_worth_snapshot(
    body: NetWorthSnapshotCaptureRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    snap_dt = (
        parse_iso_date(body.snapshot_date, field_name="Tanggal snapshot")
        if body.snapshot_date
        else date.today()
    )
    y = int(body.year) if body.year is not None else snap_dt.year
    m = int(body.month) if body.month is not None else snap_dt.month
    saved = service.capture_net_worth_snapshot(y, m, snapshot_date=snap_dt, notes=body.notes)
    trigger_sheets_sync_after_write(service, reason="save_net_worth_snapshot")
    return sanitize_payload(
        {
            "snapshot": serialize_net_worth_snapshot(saved),
            "message": (
                f"Snapshot Net Worth {format_month_year(y, m)} tersimpan "
                f"({format_rupiah(saved.net_worth)})."
            ),
        }
    )


@router.post("/snapshots")
def save_manual_net_worth_snapshot(
    body: NetWorthSnapshotSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    snap_dt = (
        parse_iso_date(body.snapshot_date, field_name="Tanggal snapshot")
        if body.snapshot_date
        else date(body.year, body.month, 1)
    )
    saved = service.save_net_worth_snapshot(
        year=body.year,
        month=body.month,
        snapshot_date=snap_dt,
        cash_assets=parse_rupiah_input(body.cash_assets, "Aset kas", allow_zero=True, allow_negative=True),
        investment_assets=parse_rupiah_input(body.investment_assets, "Aset investasi", allow_zero=True),
        fixed_assets=parse_rupiah_input(body.fixed_assets, "Aset tetap", allow_zero=True),
        short_term_liabilities=parse_rupiah_input(body.short_term_liabilities, "Utang jangka pendek", allow_zero=True),
        long_term_liabilities=parse_rupiah_input(body.long_term_liabilities, "Utang jangka panjang", allow_zero=True),
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_net_worth_snapshot")
    return sanitize_payload(
        {
            "snapshot": serialize_net_worth_snapshot(saved),
            "message": f"Snapshot {format_month_year(saved.year, saved.month)} berhasil disimpan.",
        }
    )


@router.delete("/snapshots/{year}/{month}")
def delete_net_worth_snapshot(
    year: int,
    month: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_net_worth_snapshot(year, month)
    if not deleted:
        raise LookupError("Snapshot Net Worth untuk bulan tersebut tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_net_worth_snapshot")
    return sanitize_payload(
        {
            "deleted": True,
            "message": f"Snapshot {format_month_year(year, month)} berhasil dihapus.",
        }
    )


@router.put("/checkup-assumptions")
def save_checkup_assumptions(
    body: CheckupAssumptionsSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    saved = service.save_checkup_assumptions(
        emergency_fund_override=parse_optional_rupiah_input(
            body.emergency_fund_override, "Override Dana Darurat"
        ),
        monthly_income_override=parse_optional_rupiah_input(
            body.monthly_income_override, "Override Pendapatan Bulanan"
        ),
        monthly_saving_override=parse_optional_rupiah_input(
            body.monthly_saving_override, "Override Setoran Investasi & Tabungan"
        ),
        monthly_expense_override=parse_optional_rupiah_input(
            body.monthly_expense_override, "Override Biaya Hidup Bulanan"
        ),
    )
    trigger_sheets_sync_after_write(service, reason="save_checkup_assumptions")
    return sanitize_payload(
        {
            "assumptions": saved,
            "message": "Asumsi Financial Checkup berhasil diperbarui.",
        }
    )
