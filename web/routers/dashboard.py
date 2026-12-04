"""Router REST API untuk Metadata Global, Dashboard, Analitik & Reward."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from services.budget_service import BudgetControlService
from utils.budget_calendar import (
    classify_calendar_day_status,
    format_rupiah_short,
    format_signed_compact,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_pacing_index,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
)
from web.deps import (
    build_meta_payload,
    get_service,
    parse_iso_date,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_account,
    serialize_kpi,
    serialize_ledger_summary,
    serialize_period,
    serialize_projection,
    trigger_sheets_sync_after_write,
)
from web.schemas import ClosePeriodRequest, DisburseRequest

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
    saved_period = service.get_budget_period(y, m)
    period_exists = saved_period is not None
    all_periods = service.list_budget_periods()
    all_accounts = service.list_accounts(active_only=True)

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
        hero_actual = int(focus.actual_today) if focus else 0
        hero_reward = int(focus.reward_spending_today) if focus else 0
        hero_tone = "neutral"
        hero_status = "Target Budget Belum Diatur"
        hero_subtitle = (
            f"Atur target budget {format_month_year(y, m)} agar jatah harian dan rollover dihitung otomatis."
        )
        hero_guardrail = None
    elif focus is not None:
        hero_available = int(focus.effective_available_today)
        hero_actual = int(focus.actual_today)
        hero_reward = int(focus.reward_spending_today)
        hero_base = int(focus.daily_base_budget)
        hero_rollover = int(focus.usable_opening_rollover)
        hero_remaining = hero_available - hero_actual
        if not focus.is_elapsed:
            hero_tone = "neutral"
            hero_status = "Belum Dimulai"
            hero_subtitle = f"Budget dasar harian {format_rupiah(hero_base)} siap dipakai mulai awal bulan."
        elif hero_remaining < 0:
            hero_tone = "red"
            hero_status = "Lewat Jatah Hari Ini"
            hero_subtitle = (
                f"Terpakai {format_rupiah(hero_actual)} dari jatah {format_rupiah(hero_available)} "
                f"(dasar {format_rupiah(hero_base)} {format_signed_rupiah(hero_rollover)} rollover kemarin)."
            )
        elif hero_available > 0 and hero_actual * 100 >= hero_available * 85:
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
    monthly_budget_display = int(ms.monthly_budget) if period_exists else 0
    remaining_budget_display = int(ms.remaining_budget) if period_exists else 0
    util_pct_display = float(ms.budget_utilization_pct) if period_exists else 0.0

    monthly_summary_payload = {
        "year": ms.year,
        "month": ms.month,
        "month_label": format_month_year(ms.year, ms.month),
        "period_status": ms.period_status,
        "monthly_budget": monthly_budget_display,
        "monthly_budget_formatted": format_rupiah(monthly_budget_display),
        "default_daily_budget": int(ms.default_daily_budget) if period_exists else 0,
        "default_daily_budget_formatted": format_rupiah(int(ms.default_daily_budget) if period_exists else 0),
        "core_budget_expense": int(ms.core_budget_expense),
        "core_budget_expense_formatted": format_rupiah(int(ms.core_budget_expense)),
        "reward_expense": int(ms.reward_expense),
        "reward_expense_formatted": format_rupiah(int(ms.reward_expense)),
        "total_cash_outflow": int(ms.total_cash_outflow),
        "total_cash_outflow_formatted": format_rupiah(int(ms.total_cash_outflow)),
        "total_cash_inflow": int(ms.total_cash_inflow),
        "total_cash_inflow_formatted": format_rupiah(int(ms.total_cash_inflow)),
        "net_cash_flow": int(ms.net_cash_flow),
        "net_cash_flow_formatted": format_signed_rupiah(int(ms.net_cash_flow)),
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
        "average_daily_spending": int(ms.average_daily_spending),
        "average_daily_spending_formatted": format_rupiah(int(ms.average_daily_spending)),
        "required_daily_spending_limit": ms.required_daily_spending_limit if period_exists else None,
        "required_daily_spending_limit_formatted": (
            format_rupiah(int(ms.required_daily_spending_limit))
            if (period_exists and ms.required_daily_spending_limit is not None)
            else "Belum Tersedia"
        ),
        "accumulated_rollover": int(ms.accumulated_rollover) if period_exists else 0,
        "accumulated_rollover_formatted": (
            format_signed_rupiah(int(ms.accumulated_rollover)) if period_exists else format_rupiah(0)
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
        daily_rows.append(
            {
                "date": d.target_date.isoformat(),
                "day": d.target_date.day,
                "date_label": format_indonesian_date(d.target_date),
                "is_elapsed": bool(d.is_elapsed),
                "status_label": "Belum Diatur" if not period_exists else st_lbl,
                "status_code": "future" if not period_exists else st_code,
                "status_tone": "neutral" if not period_exists else d.status_tone,
                "daily_base_budget": int(d.daily_base_budget) if period_exists else 0,
                "daily_base_formatted": format_rupiah(int(d.daily_base_budget) if period_exists else 0),
                "usable_opening_rollover": int(d.usable_opening_rollover) if period_exists else 0,
                "usable_opening_formatted": (
                    format_signed_rupiah(int(d.usable_opening_rollover)) if period_exists else format_rupiah(0)
                ),
                "effective_available_today": int(d.effective_available_today) if period_exists else 0,
                "effective_available_formatted": format_rupiah(
                    int(d.effective_available_today) if period_exists else 0
                ),
                "actual_today": int(d.actual_today),
                "actual_formatted": format_rupiah(int(d.actual_today)),
                "actual_short": format_rupiah_short(int(d.actual_today)),
                "reward_spending_today": int(d.reward_spending_today),
                "reward_formatted": format_rupiah(int(d.reward_spending_today)),
                "total_cash_outflow_today": int(d.total_cash_outflow_today),
                "closing_rollover": int(d.closing_rollover) if period_exists else 0,
                "closing_rollover_formatted": (
                    format_signed_compact(int(d.closing_rollover)) if period_exists else format_rupiah(0)
                ),
                "guardrail_message": sanitize_copy(d.guardrail_message) if d.guardrail_message else None,
            }
        )

    weekly_rows = []
    for w in snapshot.weekly_summaries:
        weekly_rows.append(
            {
                "week_number": int(w.week_number),
                "label": f"Minggu {w.week_number}",
                "date_range": f"{w.start_date.day} - {w.end_date.day} {format_month_year(w.end_date.year, w.end_date.month)}",
                "start_date": w.start_date.isoformat(),
                "end_date": w.end_date.isoformat(),
                "days_in_week": int(w.days_in_week),
                "completed_days_count": int(w.completed_days_count),
                "adherent_days_count": int(w.adherent_days_count),
                "planned_base_budget": int(w.planned_base_budget) if period_exists else 0,
                "planned_base_formatted": format_rupiah(int(w.planned_base_budget) if period_exists else 0),
                "total_available": int(w.total_available) if period_exists else 0,
                "total_available_formatted": format_rupiah(int(w.total_available) if period_exists else 0),
                "actual_expenses": int(w.actual_expenses),
                "actual_expenses_formatted": format_rupiah(int(w.actual_expenses)),
                "reward_expenses": int(w.reward_expenses),
                "reward_expenses_formatted": format_rupiah(int(w.reward_expenses)),
                "variance": int(w.variance) if period_exists else 0,
                "variance_formatted": (
                    format_signed_rupiah(int(w.variance)) if period_exists else format_rupiah(0)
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
            "total_amount": int(item.total_amount),
            "total_amount_formatted": format_rupiah(int(item.total_amount)),
            "transaction_count": int(item.transaction_count),
            "percentage": round(float(item.percentage_of_expenses), 1),
            "percentage_formatted": format_percentage(item.percentage_of_expenses),
        }
        for item in snapshot.category_breakdown
    ]

    forecast_payload = {
        "period_status": fc.period_status,
        "total_days_in_month": int(fc.total_days_in_month),
        "elapsed_days": int(fc.elapsed_days),
        "remaining_days": int(fc.remaining_days),
        "actual_to_date": int(fc.actual_to_date),
        "actual_to_date_formatted": format_rupiah(int(fc.actual_to_date)),
        "average_daily_spending": int(fc.average_daily_spending),
        "average_daily_spending_formatted": format_rupiah(int(fc.average_daily_spending)),
        "projected_end_of_month_spending": int(fc.projected_end_of_month_spending),
        "projected_end_of_month_formatted": format_rupiah(int(fc.projected_end_of_month_spending)),
        "projected_surplus_or_deficit": int(fc.projected_surplus_or_deficit) if period_exists else 0,
        "projected_surplus_or_deficit_formatted": (
            format_signed_rupiah(int(fc.projected_surplus_or_deficit))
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
        "verified_monthly_savings": int(rw.verified_monthly_savings) if period_exists else 0,
        "verified_monthly_savings_formatted": format_rupiah(
            int(rw.verified_monthly_savings) if period_exists else 0
        ),
        "savings_label": sanitize_copy(rw.savings_label),
        "savings_allocation": int(rw.savings_allocation) if period_exists else 0,
        "savings_allocation_formatted": format_rupiah(int(rw.savings_allocation) if period_exists else 0),
        "reward_allowance": int(rw.reward_allowance) if period_exists else 0,
        "reward_allowance_formatted": format_rupiah(int(rw.reward_allowance) if period_exists else 0),
        "next_month_buffer": int(rw.next_month_buffer) if period_exists else 0,
        "next_month_buffer_formatted": format_rupiah(int(rw.next_month_buffer) if period_exists else 0),
        "projected_savings_allocation": int(rw.projected_savings_allocation) if period_exists else 0,
        "projected_savings_formatted": format_rupiah(
            int(rw.projected_savings_allocation) if period_exists else 0
        ),
        "projected_reward_allowance": int(rw.projected_reward_allowance) if period_exists else 0,
        "projected_reward_formatted": format_rupiah(
            int(rw.projected_reward_allowance) if period_exists else 0
        ),
        "projected_next_month_buffer": int(rw.projected_next_month_buffer) if period_exists else 0,
        "projected_buffer_formatted": format_rupiah(
            int(rw.projected_next_month_buffer) if period_exists else 0
        ),
        "maximum_reward": int(rw.maximum_reward),
        "maximum_reward_formatted": format_rupiah(int(rw.maximum_reward)),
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
    spent_by_cat = {
        item.category_id: int(item.total_amount)
        for item in snapshot.category_breakdown
        if item.category_id is not None
    }
    days_in_month = max(1, int(ms.total_days_in_month))
    category_allocations_payload = []
    for al in saved_allocs:
        if al.percentage <= 0 and al.allocated_amount <= 0:
            continue
        alloc_amt = int(al.allocated_amount) if al.allocated_amount > 0 else (int(bp.monthly_budget) * int(al.percentage)) // 100
        spent_amt = int(spent_by_cat.get(al.category_id, 0))
        used_pct = round((spent_amt / alloc_amt) * 100.0, 1) if alloc_amt > 0 else 0.0
        category_allocations_payload.append(
            {
                "category_id": int(al.category_id),
                "category_name": sanitize_copy(al.category_name or f"Kategori #{al.category_id}"),
                "percentage": int(al.percentage),
                "allocated_amount": alloc_amt,
                "allocated_formatted": format_rupiah(alloc_amt),
                "daily_amount": alloc_amt // days_in_month,
                "daily_formatted": format_rupiah(alloc_amt // days_in_month),
                "spent_amount": spent_amt,
                "spent_formatted": format_rupiah(spent_amt),
                "remaining_amount": alloc_amt - spent_amt,
                "remaining_formatted": format_signed_rupiah(alloc_amt - spent_amt),
                "used_pct": used_pct,
                "is_over": spent_amt > alloc_amt,
            }
        )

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
            "monthly_summary": monthly_summary_payload,
            "ledger_summary": serialize_ledger_summary(snapshot.ledger_summary),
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
    return sanitize_payload(
        {
            "period": serialize_period(result.period, exists=True),
            "savings_amount": int(result.savings_amount),
            "savings_amount_formatted": format_rupiah(int(result.savings_amount)),
            "reward_amount": int(result.reward_amount),
            "reward_amount_formatted": format_rupiah(int(result.reward_amount)),
            "message": (
                f"Alokasi {format_month_year(year, month)} berhasil dipindahkan "
                f"(Tabungan {format_rupiah(int(result.savings_amount))}, "
                f"Reward {format_rupiah(int(result.reward_amount))})."
            ),
        }
    )
