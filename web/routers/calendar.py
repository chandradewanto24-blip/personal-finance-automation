"""Router REST API untuk Kalender Budget Interaktif dan Detail Tanggal."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from models.validators import ValidationError
from services.budget_service import BudgetControlService
from utils.budget_calendar import (
    STATUS_TOOLTIPS,
    WEEKDAY_SHORT_LABELS,
    build_calendar_weeks_grid,
    classify_calendar_day_status,
    compute_calendar_month_stats,
    format_rupiah_compact_sub,
    format_rupiah_mobile_cell,
    format_rupiah_short,
    format_signed_compact,
    resolve_default_calendar_date,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
    to_money_number,
)
from web.deps import (
    get_service,
    parse_iso_date,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_income,
    serialize_transaction,
)

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


@router.get("")
def get_calendar(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    y, m, ref_date = resolve_period_and_date(service, year=year, month=month, as_of_date=as_of_date)
    period_exists = service.get_budget_period(y, m) is not None
    snapshot = service.get_dashboard_snapshot(y, m, as_of_date=ref_date)
    daily = list(snapshot.daily_summaries)

    stats = compute_calendar_month_stats(daily)
    weeks_raw = build_calendar_weeks_grid(y, m, daily)

    tx_counts: dict[str, int] = {}
    for tx in snapshot.transactions:
        key = tx.transaction_date.isoformat()
        tx_counts[key] = tx_counts.get(key, 0) + 1

    inc_counts: dict[str, int] = {}
    for inc in snapshot.incomes:
        key = inc.entry_date.isoformat()
        inc_counts[key] = inc_counts.get(key, 0) + 1

    weeks_serialized = []
    for week in weeks_raw:
        row = []
        for cell in week:
            if cell is None:
                row.append(None)
                continue
            iso = cell.target_date.isoformat()
            is_today = cell.target_date == ref_date
            actual_val = to_money_number(cell.actual_today)
            eff_val = to_money_number(cell.effective_available_today)
            base_val = to_money_number(cell.daily_base_budget)
            roll_val = to_money_number(cell.closing_rollover)
            rew_val = to_money_number(cell.reward_spending_today)

            if not period_exists:
                status_label = "Belum Diatur"
                status_code = "future"
                primary_text = format_rupiah_short(actual_val) if actual_val > 0 else "Rp0"
                mobile_text = format_rupiah_mobile_cell(actual_val) if actual_val > 0 else "-"
                sub_text = "Target belum diatur"
                roll_text = "Rp0"
                roll_sign = "zero"
                tooltip = f"{iso} | Terpakai {format_rupiah(actual_val)} | Target budget belum diatur"
            else:
                status_label, status_code = classify_calendar_day_status(cell)
                if status_code == "cutoff":
                    primary_text = format_rupiah_short(actual_val) if actual_val > 0 else "-"
                    mobile_text = format_rupiah_mobile_cell(actual_val) if actual_val > 0 else "-"
                    sub_text = "Di-cutoff"
                    roll_text = "Sebelum mulai"
                    roll_sign = "zero"
                    tooltip = f"{iso} | Sebelum Mulai / Di-cutoff"
                elif cell.is_elapsed:
                    primary_text = format_rupiah_short(actual_val)
                    mobile_text = format_rupiah_mobile_cell(actual_val)
                    sub_text = f"Batas {format_rupiah_compact_sub(eff_val)}"
                    roll_text = format_signed_compact(roll_val)
                    roll_sign = "pos" if roll_val > 0 else ("neg" if roll_val < 0 else "zero")
                    tooltip = (
                        f"{iso} | Terpakai {format_rupiah(actual_val)} | "
                        f"Jatah {format_rupiah(eff_val)} | "
                        f"Sisa besok {roll_text}"
                    )
                else:
                    primary_text = format_rupiah_short(base_val)
                    mobile_text = "-"
                    sub_text = "Budget dasar"
                    roll_text = "Belum jalan"
                    roll_sign = "zero"
                    tooltip = f"{iso} | Belum berjalan | Budget dasar {format_rupiah(base_val)}"

            locked_val = to_money_number(getattr(cell, "locked_pocket_spending_today", 0))
            row.append(
                {
                    "date": iso,
                    "day": cell.target_date.day,
                    "is_today": is_today,
                    "is_elapsed": bool(cell.is_elapsed),
                    "is_before_cutoff": bool(getattr(cell, "is_before_cutoff", False)),
                    "status_label": status_label,
                    "status_code": status_code,
                    "status_tooltip": STATUS_TOOLTIPS.get(status_code, ""),
                    "tooltip": tooltip,
                    "primary_text": primary_text,
                    "mobile_text": mobile_text,
                    "sub_text": sub_text,
                    "roll_text": roll_text,
                    "roll_sign": roll_sign,
                    "actual_today": actual_val,
                    "effective_available_today": eff_val if period_exists else 0,
                    "daily_base_budget": base_val if period_exists else 0,
                    "closing_rollover": roll_val if period_exists else 0,
                    "reward_spending_today": rew_val,
                    "locked_pocket_spending_today": locked_val,
                    "has_reward": bool(rew_val > 0),
                    "tx_count": tx_counts.get(iso, 0),
                    "income_count": inc_counts.get(iso, 0),
                }
            )
        weeks_serialized.append(row)

    focus_date = snapshot.focus_day.target_date if snapshot.focus_day is not None else None
    default_date = resolve_default_calendar_date(y, m, ref_date, focus_date)
    eff_start = getattr(snapshot.budget_period, "effective_start_date", None)

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_month_year(y, m),
            "reference_date": ref_date.isoformat(),
            "default_selected_date": default_date.isoformat(),
            "effective_start_date": eff_start.isoformat() if eff_start else None,
            "period_exists": period_exists,
            "period_closed": bool(snapshot.budget_period.period_closed),
            "weekdays": list(WEEKDAY_SHORT_LABELS),
            "month_stats": {
                "hemat_days": int(stats.hemat_days) if period_exists else 0,
                "mepet_days": int(stats.mepet_days) if period_exists else 0,
                "over_days": int(stats.over_days) if period_exists else 0,
                "no_spend_days": int(stats.no_spend_days) if period_exists else 0,
                "upcoming_days": int(stats.upcoming_days),
                "cutoff_days": int(getattr(stats, "cutoff_days", 0)) if period_exists else 0,
                "reward_days": int(stats.reward_days),
                "adherent_days": int(stats.adherent_days) if period_exists else 0,
                "elapsed_days": int(stats.elapsed_days),
            },
            "weeks": weeks_serialized,
        }
    )


@router.get("/day")
def get_calendar_day(
    target_date: str = Query(..., alias="date"),
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    as_of_date: str | None = Query(default=None),
    service: BudgetControlService = Depends(get_service),
) -> dict:
    picked = parse_iso_date(target_date, field_name="Tanggal")
    y = year if year is not None else picked.year
    m = month if month is not None else picked.month
    ref_date = parse_iso_date(as_of_date, fallback=None, field_name="Tanggal acuan") if as_of_date else None
    _, _, resolved_ref = resolve_period_and_date(service, year=y, month=m, as_of_date=ref_date.isoformat() if ref_date else None)

    period_exists = service.get_budget_period(y, m) is not None
    snapshot = service.get_dashboard_snapshot(y, m, as_of_date=resolved_ref)
    day = next((d for d in snapshot.daily_summaries if d.target_date == picked), None)
    if day is None:
        raise ValidationError(f"Tanggal {picked.isoformat()} tidak berada di bulan {format_month_year(y, m)}.")

    status_label, status_code = classify_calendar_day_status(day)
    if not period_exists:
        status_label, status_code = "Belum Diatur", "future"

    day_expenses = [
        serialize_transaction(tx)
        for tx in snapshot.transactions
        if tx.transaction_date == picked
    ]
    day_incomes = [
        serialize_income(inc)
        for inc in snapshot.incomes
        if inc.entry_date == picked
    ]

    base_v = to_money_number(day.daily_base_budget) if period_exists else 0
    open_roll_v = to_money_number(day.usable_opening_rollover) if period_exists else 0
    eff_v = to_money_number(day.effective_available_today) if period_exists else 0
    act_v = to_money_number(day.actual_today)
    rew_v = to_money_number(day.reward_spending_today)
    locked_v = to_money_number(getattr(day, "locked_pocket_spending_today", 0))
    close_roll_v = to_money_number(day.closing_rollover) if period_exists else 0

    return sanitize_payload(
        {
            "date": picked.isoformat(),
            "date_label": format_indonesian_date(picked, include_weekday=True),
            "is_today": picked == resolved_ref,
            "period_exists": period_exists,
            "period_closed": bool(snapshot.budget_period.period_closed),
            "day_summary": {
                "is_elapsed": bool(day.is_elapsed),
                "is_before_cutoff": bool(getattr(day, "is_before_cutoff", False)),
                "status_label": status_label,
                "status_code": status_code,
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
                "reward_spending_today": rew_v,
                "reward_formatted": format_rupiah(rew_v),
                "locked_pocket_spending_today": locked_v,
                "locked_pocket_formatted": format_rupiah(locked_v),
                "closing_rollover": close_roll_v,
                "closing_rollover_formatted": (
                    format_signed_rupiah(close_roll_v) if period_exists else format_rupiah(0)
                ),
                "guardrail_message": sanitize_copy(day.guardrail_message) if day.guardrail_message else None,
            },
            "expenses": day_expenses,
            "incomes": day_incomes,
        }
    )
