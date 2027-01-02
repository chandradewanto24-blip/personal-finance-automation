"""Router REST API untuk Mode Kekayaan & Financial Checkup (Net Worth, Progress, 6 Rasio)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.date_utils import get_today_wib
from utils.formatting import format_month_year, format_rupiah, format_signed_rupiah, to_money_number
from web.deps import (
    get_service,
    parse_iso_date,
    parse_optional_rupiah_input,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_account,
    serialize_financial_checkup,
    serialize_financial_goal,
    serialize_goal_contribution,
    serialize_locked_pocket,
    serialize_net_worth_snapshot,
    serialize_reimbursement,
    serialize_wealth_asset,
    serialize_wealth_asset_movement,
    serialize_wealth_custom_category,
    serialize_wealth_liability,
    serialize_wealth_liability_payment,
    trigger_sheets_sync_after_write,
)
from web.schemas import (
    CheckupAssumptionsSaveRequest,
    FinancialGoalContributeRequest,
    FinancialGoalSaveRequest,
    NetWorthSnapshotCaptureRequest,
    NetWorthSnapshotSaveRequest,
    WealthAssetMovementRequest,
    WealthAssetRevalueRequest,
    WealthAssetSaveRequest,
    WealthCustomCategorySaveRequest,
    WealthLiabilityPaymentRequest,
    WealthLiabilitySaveRequest,
    WealthSettingsSaveRequest,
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
    pre_accounts = service.list_accounts(active_only=True)
    if any(a.interest_enabled or a.admin_fee_enabled for a in pre_accounts):
        auto_res = service.run_account_automation(as_of_date=ref_date)
        if auto_res.get("interest_created", 0) > 0 or auto_res.get("admin_fee_created", 0) > 0:
            trigger_sheets_sync_after_write(service, as_of_date=ref_date, reason="account_automation")
    overview = service.get_wealth_overview(y, m, as_of_date=ref_date)

    nw = overview["net_worth"]
    asset_comp = overview["asset_composition"]
    wallet_cash = to_money_number(nw["wallet_cash_balance"])
    receivable_talangan = to_money_number(nw["active_receivables"])
    payable_talangan = to_money_number(nw["active_payables"])
    monthly_debt_inst = to_money_number(nw["monthly_installments_total"])
    nw_payload = {
        **nw,
        "wallet_cash": wallet_cash,
        "wallet_cash_formatted": format_rupiah(wallet_cash),
        "receivable_talangan": receivable_talangan,
        "receivable_talangan_formatted": format_rupiah(receivable_talangan),
        "cash_assets_formatted": format_rupiah(nw["cash_assets"]),
        "investment_assets_formatted": format_rupiah(nw["investment_assets"]),
        "fixed_assets_formatted": format_rupiah(nw["fixed_assets"]),
        "total_assets_formatted": format_rupiah(nw["total_assets"]),
        "payable_talangan": payable_talangan,
        "payable_talangan_formatted": format_rupiah(payable_talangan),
        "manual_short_term_liabilities_formatted": format_rupiah(nw["manual_short_term_liabilities"]),
        "short_term_liabilities_formatted": format_rupiah(nw["short_term_liabilities"]),
        "long_term_liabilities_formatted": format_rupiah(nw["long_term_liabilities"]),
        "total_liabilities_formatted": format_rupiah(nw["total_liabilities"]),
        "monthly_debt_installment": monthly_debt_inst,
        "monthly_debt_installment_formatted": format_rupiah(monthly_debt_inst),
        "net_worth_formatted": format_rupiah(nw["net_worth"]),
        "cash_share_pct": asset_comp["cash_pct"],
        "investment_share_pct": asset_comp["investment_pct"],
        "fixed_share_pct": asset_comp["fixed_pct"],
    }

    snapshots_series = []
    for row in overview["snapshots"]:
        delta_amt = row.get("delta_amount")
        growth_pct = row.get("growth_pct")
        snapshots_series.append(
            {
                **row,
                "label": format_month_year(int(row["year"]), int(row["month"])),
                "cash_assets_formatted": format_rupiah(row["cash_assets"]),
                "investment_assets_formatted": format_rupiah(row["investment_assets"]),
                "fixed_assets_formatted": format_rupiah(row["fixed_assets"]),
                "total_assets_formatted": format_rupiah(row["total_assets"]),
                "short_term_liabilities_formatted": format_rupiah(row["short_term_liabilities"]),
                "long_term_liabilities_formatted": format_rupiah(row["long_term_liabilities"]),
                "total_liabilities_formatted": format_rupiah(row["total_liabilities"]),
                "net_worth_formatted": format_rupiah(row["net_worth"]),
                "mom_delta": delta_amt,
                "mom_delta_formatted": format_signed_rupiah(delta_amt) if delta_amt is not None else "-",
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
            "asset_composition": asset_comp,
            "cash_flow": overview["cash_flow"],
            "goals": overview["goals"],
            "cash_accounts": [serialize_account(a) for a in cash_accounts],
            "open_receivables": [serialize_reimbursement(r) for r in overview["open_receivables"]],
            "open_payables": [serialize_reimbursement(r) for r in overview["open_payables"]],
            "open_payable_people": overview["open_payable_people"],
            "open_receivable_people": overview["open_receivable_people"],
            "assets": [serialize_wealth_asset(a) for a in overview["assets"]],
            "liquid_assets": [
                serialize_wealth_asset(a) for a in overview["assets"] if a.asset_group == "liquid"
            ],
            "investment_assets": [
                serialize_wealth_asset(a) for a in overview["assets"] if a.asset_group == "investment"
            ],
            "fixed_assets": [
                serialize_wealth_asset(a) for a in overview["assets"] if a.asset_group == "fixed"
            ],
            "custom_categories": [
                serialize_wealth_custom_category(c) for c in overview["custom_categories"]
            ],
            "asset_movements": [
                serialize_wealth_asset_movement(m) for m in overview["asset_movements"]
            ],
            "goal_contributions": [
                serialize_goal_contribution(c) for c in overview["goal_contributions"]
            ],
            "liability_payments": [
                serialize_wealth_liability_payment(p) for p in overview["liability_payments"]
            ],
            "locked_pockets": [
                serialize_locked_pocket(p) for p in overview["locked_pockets"]
            ],
            "integration_settings": overview["integration_settings"],
            "receivables_summary": {
                **overview["receivables_summary"],
                "total": to_money_number(overview["receivables_summary"]["total"]),
                "total_formatted": format_rupiah(overview["receivables_summary"]["total"]),
            },
            "payables_summary": {
                **overview["payables_summary"],
                "total": to_money_number(overview["payables_summary"]["total"]),
                "total_formatted": format_rupiah(overview["payables_summary"]["total"]),
            },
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
            "auto_values": overview["auto_values"],
            "daily_sync": overview["daily_sync"],
        }
    )


@router.post("/assets")
def create_wealth_asset(
    body: WealthAssetSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    curr_val = parse_rupiah_input(body.current_value, "Nilai aset saat ini", allow_zero=True)
    acq_val = parse_rupiah_input(body.acquisition_value, "Nilai perolehan", allow_zero=True)
    upd_dt = parse_iso_date(body.updated_date, fallback=get_today_wib(), field_name="Tanggal pembaruan")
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
    upd_dt = parse_iso_date(body.updated_date, fallback=get_today_wib(), field_name="Tanggal pembaruan")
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
        else get_today_wib()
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


@router.post("/goals")
def create_financial_goal(
    body: FinancialGoalSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    target_val = parse_rupiah_input(body.target_amount, "Target nominal", allow_zero=False)
    current_val = parse_rupiah_input(body.current_amount, "Nominal terkumpul", allow_zero=True)
    monthly_val = parse_rupiah_input(
        body.monthly_contribution, "Target setoran bulanan", allow_zero=True
    )
    target_dt = (
        parse_iso_date(body.target_date, field_name="Tanggal target")
        if body.target_date and str(body.target_date).strip()
        else None
    )
    created = service.create_financial_goal(
        name=body.name,
        category=body.category,
        target_amount=target_val,
        current_amount=current_val,
        monthly_contribution=monthly_val,
        target_date=target_dt,
        notes=body.notes,
        linked_account_id=body.linked_account_id,
        linked_pocket_id=body.linked_pocket_id,
        linked_asset_id=body.linked_asset_id,
    )
    trigger_sheets_sync_after_write(service, reason="save_financial_goal")
    return sanitize_payload(
        {
            "goal": serialize_financial_goal(created),
            "message": f"Target finansial '{created.name}' ({format_rupiah(created.target_amount)}) berhasil ditambahkan.",
        }
    )


@router.put("/goals/{goal_id}")
def update_financial_goal(
    goal_id: int,
    body: FinancialGoalSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    target_val = parse_rupiah_input(body.target_amount, "Target nominal", allow_zero=False)
    current_val = parse_rupiah_input(body.current_amount, "Nominal terkumpul", allow_zero=True)
    monthly_val = parse_rupiah_input(
        body.monthly_contribution, "Target setoran bulanan", allow_zero=True
    )
    target_dt = (
        parse_iso_date(body.target_date, field_name="Tanggal target")
        if body.target_date and str(body.target_date).strip()
        else None
    )
    updated = service.update_financial_goal(
        goal_id,
        name=body.name,
        category=body.category,
        target_amount=target_val,
        current_amount=current_val,
        monthly_contribution=monthly_val,
        target_date=target_dt,
        notes=body.notes,
        linked_account_id=body.linked_account_id,
        linked_pocket_id=body.linked_pocket_id,
        linked_asset_id=body.linked_asset_id,
    )
    trigger_sheets_sync_after_write(service, reason="save_financial_goal")
    return sanitize_payload(
        {
            "goal": serialize_financial_goal(updated),
            "message": f"Target finansial '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/goals/{goal_id}")
def delete_financial_goal(
    goal_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_financial_goal(goal_id)
    if not deleted:
        raise LookupError("Target finansial tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_financial_goal")
    return sanitize_payload({"deleted": True, "message": "Target finansial berhasil dihapus."})


@router.put("/settings")
def save_wealth_settings(
    body: WealthSettingsSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    saved = service.save_wealth_integration_settings(
        include_receivables=bool(body.include_receivables),
        include_payables=bool(body.include_payables),
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_settings")
    return sanitize_payload(
        {
            "integration_settings": saved,
            "message": "Pengaturan integrasi Utang & Piutang di Mode Kekayaan berhasil disimpan.",
        }
    )


@router.get("/categories")
def list_wealth_custom_categories(
    entity_type: str | None = None,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    cats = service.list_wealth_custom_categories(entity_type=entity_type)
    return sanitize_payload(
        {"categories": [serialize_wealth_custom_category(c) for c in cats]}
    )


@router.post("/categories", status_code=201)
def create_wealth_custom_category(
    body: WealthCustomCategorySaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    created = service.create_wealth_custom_category(
        entity_type=body.entity_type,
        name=body.name,
        parent_group=body.parent_group,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_custom_category")
    return sanitize_payload(
        {
            "category": serialize_wealth_custom_category(created),
            "message": f"Kategori custom '{created.name}' berhasil ditambahkan.",
        }
    )


@router.put("/categories/{category_id}")
def update_wealth_custom_category(
    category_id: int,
    body: WealthCustomCategorySaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    updated = service.update_wealth_custom_category(
        category_id,
        name=body.name,
        parent_group=body.parent_group,
        entity_type=body.entity_type,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_custom_category")
    return sanitize_payload(
        {
            "category": serialize_wealth_custom_category(updated),
            "message": f"Kategori custom '{updated.name}' berhasil diperbarui.",
        }
    )


@router.delete("/categories/{category_id}")
def delete_wealth_custom_category(
    category_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    deleted = service.delete_wealth_custom_category(category_id)
    if not deleted:
        raise LookupError("Kategori custom Mode Kekayaan tidak ditemukan.")
    trigger_sheets_sync_after_write(service, reason="delete_wealth_custom_category")
    return sanitize_payload(
        {"deleted": True, "message": "Kategori custom berhasil dihapus."}
    )


@router.get("/assets/{asset_id}/movements")
def list_wealth_asset_movements(
    asset_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    movements = service.list_wealth_asset_movements(asset_id=asset_id)
    return sanitize_payload(
        {"movements": [serialize_wealth_asset_movement(m) for m in movements]}
    )


@router.post("/assets/{asset_id}/topup", status_code=201)
def topup_wealth_asset(
    asset_id: int,
    body: WealthAssetMovementRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amt = parse_rupiah_input(body.amount, "Nominal top up aset", allow_zero=False)
    move_dt = parse_iso_date(
        body.movement_date, fallback=get_today_wib(), field_name="Tanggal top up aset"
    )
    result = service.topup_wealth_asset(
        asset_id,
        amount=amt,
        movement_date=move_dt,
        account_id=body.account_id,
        notes=body.notes,
    )
    reason = "asset_movement" if body.account_id is not None else "save_wealth_asset"
    trigger_sheets_sync_after_write(service, reason=reason)
    return sanitize_payload(
        {
            "asset": serialize_wealth_asset(result["asset"]),
            "movement": serialize_wealth_asset_movement(result["movement"]),
            "message": f"Top up aset '{result['asset'].name}' sebesar {format_rupiah(amt)} berhasil dicatat.",
        }
    )


@router.post("/assets/{asset_id}/withdraw", status_code=201)
def withdraw_wealth_asset(
    asset_id: int,
    body: WealthAssetMovementRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amt = parse_rupiah_input(body.amount, "Nominal penarikan aset", allow_zero=False)
    move_dt = parse_iso_date(
        body.movement_date, fallback=get_today_wib(), field_name="Tanggal penarikan aset"
    )
    result = service.withdraw_wealth_asset(
        asset_id,
        amount=amt,
        movement_date=move_dt,
        account_id=body.account_id,
        notes=body.notes,
    )
    reason = "asset_movement" if body.account_id is not None else "save_wealth_asset"
    trigger_sheets_sync_after_write(service, reason=reason)
    return sanitize_payload(
        {
            "asset": serialize_wealth_asset(result["asset"]),
            "movement": serialize_wealth_asset_movement(result["movement"]),
            "message": f"Penarikan aset '{result['asset'].name}' sebesar {format_rupiah(amt)} berhasil dicatat.",
        }
    )


@router.post("/assets/{asset_id}/revalue", status_code=201)
def revalue_wealth_asset(
    asset_id: int,
    body: WealthAssetRevalueRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    new_val = parse_rupiah_input(body.new_value, "Nilai pasar terbaru", allow_zero=True)
    move_dt = parse_iso_date(
        body.movement_date, fallback=get_today_wib(), field_name="Tanggal update nilai pasar"
    )
    result = service.revalue_wealth_asset(
        asset_id,
        new_value=new_val,
        movement_date=move_dt,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_wealth_asset")
    return sanitize_payload(
        {
            "asset": serialize_wealth_asset(result["asset"]),
            "movement": serialize_wealth_asset_movement(result["movement"]),
            "message": f"Nilai pasar '{result['asset'].name}' diperbarui menjadi {format_rupiah(new_val)}.",
        }
    )


@router.get("/goals/{goal_id}/contributions")
def list_financial_goal_contributions(
    goal_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    contribs = service.list_goal_contributions(goal_id=goal_id)
    return sanitize_payload(
        {"contributions": [serialize_goal_contribution(c) for c in contribs]}
    )


@router.post("/goals/{goal_id}/contribute", status_code=201)
def contribute_financial_goal(
    goal_id: int,
    body: FinancialGoalContributeRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amt = parse_rupiah_input(body.amount, "Nominal tambah dana target", allow_zero=False)
    contrib_dt = parse_iso_date(
        body.contribution_date, fallback=get_today_wib(), field_name="Tanggal setoran target"
    )
    result = service.contribute_financial_goal(
        goal_id,
        amount=amt,
        contribution_date=contrib_dt,
        account_id=body.account_id,
        notes=body.notes,
    )
    reason = "contribute_financial_goal" if body.account_id is not None else "save_financial_goal"
    trigger_sheets_sync_after_write(service, reason=reason)
    goal_obj = result.get("goal")
    return sanitize_payload(
        {
            "goal": serialize_financial_goal(goal_obj) if goal_obj is not None else None,
            "contribution": serialize_goal_contribution(result["contribution"]),
            "message": f"Dana sebesar {format_rupiah(amt)} berhasil ditambahkan ke target.",
        }
    )


@router.delete("/asset-movements/{movement_id}")
def delete_wealth_asset_movement(
    movement_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    mv = service.delete_wealth_asset_movement(movement_id)
    trigger_sheets_sync_after_write(service, reason="delete_asset_movement")
    return sanitize_payload(
        {
            "deleted": True,
            "movement_id": mv.id,
            "message": "Riwayat mutasi aset dihapus dan nilai aset serta saldo dompet dipulihkan.",
        }
    )


@router.delete("/goal-contributions/{contribution_id}")
def delete_goal_contribution(
    contribution_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    contrib = service.delete_goal_contribution(contribution_id)
    trigger_sheets_sync_after_write(service, reason="delete_goal_contribution")
    return sanitize_payload(
        {
            "deleted": True,
            "contribution_id": contrib.id,
            "message": "Riwayat setoran target dihapus dan saldo target serta dompet dikembalikan.",
        }
    )


@router.post("/liabilities/{liability_id}/pay", status_code=201)
def pay_wealth_liability(
    liability_id: int,
    body: WealthLiabilityPaymentRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    amt = parse_rupiah_input(body.amount, "Nominal pembayaran utang", allow_zero=False)
    pay_dt = parse_iso_date(
        body.payment_date, fallback=get_today_wib(), field_name="Tanggal pembayaran utang"
    )
    result = service.pay_wealth_liability(
        liability_id,
        amount=amt,
        payment_date=pay_dt,
        account_id=body.account_id,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="wealth_liability_payment")
    return sanitize_payload(
        {
            "liability": serialize_wealth_liability(result["liability"]),
            "payment": serialize_wealth_liability_payment(result["payment"]),
            "message": f"Pembayaran utang sebesar {format_rupiah(amt)} berhasil dicatat.",
        }
    )


@router.delete("/liability-payments/{payment_id}")
def delete_wealth_liability_payment(
    payment_id: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    payment = service.delete_wealth_liability_payment(payment_id)
    trigger_sheets_sync_after_write(service, reason="delete_wealth_liability_payment")
    return sanitize_payload(
        {
            "deleted": True,
            "payment_id": payment.id,
            "message": "Riwayat pembayaran utang dihapus dan sisa utang serta saldo dompet dikembalikan.",
        }
    )

