"""Router REST API untuk Visual Budget Planner (Sumber Akun + Alokasi Kategori + Preset)."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query

from config.settings import ACCOUNT_TYPE_LABELS
from services.budget_service import BudgetControlService, _KEEP_EXISTING
from utils.date_utils import get_today_wib, resolve_elapsed_days
from utils.formatting import (
    format_month_year,
    format_period_range_full,
    format_period_range_short,
    format_rupiah,
    format_signed_rupiah,
    sum_money,
    to_money_number,
)
from web.deps import (
    get_service,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_payload,
    serialize_locked_pocket,
    serialize_period,
    serialize_projection,
    trigger_sheets_sync_after_write,
)
from web.schemas import BudgetPlannerSaveRequest, StartNewPeriodRequest

router = APIRouter(prefix="/api", tags=["budget-planner"])


def _serialize_planner_payload(
    service: BudgetControlService,
    state: dict[str, Any],
    ref_date: date,
) -> dict[str, Any]:
    period = state["period"]
    period_exists = bool(state["period_exists"])
    year = int(state["year"])
    month = int(state["month"])

    funding_sources = []
    for src in state["funding_sources"]:
        curr_b = to_money_number(src["current_balance"])
        locked_a = to_money_number(src.get("locked_amount", 0))
        free_b = to_money_number(src.get("available_free_balance", curr_b))
        drawn_a = to_money_number(src["drawn_amount"])
        rem_b = to_money_number(src["remaining_safe_balance"])
        funding_sources.append(
            {
                **src,
                "current_balance": curr_b,
                "locked_amount": locked_a,
                "available_free_balance": free_b,
                "drawn_amount": drawn_a,
                "remaining_safe_balance": rem_b,
                "account_type_label": ACCOUNT_TYPE_LABELS.get(src["account_type"], src["account_type"]),
                "current_balance_formatted": format_rupiah(curr_b),
                "locked_amount_formatted": format_rupiah(locked_a),
                "available_free_balance_formatted": format_rupiah(free_b),
                "drawn_amount_formatted": format_rupiah(drawn_a),
                "remaining_safe_balance_formatted": format_rupiah(rem_b),
            }
        )

    category_allocations = []
    for row in state["category_allocations"]:
        alloc_amt = to_money_number(row["allocated_amount"])
        daily_amt = to_money_number(row["daily_amount"])
        spent_amt = to_money_number(row["spent_amount"])
        op_spent_amt = to_money_number(row.get("operational_spent_amount", spent_amt))
        lp_spent_amt = to_money_number(row.get("locked_pocket_spent_amount", 0))
        rem_amt = to_money_number(row["remaining_amount"])
        used_pct = round((float(spent_amt) / float(alloc_amt)) * 100.0, 1) if alloc_amt > 0 else 0.0
        cat_scope = "special" if row.get("budget_scope") == "special" else "daily"
        category_allocations.append(
            {
                **row,
                "budget_scope": cat_scope,
                "budget_scope_label": row.get("budget_scope_label") or ("Budget Khusus" if cat_scope == "special" else "Harian"),
                "allocated_amount": alloc_amt,
                "daily_amount": daily_amt,
                "spent_amount": spent_amt,
                "operational_spent_amount": op_spent_amt,
                "locked_pocket_spent_amount": lp_spent_amt,
                "remaining_amount": rem_amt,
                "allocated_amount_formatted": format_rupiah(alloc_amt),
                "daily_amount_formatted": format_rupiah(daily_amt),
                "spent_amount_formatted": format_rupiah(spent_amt),
                "operational_spent_amount_formatted": format_rupiah(op_spent_amt),
                "locked_pocket_spent_amount_formatted": format_rupiah(lp_spent_amt),
                "remaining_amount_formatted": format_signed_rupiah(rem_amt),
                "used_pct": used_pct,
                "is_over": alloc_amt > 0 and spent_amt > alloc_amt,
            }
        )

    projection = service.get_projection_insights(year, month, as_of_date=ref_date)
    cash_layers = service.get_cash_three_layers_summary(year, month, ref_date)
    total_from_accounts = sum_money(s["drawn_amount"] for s in funding_sources)
    locked_total = to_money_number(state.get("locked_pocket_total", 0))
    free_after = to_money_number(state.get("free_after_operational_and_locked", 0))
    eff_start = state.get("effective_start_date")
    eff_end = state.get("effective_end_date")
    p_start = state.get("period_start") or eff_start
    p_end = state.get("period_end") or eff_end
    special_alloc_total = to_money_number(state.get("special_allocated_total", 0))
    special_spent_total = to_money_number(state.get("special_spent_total", 0))
    daily_pool_amount = to_money_number(state.get("daily_pool_amount", period.monthly_budget))
    period_label = (
        format_period_range_short(p_start, p_end)
        if p_start is not None and p_end is not None
        else format_month_year(year, month)
    )
    period_range_label = (
        state.get("period_range_label")
        or (
            format_period_range_full(p_start, p_end)
            if p_start is not None and p_end is not None
            else format_month_year(year, month)
        )
    )

    _, period_status = resolve_elapsed_days(
        year,
        month,
        ref_date,
        effective_start_date=p_start,
        effective_end_date=p_end,
    )
    can_close = period_exists and (period_status == "past") and (not bool(period.period_closed))
    can_reopen = period_exists and bool(period.period_closed)

    return sanitize_payload(
        {
            "year": year,
            "month": month,
            "month_label": period_label,
            "period_start": p_start.isoformat() if p_start else None,
            "period_end": p_end.isoformat() if p_end else None,
            "period_range_label": period_range_label,
            "is_cross_month": bool(state.get("is_cross_month", False)),
            "period_status": period_status,
            "can_close": can_close,
            "can_reopen": can_reopen,
            "days_in_month": int(state["days_in_month"]),
            "active_days_in_month": int(state.get("active_days_in_month", state["days_in_month"])),
            "effective_start_date": eff_start.isoformat() if eff_start else None,
            "effective_end_date": eff_end.isoformat() if eff_end else None,
            "period_exists": period_exists,
            "funding_mode": state["funding_mode"],
            "period": serialize_period(period, exists=period_exists),
            "funding_sources": funding_sources,
            "total_from_accounts": total_from_accounts,
            "total_from_accounts_formatted": format_rupiah(total_from_accounts),
            "locked_pockets": [serialize_locked_pocket(p) for p in state.get("locked_pockets", [])],
            "locked_pocket_total": locked_total,
            "locked_pocket_total_formatted": format_rupiah(locked_total),
            "free_after_operational_and_locked": free_after,
            "free_after_operational_and_locked_formatted": format_signed_rupiah(free_after),
            "special_allocated_total": special_alloc_total,
            "special_allocated_total_formatted": format_rupiah(special_alloc_total),
            "special_spent_total": special_spent_total,
            "special_spent_total_formatted": format_rupiah(special_spent_total),
            "daily_pool_amount": daily_pool_amount,
            "daily_pool_amount_formatted": format_rupiah(daily_pool_amount),
            "cash_three_layers": cash_layers,
            "category_allocations": category_allocations,
            "total_allocated_pct": int(state["total_allocated_pct"]),
            "presets": state["presets"],
            "projection": serialize_projection(projection, period_exists=period_exists),
        }
    )


@router.get("/budget-planner")
def get_budget_planner(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    state = service.get_budget_planner_state(y, m, as_of_date=ref_date)
    return _serialize_planner_payload(service, state, ref_date)


@router.post("/periods/start-new")
def start_new_period(
    body: StartNewPeriodRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    monthly_val = (
        parse_rupiah_input(body.monthly_budget, "Budget harian periode", allow_zero=False)
        if body.monthly_budget is not None and str(body.monthly_budget).strip() != ""
        else None
    )
    result = service.start_new_period(
        start_date=body.start_date,
        end_date=body.end_date,
        monthly_budget=monthly_val,
        copy_previous_plan=bool(body.copy_previous_plan),
    )
    trigger_sheets_sync_after_write(service, reason="start_new_period")
    msg = (
        f"Periode baru {result['range_label']} ({result['active_days']} hari aktif) berhasil dibuat."
    )
    if result.get("trimmed_previous_period"):
        tp = result["trimmed_previous_period"]
        msg += f" Periode sebelumnya otomatis disesuaikan berakhir pada {tp['end_date']}."
    return sanitize_payload(
        {
            "ok": True,
            "year": result["year"],
            "month": result["month"],
            "value": result["value"],
            "label": result["label"],
            "range_label": result["range_label"],
            "start_date": result["start_date"],
            "end_date": result["end_date"],
            "active_days": result["active_days"],
            "trimmed_previous_period": result["trimmed_previous_period"],
            "period": serialize_period(result["period"], exists=True),
            "message": msg,
        }
    )


@router.put("/budget-planner/{year}/{month}")
def save_budget_planner(
    year: int,
    month: int,
    body: BudgetPlannerSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    monthly_val = (
        parse_rupiah_input(body.monthly_budget, "Target budget bulanan", allow_zero=False)
        if body.monthly_budget is not None and str(body.monthly_budget).strip() != ""
        else None
    )
    daily_val = (
        parse_rupiah_input(body.default_daily_budget, "Budget harian dasar", allow_zero=True)
        if body.default_daily_budget is not None and str(body.default_daily_budget).strip() != ""
        else None
    )
    if daily_val == 0:
        daily_val = None

    max_reward_val = (
        parse_rupiah_input(body.maximum_reward, "Batas maksimum reward", allow_zero=True)
        if body.maximum_reward is not None and str(body.maximum_reward).strip() != ""
        else None
    )
    prot_buf_val = (
        parse_rupiah_input(body.protected_savings_buffer, "Dana tabungan dilindungi", allow_zero=True)
        if body.protected_savings_buffer is not None and str(body.protected_savings_buffer).strip() != ""
        else None
    )
    if body.update_rollover_cap:
        raw_cap = (
            parse_rupiah_input(body.max_daily_rollover_cap, "Batas atas rollover harian", allow_zero=True)
            if body.max_daily_rollover_cap is not None and str(body.max_daily_rollover_cap).strip() != ""
            else 0
        )
        rollover_cap_arg: Any = raw_cap if raw_cap > 0 else None
    else:
        rollover_cap_arg = _KEEP_EXISTING

    if body.update_effective_start_date or body.effective_start_date is not None:
        eff_start_arg: Any = (
            body.effective_start_date.strip()
            if body.effective_start_date is not None and str(body.effective_start_date).strip()
            else None
        )
    else:
        eff_start_arg = _KEEP_EXISTING

    if body.update_effective_end_date or body.effective_end_date is not None:
        eff_end_arg: Any = (
            body.effective_end_date.strip()
            if body.effective_end_date is not None and str(body.effective_end_date).strip()
            else None
        )
    else:
        eff_end_arg = _KEEP_EXISTING

    sources_payload = (
        [{"account_id": s.account_id, "percentage": s.percentage} for s in body.funding_sources]
        if body.funding_sources is not None
        else None
    )
    allocs_payload = (
        [
            {
                "category_id": a.category_id,
                "percentage": a.percentage,
                "allocated_amount": (
                    parse_rupiah_input(a.allocated_amount, "Nominal alokasi kategori", allow_zero=True)
                    if a.allocated_amount is not None and str(a.allocated_amount).strip() != ""
                    else None
                ),
            }
            for a in body.category_allocations
        ]
        if body.category_allocations is not None
        else None
    )

    state = service.save_budget_planner(
        year=year,
        month=month,
        funding_mode=body.funding_mode,
        monthly_budget=monthly_val,
        default_daily_budget=daily_val,
        funding_sources=sources_payload,
        category_allocations=allocs_payload,
        savings_percentage=body.savings_percentage,
        reward_percentage=body.reward_percentage,
        next_month_buffer_percentage=body.next_month_buffer_percentage,
        maximum_reward=max_reward_val,
        rollover_release_percentage=body.rollover_release_percentage,
        max_daily_rollover_cap=rollover_cap_arg,
        protected_savings_buffer=prot_buf_val,
        effective_start_date=eff_start_arg,
        effective_end_date=eff_end_arg,
    )
    trigger_sheets_sync_after_write(service, reason="save_budget_planner")
    payload = _serialize_planner_payload(service, state, get_today_wib())
    payload["message"] = (
        f"Rencana budget {format_month_year(year, month)} berhasil disimpan "
        f"({payload['period']['monthly_budget_formatted']}/bulan)."
    )
    return sanitize_payload(payload)
