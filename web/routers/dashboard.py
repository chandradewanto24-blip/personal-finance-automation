"""Router REST API untuk Metadata Global, Dashboard, Analitik & Reward."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query

from services.budget_service import BudgetControlService
from utils.budget_calendar import (
    classify_calendar_day_status,
    format_rupiah_short,
    format_signed_compact,
)
from utils.date_utils import (
    get_month_date_range,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_period_date_range,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_pacing_index,
    format_percentage,
    format_period_range_full,
    format_period_range_short,
    format_rupiah,
    format_signed_rupiah,
    round_rupiah_half_up,
    to_money_decimal,
    to_money_number,
)
from web.deps import (
    attach_account_cash_breakdown,
    build_meta_payload,
    get_service,
    parse_iso_date,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_account,
    serialize_category,
    serialize_income,
    serialize_kpi,
    serialize_ledger_summary,
    serialize_locked_pocket,
    serialize_period,
    serialize_projection,
    serialize_recurring_status_item,
    serialize_transaction,
    trigger_sheets_sync_after_write,
)
from web.schemas import ClosePeriodRequest, DisburseRequest, DismissDataCheckHintRequest

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/meta")
def get_meta(
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    ref_date = parse_iso_date(as_of_date, fallback=None, field_name="Tanggal acuan") if as_of_date else None
    return build_meta_payload(service, as_of_date=ref_date)


@router.get("/dashboard")
def get_dashboard(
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
    saved_period = service.get_budget_period(y, m)
    period_exists = saved_period is not None
    all_periods = service.list_budget_periods()
    all_accounts = service.list_accounts(active_only=True)
    locked_pockets = service.list_locked_pockets(active_only=True)

    snapshot = service.get_dashboard_snapshot(y, m, as_of_date=ref_date)
    ms = snapshot.monthly_summary
    fc = snapshot.forecast
    rw = snapshot.reward_evaluation
    bp = snapshot.budget_period
    focus = snapshot.focus_day

    is_trial_zero = not period_exists and len(all_periods) == 0

    # Hero Sisa Jatah Hari Ini
    if not period_exists:
        hero_remaining = 0
        hero_available = 0
        hero_base = 0
        hero_rollover = 0
        hero_actual = to_money_number(focus.actual_today) if focus else 0
        hero_reward = to_money_number(focus.reward_spending_today) if focus else 0
        hero_tone = "neutral"
        hero_status = "Target Budget Belum Diatur"
        hero_subtitle = (
            f"Atur target budget {format_month_year(y, m)} agar jatah harian dan rollover dihitung otomatis."
        )
        hero_guardrail = None
    elif focus is not None:
        hero_available = to_money_number(focus.effective_available_today)
        hero_actual = to_money_number(focus.actual_today)
        hero_reward = to_money_number(focus.reward_spending_today)
        hero_base = to_money_number(focus.daily_base_budget)
        hero_rollover = to_money_number(focus.usable_opening_rollover)
        hero_remaining = to_money_number(
            to_money_decimal(hero_available) - to_money_decimal(hero_actual)
        )
        if getattr(focus, "is_before_cutoff", False):
            hero_tone = "neutral"
            hero_status = "Sebelum Mulai / Di-cutoff"
            eff_lbl = format_indonesian_date(bp.effective_start_date) if bp.effective_start_date else "-"
            hero_subtitle = f"Periode efektif dimulai {eff_lbl}."
        elif getattr(focus, "is_after_cutoff", False):
            hero_tone = "neutral"
            hero_status = "Setelah Selesai / Di-cutoff"
            eff_end_lbl = format_indonesian_date(bp.effective_end_date) if bp.effective_end_date else "-"
            hero_subtitle = f"Periode efektif berakhir pada {eff_end_lbl}."
        elif not focus.is_elapsed:
            hero_tone = "neutral"
            hero_status = "Belum Dimulai"
            hero_subtitle = f"Budget dasar harian {format_rupiah(hero_base)} siap dipakai mulai periode berjalan."
        elif hero_remaining < 0:
            hero_tone = "red"
            hero_status = "Lewat Jatah Hari Ini"
            hero_subtitle = (
                f"Terpakai {format_rupiah(hero_actual)} dari jatah {format_rupiah(hero_available)} "
                f"(dasar {format_rupiah(hero_base)} {format_signed_rupiah(hero_rollover)} rollover kemarin)."
            )
        elif hero_available > 0 and to_money_decimal(hero_actual) * 100 >= to_money_decimal(hero_available) * 85:
            hero_tone = "yellow"
            hero_status = "Hampir Habis"
            hero_subtitle = (
                f"Terpakai {format_rupiah(hero_actual)} dari jatah {format_rupiah(hero_available)}."
            )
        else:
            hero_tone = "green"
            hero_status = "Masih Aman"
            hero_subtitle = (
                f"Terpakai {format_rupiah(hero_actual)} dari jatah {format_rupiah(hero_available)} "
                f"(dasar {format_rupiah(hero_base)} {format_signed_rupiah(hero_rollover)} rollover kemarin)."
            )
        hero_guardrail = sanitize_copy(focus.guardrail_message) if focus.guardrail_message else None
    else:
        hero_remaining = 0
        hero_available = 0
        hero_base = 0
        hero_rollover = 0
        hero_actual = 0
        hero_reward = 0
        hero_tone = "neutral"
        hero_status = "Belum Tersedia"
        hero_subtitle = ""
        hero_guardrail = None

    # Ringkasan bulanan (tampilkan Rp0 pada target & sisa bila bulan belum diatur)
    monthly_budget_display = to_money_number(ms.monthly_budget) if period_exists else 0
    remaining_budget_display = to_money_number(ms.remaining_budget) if period_exists else 0
    util_pct_display = float(ms.budget_utilization_pct) if period_exists else 0.0
    default_daily_display = to_money_number(ms.default_daily_budget) if period_exists else 0

    locked_exp_v = to_money_number(getattr(ms, "locked_pocket_expense", 0))
    eff_start_dt = getattr(bp, "effective_start_date", None)
    eff_end_dt = getattr(bp, "effective_end_date", None)
    p_start_dt, p_end_dt = resolve_period_date_range(ms.year, ms.month, eff_start_dt, eff_end_dt)
    m_start_dt, m_end_dt = get_month_date_range(ms.year, ms.month)
    is_cross_month = p_start_dt < m_start_dt or p_end_dt > m_end_dt
    active_days_val = int(getattr(ms, "active_days_in_month", 0) or ms.total_days_in_month)
    monthly_summary_payload = {
        "year": ms.year,
        "month": ms.month,
        "month_label": format_period_range_short(p_start_dt, p_end_dt),
        "period_start": p_start_dt.isoformat(),
        "period_end": p_end_dt.isoformat(),
        "period_range_label": format_period_range_full(p_start_dt, p_end_dt),
        "is_cross_month": is_cross_month,
        "period_status": ms.period_status,
        "effective_start_date": eff_start_dt.isoformat() if eff_start_dt else None,
        "effective_start_date_label": format_indonesian_date(eff_start_dt) if eff_start_dt else "",
        "effective_end_date": eff_end_dt.isoformat() if eff_end_dt else None,
        "effective_end_date_label": format_indonesian_date(eff_end_dt) if eff_end_dt else "",
        "active_days_in_month": active_days_val,
        "monthly_budget": monthly_budget_display,
        "monthly_budget_formatted": format_rupiah(monthly_budget_display),
        "default_daily_budget": default_daily_display,
        "default_daily_budget_formatted": format_rupiah(default_daily_display),
        "core_budget_expense": to_money_number(ms.core_budget_expense),
        "core_budget_expense_formatted": format_rupiah(ms.core_budget_expense),
        "reward_expense": to_money_number(ms.reward_expense),
        "reward_expense_formatted": format_rupiah(ms.reward_expense),
        "locked_pocket_expense": locked_exp_v,
        "locked_pocket_expense_formatted": format_rupiah(locked_exp_v),
        "total_cash_outflow": to_money_number(ms.total_cash_outflow),
        "total_cash_outflow_formatted": format_rupiah(ms.total_cash_outflow),
        "total_cash_inflow": to_money_number(ms.total_cash_inflow),
        "total_cash_inflow_formatted": format_rupiah(ms.total_cash_inflow),
        "net_cash_flow": to_money_number(ms.net_cash_flow),
        "net_cash_flow_formatted": format_signed_rupiah(ms.net_cash_flow),
        "remaining_budget": remaining_budget_display,
        "remaining_budget_formatted": format_rupiah(remaining_budget_display),
        "budget_utilization_pct": util_pct_display,
        "budget_utilization_formatted": format_percentage(util_pct_display),
        "total_days_in_month": int(ms.total_days_in_month),
        "elapsed_days": int(ms.elapsed_days),
        "remaining_days": int(ms.remaining_days),
        "time_elapsed_pct": float(ms.time_elapsed_pct),
        "time_elapsed_formatted": format_percentage(ms.time_elapsed_pct),
        "pacing_index": ms.pacing_index if period_exists else None,
        "pacing_index_formatted": format_pacing_index(ms.pacing_index) if period_exists else "Belum Diatur",
        "pacing_status_label": sanitize_copy(ms.pacing_status_label) if period_exists else "Belum Diatur",
        "pacing_status_tone": ms.pacing_status_tone if period_exists else "neutral",
        "average_daily_spending": to_money_number(ms.average_daily_spending),
        "average_daily_spending_formatted": format_rupiah(ms.average_daily_spending),
        "required_daily_spending_limit": (
            to_money_number(ms.required_daily_spending_limit)
            if (period_exists and ms.required_daily_spending_limit is not None)
            else None
        ),
        "required_daily_spending_limit_formatted": (
            format_rupiah(ms.required_daily_spending_limit)
            if (period_exists and ms.required_daily_spending_limit is not None)
            else "Belum Tersedia"
        ),
        "accumulated_rollover": to_money_number(ms.accumulated_rollover) if period_exists else 0,
        "accumulated_rollover_formatted": (
            format_signed_rupiah(ms.accumulated_rollover) if period_exists else format_rupiah(0)
        ),
        "adherent_days_count": int(ms.adherent_days_count) if period_exists else 0,
        "daily_adherence_pct": ms.daily_adherence_pct if period_exists else None,
        "daily_adherence_formatted": (
            format_percentage(ms.daily_adherence_pct) if period_exists else "Belum Diatur"
        ),
        "daily_adherence_status_label": (
            sanitize_copy(ms.daily_adherence_status_label) if period_exists else "Belum Diatur"
        ),
        "daily_adherence_status_tone": ms.daily_adherence_status_tone if period_exists else "neutral",
        "weekly_adherence_pct": ms.weekly_adherence_pct if period_exists else None,
        "weekly_adherence_formatted": (
            format_percentage(ms.weekly_adherence_pct) if period_exists else "Belum Diatur"
        ),
        "weekly_adherence_status_label": (
            sanitize_copy(ms.weekly_adherence_status_label) if period_exists else "Belum Diatur"
        ),
        "weekly_adherence_status_tone": ms.weekly_adherence_status_tone if period_exists else "neutral",
        "active_transaction_count": int(ms.active_transaction_count),
    }

    # Data 3 grafik + tabel harian & mingguan
    daily_rows = []
    for d in snapshot.daily_summaries:
        st_lbl, st_code = classify_calendar_day_status(d)
        base_v = to_money_number(d.daily_base_budget) if period_exists else 0
        open_roll_v = to_money_number(d.usable_opening_rollover) if period_exists else 0
        eff_v = to_money_number(d.effective_available_today) if period_exists else 0
        act_v = to_money_number(d.actual_today)
        rew_v = to_money_number(d.reward_spending_today)
        locked_v = to_money_number(getattr(d, "locked_pocket_spending_today", 0))
        close_roll_v = to_money_number(d.closing_rollover) if period_exists else 0
        daily_rows.append(
            {
                "date": d.target_date.isoformat(),
                "day": d.target_date.day,
                "date_label": format_indonesian_date(d.target_date),
                "is_elapsed": bool(d.is_elapsed),
                "is_before_cutoff": bool(getattr(d, "is_before_cutoff", False)),
                "is_after_cutoff": bool(getattr(d, "is_after_cutoff", False)),
                "status_label": "Belum Diatur" if not period_exists else st_lbl,
                "status_code": "future" if not period_exists else st_code,
                "status_tone": "neutral" if not period_exists else d.status_tone,
                "daily_base_budget": base_v,
                "daily_base_formatted": format_rupiah(base_v),
                "usable_opening_rollover": open_roll_v,
                "usable_opening_formatted": (
                    format_signed_rupiah(open_roll_v) if period_exists else format_rupiah(0)
                ),
                "effective_available_today": eff_v,
                "effective_available_formatted": format_rupiah(eff_v),
                "actual_today": act_v,
                "actual_formatted": format_rupiah(act_v),
                "actual_short": format_rupiah_short(act_v),
                "reward_spending_today": rew_v,
                "reward_formatted": format_rupiah(rew_v),
                "locked_pocket_spending_today": locked_v,
                "locked_pocket_formatted": format_rupiah(locked_v),
                "total_cash_outflow_today": to_money_number(d.total_cash_outflow_today),
                "closing_rollover": close_roll_v,
                "closing_rollover_formatted": (
                    format_signed_compact(close_roll_v) if period_exists else format_rupiah(0)
                ),
                "guardrail_message": sanitize_copy(d.guardrail_message) if d.guardrail_message else None,
            }
        )

    weekly_rows = []
    for w in snapshot.weekly_summaries:
        planned_v = to_money_number(w.planned_base_budget) if period_exists else 0
        avail_v = to_money_number(w.total_available) if period_exists else 0
        act_v = to_money_number(w.actual_expenses)
        rew_v = to_money_number(w.reward_expenses)
        var_v = to_money_number(w.variance) if period_exists else 0
        weekly_rows.append(
            {
                "week_number": int(w.week_number),
                "label": f"Minggu {w.week_number}",
                "date_range": (
                    format_period_range_short(w.start_date, w.end_date)
                    if (w.start_date.year, w.start_date.month) != (w.end_date.year, w.end_date.month)
                    else f"{w.start_date.day} - {w.end_date.day} {format_month_year(w.end_date.year, w.end_date.month)}"
                ),
                "start_date": w.start_date.isoformat(),
                "end_date": w.end_date.isoformat(),
                "days_in_week": int(w.days_in_week),
                "completed_days_count": int(w.completed_days_count),
                "adherent_days_count": int(w.adherent_days_count),
                "planned_base_budget": planned_v,
                "planned_base_formatted": format_rupiah(planned_v),
                "total_available": avail_v,
                "total_available_formatted": format_rupiah(avail_v),
                "actual_expenses": act_v,
                "actual_expenses_formatted": format_rupiah(act_v),
                "reward_expenses": rew_v,
                "reward_expenses_formatted": format_rupiah(rew_v),
                "variance": var_v,
                "variance_formatted": (
                    format_signed_rupiah(var_v) if period_exists else format_rupiah(0)
                ),
                "adherence_percentage": w.adherence_percentage if period_exists else None,
                "adherence_formatted": (
                    format_percentage(w.adherence_percentage) if period_exists else "Belum Diatur"
                ),
                "status_label": sanitize_copy(w.status_label) if period_exists else "Belum Diatur",
                "status_tone": w.status_tone if period_exists else "neutral",
            }
        )

    categories_chart = [
        {
            "category_id": item.category_id,
            "category_name": sanitize_copy(item.category_name),
            "total_amount": to_money_number(item.total_amount),
            "total_amount_formatted": format_rupiah(item.total_amount),
            "transaction_count": int(item.transaction_count),
            "percentage": round(float(item.percentage_of_expenses), 1),
            "percentage_formatted": format_percentage(item.percentage_of_expenses),
        }
        for item in snapshot.category_breakdown
    ]

    proj_surplus_v = to_money_number(fc.projected_surplus_or_deficit) if period_exists else 0
    forecast_payload = {
        "period_status": fc.period_status,
        "total_days_in_month": int(fc.total_days_in_month),
        "elapsed_days": int(fc.elapsed_days),
        "remaining_days": int(fc.remaining_days),
        "actual_to_date": to_money_number(fc.actual_to_date),
        "actual_to_date_formatted": format_rupiah(fc.actual_to_date),
        "average_daily_spending": to_money_number(fc.average_daily_spending),
        "average_daily_spending_formatted": format_rupiah(fc.average_daily_spending),
        "projected_end_of_month_spending": to_money_number(fc.projected_end_of_month_spending),
        "projected_end_of_month_formatted": format_rupiah(fc.projected_end_of_month_spending),
        "projected_surplus_or_deficit": proj_surplus_v,
        "projected_surplus_or_deficit_formatted": (
            format_signed_rupiah(proj_surplus_v)
            if period_exists
            else format_rupiah(0)
        ),
        "is_projected_deficit": bool(fc.is_projected_deficit) if period_exists else False,
        "status_label": sanitize_copy(fc.status_label) if period_exists else "Target Belum Diatur",
        "status_tone": fc.status_tone if period_exists else "neutral",
        "explanation": (
            sanitize_copy(fc.explanation)
            if period_exists
            else "Atur target budget bulanan terlebih dahulu untuk melihat perkiraan akhir bulan."
        ),
    }

    kpis = [serialize_kpi(m) for m in snapshot.kpi_report.as_list()]
    if not period_exists:
        for kpi in kpis:
            if kpi["key"] not in ("time_elapsed",):
                kpi["formatted_value"] = "Rp0" if "Budget" in kpi["label"] or "Sisa" in kpi["label"] else "Belum Diatur"
                kpi["status_label"] = "Belum Diatur"
                kpi["status_tone"] = "neutral"

    # Reward & penutupan periode + akun penyaluran
    source_accounts = [
        serialize_account(a) for a in all_accounts if a.account_type in ("bank", "ewallet", "cash")
    ]
    savings_accounts = [serialize_account(a) for a in all_accounts if a.account_type == "savings"]
    reward_accounts = [serialize_account(a) for a in all_accounts if a.account_type == "reward_wallet"]

    is_disbursed = bp.reward_disbursed_at is not None
    can_close = period_exists and (ms.period_status == "past") and (not bp.period_closed)
    can_reopen = period_exists and bp.period_closed
    can_disburse = (
        period_exists
        and bp.period_closed
        and rw.is_unlocked
        and (not is_disbursed)
        and (rw.savings_allocation > 0 or rw.reward_allowance > 0)
    )

    verified_sav = to_money_number(rw.verified_monthly_savings) if period_exists else 0
    sav_alloc = to_money_number(rw.savings_allocation) if period_exists else 0
    rew_allow = to_money_number(rw.reward_allowance) if period_exists else 0
    nxt_buf = to_money_number(rw.next_month_buffer) if period_exists else 0
    proj_sav = to_money_number(rw.projected_savings_allocation) if period_exists else 0
    proj_rew = to_money_number(rw.projected_reward_allowance) if period_exists else 0
    proj_buf = to_money_number(rw.projected_next_month_buffer) if period_exists else 0
    max_rew = to_money_number(rw.maximum_reward)

    reward_payload = {
        "is_unlocked": bool(rw.is_unlocked) if period_exists else False,
        "status_label": sanitize_copy(rw.status_label) if period_exists else "Target Belum Diatur",
        "status_tone": rw.status_tone if period_exists else "neutral",
        "period_closed": bool(bp.period_closed),
        "closed_at": bp.closed_at.isoformat() if bp.closed_at else None,
        "is_disbursed": is_disbursed,
        "reward_disbursed_at": bp.reward_disbursed_at.isoformat() if bp.reward_disbursed_at else None,
        "can_close": can_close,
        "can_reopen": can_reopen,
        "can_disburse": can_disburse,
        "verified_monthly_savings": verified_sav,
        "verified_monthly_savings_formatted": format_rupiah(verified_sav),
        "savings_label": sanitize_copy(rw.savings_label),
        "savings_allocation": sav_alloc,
        "savings_allocation_formatted": format_rupiah(sav_alloc),
        "reward_allowance": rew_allow,
        "reward_allowance_formatted": format_rupiah(rew_allow),
        "next_month_buffer": nxt_buf,
        "next_month_buffer_formatted": format_rupiah(nxt_buf),
        "projected_savings_allocation": proj_sav,
        "projected_savings_formatted": format_rupiah(proj_sav),
        "projected_reward_allowance": proj_rew,
        "projected_reward_formatted": format_rupiah(proj_rew),
        "projected_next_month_buffer": proj_buf,
        "projected_buffer_formatted": format_rupiah(proj_buf),
        "maximum_reward": max_rew,
        "maximum_reward_formatted": format_rupiah(max_rew),
        "savings_percentage": int(rw.savings_percentage),
        "reward_percentage": int(rw.reward_percentage),
        "next_month_buffer_percentage": int(rw.next_month_buffer_percentage),
        "min_adherence_required_pct": float(rw.min_adherence_required_pct),
        "actual_daily_adherence_pct": rw.actual_daily_adherence_pct if period_exists else None,
        "reward_cap_applied": bool(rw.reward_cap_applied) if period_exists else False,
        "incomplete_transaction_count": int(rw.incomplete_transaction_count),
        "uncategorized_transaction_count": int(rw.uncategorized_transaction_count),
        "passed_checks": [sanitize_copy(x) for x in rw.passed_checks] if period_exists else [],
        "lock_reasons": (
            [sanitize_copy(x) for x in rw.lock_reasons]
            if period_exists
            else ["Atur target budget bulan ini terlebih dahulu agar evaluasi reward aktif."]
        ),
        "source_accounts": source_accounts,
        "savings_accounts": savings_accounts,
        "reward_accounts": reward_accounts,
    }

    pacing_th = service.get_pacing_thresholds()
    adherence_th = service.get_adherence_thresholds()
    reward_pol = service.get_reward_policy()

    projection_obj = service.get_projection_insights(y, m, as_of_date=ref_date, snapshot=snapshot)
    projection_payload = serialize_projection(projection_obj, period_exists=period_exists)

    saved_allocs = service.list_budget_allocations(y, m)
    all_categories_map = {
        int(c.id): c for c in service.list_categories(active_only=False) if c.id is not None
    }
    cutoff_dash = resolve_effective_start_date(y, m, bp.effective_start_date)
    cutoff_dash_end = resolve_effective_end_date(
        y, m, bp.effective_end_date, effective_start_date=cutoff_dash
    )
    special_spent_by_cat: dict[int, Decimal] = {}
    special_count_by_cat: dict[int, int] = {}
    if ms.period_status != "future":
        for tx in snapshot.transactions:
            if (
                tx.deleted_at is not None
                or tx.transaction_type != "expense"
                or tx.category_id is None
                or not (
                    tx.is_reward
                    or getattr(tx, "category_budget_scope", "daily") == "special"
                )
            ):
                continue
            if tx.transaction_date < cutoff_dash or tx.transaction_date > cutoff_dash_end:
                continue
            if ms.period_status == "current" and tx.transaction_date > ref_date:
                continue
            cid_int = int(tx.category_id)
            special_spent_by_cat[cid_int] = special_spent_by_cat.get(cid_int, Decimal("0.00")) + to_money_decimal(tx.amount)
            special_count_by_cat[cid_int] = special_count_by_cat.get(cid_int, 0) + 1

    breakdown_by_cat = {
        item.category_id: item
        for item in snapshot.category_breakdown
        if item.category_id is not None
    }
    divisor_days = max(1, active_days_val)
    bp_monthly_d = to_money_decimal(bp.monthly_budget)
    is_whole_bp = bp_monthly_d == bp_monthly_d.to_integral_value()
    category_allocations_payload = []
    seen_alloc_cat_ids: set[int] = set()
    special_alloc_total_d = Decimal("0.00")
    special_spent_total_d = sum(special_spent_by_cat.values(), Decimal("0.00"))
    special_cat_ids_seen: set[int] = set(special_spent_by_cat.keys())
    for al in saved_allocs:
        if al.percentage <= 0 and to_money_decimal(al.allocated_amount) <= Decimal("0.00"):
            continue
        cid_int = int(al.category_id)
        seen_alloc_cat_ids.add(cid_int)
        cat_obj = all_categories_map.get(cid_int)
        cat_scope = "special" if (cat_obj is not None and getattr(cat_obj, "budget_scope", "daily") == "special") else "daily"
        if cat_scope == "special":
            alloc_d = to_money_decimal(al.allocated_amount)
            alloc_amt = to_money_number(alloc_d)
            pct_display = 0
            special_alloc_total_d += alloc_d
            special_cat_ids_seen.add(cid_int)
            spent_d = special_spent_by_cat.get(cid_int, Decimal("0.00"))
            spent_amt = to_money_number(spent_d)
            tx_cnt = special_count_by_cat.get(cid_int, 0)
            pct_of_spend = 0.0
            daily_amt = 0
        else:
            if to_money_decimal(al.allocated_amount) > Decimal("0.00"):
                alloc_d = to_money_decimal(al.allocated_amount)
            elif is_whole_bp:
                alloc_d = Decimal((int(bp_monthly_d) * int(al.percentage)) // 100)
            else:
                alloc_d = (bp_monthly_d * Decimal(int(al.percentage))) / Decimal(100)
            alloc_amt = to_money_number(alloc_d)
            pct_display = int(al.percentage)
            b_item = breakdown_by_cat.get(al.category_id)
            base_spent_d = to_money_decimal(b_item.total_amount) if b_item else Decimal("0.00")
            extra_special_d = special_spent_by_cat.get(cid_int, Decimal("0.00"))
            spent_d = base_spent_d + extra_special_d
            spent_amt = to_money_number(spent_d)
            tx_cnt = (int(b_item.transaction_count) if b_item else 0) + special_count_by_cat.get(cid_int, 0)
            pct_of_spend = round(float(b_item.percentage_of_expenses), 1) if b_item else 0.0
            daily_amt = (
                to_money_number(int(alloc_d) // divisor_days)
                if (is_whole_bp and alloc_d == alloc_d.to_integral_value())
                else to_money_number(alloc_d / Decimal(divisor_days))
            )
        rem_amt = to_money_number(alloc_d - spent_d)
        used_pct = round(float((spent_d * Decimal(100)) / alloc_d), 1) if alloc_d > Decimal("0.00") else 0.0
        category_allocations_payload.append(
            {
                "category_id": cid_int,
                "category_name": sanitize_copy(al.category_name or f"Kategori #{al.category_id}"),
                "budget_scope": cat_scope,
                "budget_scope_label": "Khusus" if cat_scope == "special" else "Harian",
                "percentage": pct_display,
                "allocated_amount": alloc_amt,
                "allocated_formatted": format_rupiah(alloc_amt),
                "daily_amount": daily_amt,
                "daily_formatted": format_rupiah(daily_amt),
                "spent_amount": spent_amt,
                "spent_formatted": format_rupiah(spent_amt),
                "transaction_count": tx_cnt,
                "pct_of_spending": pct_of_spend,
                "remaining_amount": rem_amt,
                "remaining_formatted": format_signed_rupiah(rem_amt),
                "used_pct": used_pct,
                "is_over": alloc_d > Decimal("0.00") and spent_d > alloc_d,
            }
        )

    unified_categories = list(category_allocations_payload)
    seen_unified_cat_ids = set(seen_alloc_cat_ids)
    for item in snapshot.category_breakdown:
        cid = item.category_id
        if cid is not None and cid in seen_alloc_cat_ids:
            continue
        cid_int_opt = int(cid) if cid is not None else None
        if cid_int_opt is not None:
            seen_unified_cat_ids.add(cid_int_opt)
        extra_d = (
            special_spent_by_cat.get(cid_int_opt, Decimal("0.00"))
            if cid_int_opt is not None
            else Decimal("0.00")
        )
        extra_cnt = special_count_by_cat.get(cid_int_opt, 0) if cid_int_opt is not None else 0
        total_d = to_money_decimal(item.total_amount) + extra_d
        spent_amt = to_money_number(total_d)
        unified_categories.append(
            {
                "category_id": cid,
                "category_name": sanitize_copy(item.category_name),
                "budget_scope": "daily",
                "budget_scope_label": "Harian",
                "percentage": 0,
                "allocated_amount": 0,
                "allocated_formatted": "Rp0",
                "daily_amount": 0,
                "daily_formatted": "Rp0",
                "spent_amount": spent_amt,
                "spent_formatted": format_rupiah(spent_amt),
                "transaction_count": int(item.transaction_count) + extra_cnt,
                "pct_of_spending": round(float(item.percentage_of_expenses), 1),
                "remaining_amount": to_money_number(-total_d),
                "remaining_formatted": format_signed_rupiah(-total_d),
                "used_pct": 0.0,
                "is_over": False,
            }
        )

    for cid_int, sp_dec in sorted(special_spent_by_cat.items(), key=lambda kv: -kv[1]):
        if cid_int in seen_unified_cat_ids:
            continue
        seen_unified_cat_ids.add(cid_int)
        special_cat_ids_seen.add(cid_int)
        cat_obj = all_categories_map.get(cid_int)
        cat_scope = "special" if (cat_obj is not None and getattr(cat_obj, "budget_scope", "daily") == "special") else "daily"
        spent_amt = to_money_number(sp_dec)
        unified_categories.append(
            {
                "category_id": cid_int,
                "category_name": sanitize_copy(cat_obj.name if cat_obj else f"Kategori #{cid_int}"),
                "budget_scope": cat_scope,
                "budget_scope_label": "Khusus" if cat_scope == "special" else "Harian",
                "percentage": 0,
                "allocated_amount": 0,
                "allocated_formatted": "Rp0",
                "daily_amount": 0,
                "daily_formatted": "Rp0",
                "spent_amount": spent_amt,
                "spent_formatted": format_rupiah(spent_amt),
                "transaction_count": special_count_by_cat.get(cid_int, 0),
                "pct_of_spending": 0.0,
                "remaining_amount": to_money_number(-sp_dec),
                "remaining_formatted": format_signed_rupiah(-sp_dec),
                "used_pct": 0.0,
                "is_over": False,
            }
        )

    for c_obj in all_categories_map.values():
        if c_obj.id is not None and c_obj.is_active and getattr(c_obj, "budget_scope", "daily") == "special":
            special_cat_ids_seen.add(int(c_obj.id))

    special_rem_d = special_alloc_total_d - special_spent_total_d
    special_budget_summary = {
        "allocated_total": to_money_number(special_alloc_total_d),
        "allocated_total_formatted": format_rupiah(special_alloc_total_d),
        "spent_total": to_money_number(special_spent_total_d),
        "spent_total_formatted": format_rupiah(special_spent_total_d),
        "remaining_total": to_money_number(special_rem_d),
        "remaining_total_formatted": format_signed_rupiah(special_rem_d),
        "category_count": len(special_cat_ids_seen),
    }

    rec_status = service.get_recurring_status(y, m, as_of_date=ref_date)
    cash_layers = service.get_cash_three_layers_summary(y, m, ref_date)
    ledger_payload = serialize_ledger_summary(snapshot.ledger_summary)
    ledger_payload["accounts"] = attach_account_cash_breakdown(ledger_payload["accounts"], cash_layers)
    rich_analytics = service.get_rich_analytics(y, m, as_of_date=ref_date)
    data_check_hints = service.get_data_check_hints(
        y, m, as_of_date=ref_date, rich_analytics=rich_analytics
    )

    raw_period_incomes = service.list_period_incomes(y, m, include_deleted=False)
    active_period_incomes = [
        inc
        for inc in raw_period_incomes
        if not inc.is_deleted
        and p_start_dt <= inc.entry_date <= p_end_dt
        and (
            ms.period_status == "past"
            or (ms.period_status == "current" and inc.entry_date <= ref_date)
        )
    ]
    active_period_incomes.sort(key=lambda i: (i.entry_date, i.id or 0), reverse=True)
    period_incomes_payload = [serialize_income(i) for i in active_period_incomes]

    inc_source_totals: dict[str, Decimal] = {}
    inc_source_counts: dict[str, int] = {}
    for inc in active_period_incomes:
        src_label = (inc.source or "").strip() or "Lainnya"
        inc_source_totals[src_label] = inc_source_totals.get(src_label, Decimal("0.00")) + to_money_decimal(inc.amount)
        inc_source_counts[src_label] = inc_source_counts.get(src_label, 0) + 1
    total_income_grouped_d = sum(inc_source_totals.values(), Decimal("0.00"))
    income_by_source_payload = [
        {
            "source": src_label,
            "total": to_money_number(amt_d),
            "total_formatted": format_rupiah(amt_d),
            "pct": (
                round(float((amt_d * Decimal("100")) / total_income_grouped_d), 1)
                if total_income_grouped_d > Decimal("0.00")
                else 0.0
            ),
            "count": inc_source_counts[src_label],
        }
        for src_label, amt_d in sorted(
            inc_source_totals.items(),
            key=lambda kv: (-kv[1], kv[0].lower()),
        )
    ]

    daily_budget_total_d = to_money_decimal(monthly_budget_display)
    daily_budget_spent_d = to_money_decimal(ms.core_budget_expense)
    daily_budget_remaining_d = daily_budget_total_d - daily_budget_spent_d
    daily_budget_status = "over" if daily_budget_remaining_d < Decimal("0.00") else "safe"
    if ms.period_status == "past":
        pbs_remaining_days = 0
    elif ms.period_status == "future":
        pbs_remaining_days = active_days_val
    else:
        eff_today = max(p_start_dt, ref_date)
        pbs_remaining_days = (
            max(1, min(active_days_val, (p_end_dt - eff_today).days + 1))
            if eff_today <= p_end_dt
            else 0
        )
    safe_daily_remaining_d = max(
        Decimal("0.00"),
        daily_budget_remaining_d / Decimal(max(1, pbs_remaining_days)),
    )
    safe_daily_remaining_rounded = Decimal(round_rupiah_half_up(safe_daily_remaining_d))
    total_inflow_d = to_money_decimal(ms.total_cash_inflow)
    total_all_spent_d = to_money_decimal(ms.total_cash_outflow)
    net_cashflow_d = total_inflow_d - total_all_spent_d
    net_cashflow_status = (
        "surplus"
        if net_cashflow_d > Decimal("0.00")
        else ("deficit" if net_cashflow_d < Decimal("0.00") else "even")
    )
    total_wallet_balance_d = (
        to_money_decimal(snapshot.ledger_summary.liquid_balance)
        if snapshot.ledger_summary is not None
        else Decimal("0.00")
    )
    non_daily_remaining_total_d = sum(
        (
            max(Decimal("0.00"), to_money_decimal(item["allocated_amount"]) - to_money_decimal(item["spent_amount"]))
            for item in category_allocations_payload
            if item["budget_scope"] == "special" and to_money_decimal(item["allocated_amount"]) > Decimal("0.00")
        ),
        Decimal("0.00"),
    )
    free_unallocated_cash_d = (
        total_wallet_balance_d
        - max(Decimal("0.00"), daily_budget_remaining_d)
        - max(Decimal("0.00"), non_daily_remaining_total_d)
    )
    period_balance_summary = {
        "daily_budget_total": to_money_number(daily_budget_total_d),
        "daily_budget_total_formatted": format_rupiah(daily_budget_total_d),
        "daily_budget_spent": to_money_number(daily_budget_spent_d),
        "daily_budget_spent_formatted": format_rupiah(daily_budget_spent_d),
        "daily_budget_remaining": to_money_number(daily_budget_remaining_d),
        "daily_budget_remaining_formatted": format_rupiah(daily_budget_remaining_d),
        "daily_budget_status": daily_budget_status,
        "remaining_days": int(pbs_remaining_days),
        "safe_daily_remaining": to_money_number(safe_daily_remaining_rounded),
        "safe_daily_remaining_formatted": format_rupiah(safe_daily_remaining_rounded),
        "net_cashflow": to_money_number(net_cashflow_d),
        "net_cashflow_formatted": format_signed_rupiah(net_cashflow_d),
        "net_cashflow_status": net_cashflow_status,
        "total_wallet_balance": to_money_number(total_wallet_balance_d),
        "total_wallet_balance_formatted": format_rupiah(total_wallet_balance_d),
        "non_daily_remaining_total": to_money_number(non_daily_remaining_total_d),
        "non_daily_remaining_total_formatted": format_rupiah(non_daily_remaining_total_d),
        "free_unallocated_cash": to_money_number(free_unallocated_cash_d),
        "free_unallocated_cash_formatted": format_rupiah(free_unallocated_cash_d),
    }

    return sanitize_payload(
        {
            "period": serialize_period(bp, exists=period_exists),
            "reference_date": ref_date.isoformat(),
            "reference_date_label": format_indonesian_date(ref_date, include_weekday=True),
            "period_exists": period_exists,
            "is_trial_zero": is_trial_zero,
            "onboarding": {
                "has_period": len(all_periods) > 0,
                "has_accounts": len(all_accounts) > 0,
                "has_transactions": int(ms.active_transaction_count) > 0,
            },
            "recurring": {
                "pending_count": int(rec_status["pending_count"]),
                "reminders": [serialize_recurring_status_item(r) for r in rec_status["reminders"]],
                "items": [serialize_recurring_status_item(r) for r in rec_status["items"]],
            },
            "hero": {
                "focus_date": focus.target_date.isoformat() if focus else ref_date.isoformat(),
                "focus_date_label": format_indonesian_date(
                    focus.target_date if focus else ref_date, include_weekday=True
                ),
                "remaining_today": hero_remaining,
                "remaining_today_formatted": format_rupiah(hero_remaining),
                "effective_available_today": hero_available,
                "effective_available_formatted": format_rupiah(hero_available),
                "daily_base_budget": hero_base,
                "daily_base_formatted": format_rupiah(hero_base),
                "usable_opening_rollover": hero_rollover,
                "usable_opening_formatted": format_signed_rupiah(hero_rollover),
                "actual_today": hero_actual,
                "actual_today_formatted": format_rupiah(hero_actual),
                "reward_today": hero_reward,
                "reward_today_formatted": format_rupiah(hero_reward),
                "status_label": hero_status,
                "status_tone": hero_tone,
                "subtitle": hero_subtitle,
                "guardrail_message": hero_guardrail,
            },
            "projection": projection_payload,
            "category_allocations": category_allocations_payload,
            "unified_categories": unified_categories,
            "special_budget_summary": special_budget_summary,
            "period_balance_summary": period_balance_summary,
            "income_by_source": income_by_source_payload,
            "period_incomes": period_incomes_payload,
            "locked_pockets": [serialize_locked_pocket(p) for p in locked_pockets],
            "monthly_summary": monthly_summary_payload,
            "ledger_summary": ledger_payload,
            "cash_three_layers": cash_layers,
            "category_analytics": service.get_category_analytics(y, m, as_of_date=ref_date),
            "rich_analytics": rich_analytics,
            "data_check_hints": data_check_hints,
            "charts": {
                "daily": daily_rows,
                "weekly": weekly_rows,
                "categories": categories_chart,
            },
            "forecast": forecast_payload,
            "kpis": kpis,
            "weekly_rows": weekly_rows,
            "daily_rows": daily_rows,
            "thresholds": {
                "pacing_ahead_max": float(pacing_th.ahead_max),
                "pacing_on_track_max": float(pacing_th.on_track_max),
                "pacing_at_risk_max": float(pacing_th.at_risk_max),
                "adherence_excellent_min": float(adherence_th.excellent_min),
                "adherence_good_min": float(adherence_th.good_min),
                "adherence_monitor_min": float(adherence_th.monitor_min),
                "reward_min_adherence_pct": float(reward_pol.min_daily_adherence_pct),
            },
            "reward": reward_payload,
        }
    )


@router.post("/periods/{year}/{month}/close")
def close_period(
    year: int,
    month: int,
    body: ClosePeriodRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    ref_date = parse_iso_date(body.as_of_date, fallback=None, field_name="Tanggal acuan") if body.as_of_date else None
    closed = service.close_budget_period(year, month, confirmed=body.confirmed, as_of_date=ref_date)
    trigger_sheets_sync_after_write(service, as_of_date=ref_date, reason="close_period")
    return sanitize_payload(
        {
            "period": serialize_period(closed, exists=True),
            "message": f"Periode {format_month_year(year, month)} berhasil ditutup dan dikonfirmasi.",
        }
    )


@router.post("/periods/{year}/{month}/reopen")
def reopen_period(
    year: int,
    month: int,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    reopened = service.reopen_budget_period(year, month)
    trigger_sheets_sync_after_write(service, reason="reopen_period")
    return sanitize_payload(
        {
            "period": serialize_period(reopened, exists=True),
            "message": f"Periode {format_month_year(year, month)} dibuka kembali. Transaksi sudah bisa diedit lagi.",
        }
    )


@router.post("/periods/{year}/{month}/disburse")
def disburse_period(
    year: int,
    month: int,
    body: DisburseRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    disb_date = (
        parse_iso_date(body.disbursement_date, fallback=None, field_name="Tanggal transfer")
        if body.disbursement_date
        else None
    )
    ref_date = parse_iso_date(body.as_of_date, fallback=None, field_name="Tanggal acuan") if body.as_of_date else None
    result = service.disburse_period_reward_and_savings(
        year,
        month,
        source_account_id=body.source_account_id,
        savings_account_id=body.savings_account_id,
        reward_account_id=body.reward_account_id,
        disbursement_date=disb_date,
        as_of_date=ref_date,
    )
    trigger_sheets_sync_after_write(service, as_of_date=ref_date, reason="disburse_reward")
    sav_amt = to_money_number(result.savings_amount)
    rew_amt = to_money_number(result.reward_amount)
    return sanitize_payload(
        {
            "period": serialize_period(result.period, exists=True),
            "savings_amount": sav_amt,
            "savings_amount_formatted": format_rupiah(sav_amt),
            "reward_amount": rew_amt,
            "reward_amount_formatted": format_rupiah(rew_amt),
            "message": (
                f"Alokasi {format_month_year(year, month)} berhasil dipindahkan "
                f"(Tabungan {format_rupiah(sav_amt)}, "
                f"Reward {format_rupiah(rew_amt)})."
            ),
        }
    )


@router.get("/analytics/categories")
def get_category_analytics_endpoint(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    months_back: int = Query(default=4, ge=2, le=12),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    analytics = service.get_category_analytics(
        y,
        m,
        as_of_date=ref_date,
        months_back=months_back,
    )
    rich_analytics = service.get_rich_analytics(y, m, as_of_date=ref_date)
    data_check_hints = service.get_data_check_hints(
        y, m, as_of_date=ref_date, rich_analytics=rich_analytics
    )
    analytics["rich_analytics"] = rich_analytics
    analytics["data_check_hints"] = data_check_hints
    return sanitize_payload(analytics)


@router.post("/analytics/data-checks/dismiss")
def dismiss_data_check_hint_endpoint(
    body: DismissDataCheckHintRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    dismissed = service.dismiss_data_check_hint(body.hint_key)
    trigger_sheets_sync_after_write(service, reason="dismiss_data_check_hint")
    return sanitize_payload(
        {
            "ok": True,
            "hint_key": body.hint_key.strip(),
            "dismissed_count": len(dismissed),
            "message": "Peringatan ditandai sudah benar.",
        }
    )


@router.get("/analytics/all-periods")
def get_all_periods_analytics_endpoint(
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    ref_date = (
        parse_iso_date(as_of_date, fallback=None, field_name="Tanggal acuan")
        if as_of_date
        else None
    )
    payload = service.get_all_periods_analytics(as_of_date=ref_date)
    return sanitize_payload(payload)


@router.get("/categories/{category_id}/detail")
def get_category_detail_endpoint(
    category_id: int,
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    scope: str = Query(default="period"),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    try:
        detail = service.get_category_detail(category_id, y, m, as_of_date=ref_date, scope=scope)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return sanitize_payload(
        {
            "scope": detail.get("scope", "period"),
            "category": serialize_category(detail["category"]),
            "year": detail["year"],
            "month": detail["month"],
            "month_label": detail["month_label"],
            "allocated_percentage": detail["allocated_percentage"],
            "allocated_amount": detail["allocated_amount"],
            "allocated_amount_formatted": detail["allocated_amount_formatted"],
            "operational_spent": detail["operational_spent"],
            "operational_spent_formatted": detail["operational_spent_formatted"],
            "total_spent": detail["total_spent"],
            "total_spent_formatted": detail["total_spent_formatted"],
            "tx_count": detail["tx_count"],
            "operational_tx_count": detail["operational_tx_count"],
            "avg_amount": detail["avg_amount"],
            "avg_amount_formatted": detail["avg_amount_formatted"],
            "max_amount": detail["max_amount"],
            "max_amount_formatted": detail["max_amount_formatted"],
            "pct_of_target": detail["pct_of_target"],
            "pct_of_monthly_budget": detail["pct_of_monthly_budget"],
            "transactions": [
                {
                    **serialize_transaction(tx),
                    "is_special_budget": bool(
                        tx.is_reward or getattr(tx, "category_budget_scope", "daily") == "special"
                    ),
                    "special_budget_label": (
                        "Budget Khusus"
                        if (tx.is_reward or getattr(tx, "category_budget_scope", "daily") == "special")
                        else ""
                    ),
                }
                for tx in detail["transactions"]
            ],
        }
    )

