"""Router REST API untuk Kalender Budget Interaktif dan Detail Tanggal."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Query

from models.validators import ValidationError
from services.budget_service import BudgetControlService
from utils.budget_calendar import (
    STATUS_TOOLTIPS,
    WEEKDAY_SHORT_LABELS,
    build_calendar_weeks_grid,
    build_period_calendar_weeks_grid,
    classify_calendar_day_status,
    compute_calendar_month_stats,
    format_rupiah_compact_sub,
    format_rupiah_mobile_cell,
    format_rupiah_short,
    format_signed_compact,
    resolve_default_calendar_date,
)
from utils.date_utils import (
    INDONESIAN_MONTHS_SHORT,
    get_month_date_range,
    resolve_period_date_range,
)
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_period_range_full,
    format_period_range_short,
    format_rupiah,
    format_signed_rupiah,
    to_money_decimal,
    to_money_number,
)
from web.deps import (
    get_service,
    parse_iso_date,
    parse_rupiah_input,
    resolve_period_and_date,
    sanitize_copy,
    sanitize_payload,
    serialize_income,
    serialize_transaction,
    trigger_sheets_sync_after_write,
)
from web.schemas import DailyOverridePresetRequest, DailyOverridesSaveRequest

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


def _serialize_calendar_weeks(
    weeks_raw: list[list],
    *,
    period_exists: bool,
    ref_date,
    tx_counts: dict[str, int],
    inc_counts: dict[str, int],
    period_start,
    is_cross_month: bool,
) -> list[list]:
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
            is_custom = bool(getattr(cell, "is_custom_override", False))

            if not period_exists:
                status_label = "Belum Diatur"
                status_code = "future"
                primary_text = format_rupiah_short(actual_val) if actual_val > 0 else "Rp0"
                mobile_text = format_rupiah_mobile_cell(actual_val) if actual_val > 0 else "-"
                sub_text = f"Custom {format_rupiah_compact_sub(base_val)}" if is_custom else "Target belum diatur"
                roll_text = "Rp0"
                roll_sign = "zero"
                tooltip = f"{iso} | Terpakai {format_rupiah(actual_val)} | Target budget belum diatur"
            else:
                status_label, status_code = classify_calendar_day_status(cell)
                is_after_cutoff_cell = bool(getattr(cell, "is_after_cutoff", False))
                if status_code == "cutoff":
                    primary_text = format_rupiah_short(actual_val) if actual_val > 0 else "-"
                    mobile_text = format_rupiah_mobile_cell(actual_val) if actual_val > 0 else "-"
                    sub_text = "Di-cutoff"
                    roll_text = "Setelah selesai" if is_after_cutoff_cell else "Sebelum mulai"
                    roll_sign = "zero"
                    tooltip = (
                        f"{iso} | Setelah Selesai / Di-cutoff"
                        if is_after_cutoff_cell
                        else f"{iso} | Sebelum Mulai / Di-cutoff"
                    )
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
                    sub_text = "Custom jatah" if is_custom else "Budget dasar"
                    roll_text = "Belum jalan"
                    roll_sign = "zero"
                    tooltip = f"{iso} | Belum berjalan | Jatah dasar {format_rupiah(base_val)}"

            locked_val = to_money_number(getattr(cell, "locked_pocket_spending_today", 0))
            non_daily_val = to_money_number(
                to_money_decimal(rew_val) + to_money_decimal(locked_val)
            )
            is_after_cutoff = bool(getattr(cell, "is_after_cutoff", False))
            show_month_badge = bool(
                is_cross_month and (cell.target_date == period_start or cell.target_date.day == 1)
            )
            row.append(
                {
                    "date": iso,
                    "day": cell.target_date.day,
                    "month": cell.target_date.month,
                    "year": cell.target_date.year,
                    "month_short": INDONESIAN_MONTHS_SHORT.get(cell.target_date.month, ""),
                    "show_month_badge": show_month_badge,
                    "is_today": is_today,
                    "is_elapsed": bool(cell.is_elapsed),
                    "is_before_cutoff": bool(getattr(cell, "is_before_cutoff", False)),
                    "is_after_cutoff": is_after_cutoff,
                    "is_custom_override": is_custom,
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
                    "daily_base_budget": base_val if (period_exists or is_custom) else 0,
                    "closing_rollover": roll_val if period_exists else 0,
                    "reward_spending_today": rew_val,
                    "locked_pocket_spending_today": locked_val,
                    "non_daily_spent": non_daily_val,
                    "non_daily_spent_formatted": format_rupiah(non_daily_val),
                    "has_non_daily": bool(non_daily_val > 0),
                    "has_reward": bool(rew_val > 0),
                    "tx_count": tx_counts.get(iso, 0),
                    "income_count": inc_counts.get(iso, 0),
                }
            )
        weeks_serialized.append(row)
    return weeks_serialized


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
    dynamic_plan = service.get_dynamic_daily_plan(y, m)
    daily = list(snapshot.daily_summaries)

    eff_start = getattr(snapshot.budget_period, "effective_start_date", None)
    eff_end = getattr(snapshot.budget_period, "effective_end_date", None)
    period_start, period_end = resolve_period_date_range(y, m, eff_start, eff_end)
    month_start, month_end = get_month_date_range(y, m)
    is_cross_month = period_start < month_start or period_end > month_end
    active_days_count = max(1, (period_end - period_start).days + 1)

    stats = compute_calendar_month_stats(daily)
    active_daily = [
        d for d in daily if period_start <= d.target_date <= period_end
    ]
    active_weeks_raw = build_period_calendar_weeks_grid(period_start, period_end, active_daily)
    weeks_raw = (
        active_weeks_raw
        if is_cross_month
        else build_calendar_weeks_grid(y, m, daily)
    )

    tx_counts: dict[str, int] = {}
    for tx in snapshot.transactions:
        key = tx.transaction_date.isoformat()
        tx_counts[key] = tx_counts.get(key, 0) + 1

    inc_counts: dict[str, int] = {}
    for inc in snapshot.incomes:
        key = inc.entry_date.isoformat()
        inc_counts[key] = inc_counts.get(key, 0) + 1

    weeks_serialized = _serialize_calendar_weeks(
        weeks_raw,
        period_exists=period_exists,
        ref_date=ref_date,
        tx_counts=tx_counts,
        inc_counts=inc_counts,
        period_start=period_start,
        is_cross_month=is_cross_month,
    )
    active_weeks_serialized = (
        weeks_serialized
        if is_cross_month
        else _serialize_calendar_weeks(
            active_weeks_raw,
            period_exists=period_exists,
            ref_date=ref_date,
            tx_counts=tx_counts,
            inc_counts=inc_counts,
            period_start=period_start,
            is_cross_month=False,
        )
    )
    active_days_list = [
        cell
        for week in active_weeks_serialized
        for cell in week
        if cell is not None
    ]

    focus_date = snapshot.focus_day.target_date if snapshot.focus_day is not None else None
    default_date = resolve_default_calendar_date(
        y,
        m,
        ref_date,
        focus_date,
        start_date=period_start,
        end_date=period_end,
    )

    ms = snapshot.monthly_summary
    saved_allocs = service.list_budget_allocations(y, m)
    all_cats_map = {
        int(c.id): c for c in service.list_categories(active_only=False) if c.id is not None
    }
    daily_budget_total_d = to_money_decimal(ms.monthly_budget) if period_exists else Decimal("0.00")
    daily_spent_d = to_money_decimal(ms.core_budget_expense)
    daily_remaining_d = daily_budget_total_d - daily_spent_d

    non_daily_spent_d = Decimal("0.00")
    non_daily_days_count = 0
    for d_item in active_daily:
        d_rew = to_money_decimal(d_item.reward_spending_today)
        d_lock = to_money_decimal(getattr(d_item, "locked_pocket_spending_today", 0))
        d_nd = d_rew + d_lock
        non_daily_spent_d += d_nd
        if d_nd > Decimal("0.00"):
            non_daily_days_count += 1

    non_daily_budget_total_d = sum(
        (
            to_money_decimal(al.allocated_amount)
            for al in saved_allocs
            if al.category_id is not None
            and getattr(all_cats_map.get(int(al.category_id)), "budget_scope", "daily") == "special"
            and to_money_decimal(al.allocated_amount) > Decimal("0.00")
        ),
        Decimal("0.00"),
    )
    has_non_daily_budget = non_daily_budget_total_d > Decimal("0.00")
    non_daily_rem_d = non_daily_budget_total_d - non_daily_spent_d if has_non_daily_budget else None

    period_scope_summary = {
        "daily_spent": to_money_number(daily_spent_d),
        "daily_spent_formatted": format_rupiah(daily_spent_d),
        "daily_budget_total": to_money_number(daily_budget_total_d),
        "daily_budget_total_formatted": format_rupiah(daily_budget_total_d),
        "daily_remaining": to_money_number(daily_remaining_d),
        "daily_remaining_formatted": format_rupiah(daily_remaining_d),
        "daily_is_over": bool(period_exists and daily_remaining_d < Decimal("0.00")),
        "non_daily_spent": to_money_number(non_daily_spent_d),
        "non_daily_spent_formatted": format_rupiah(non_daily_spent_d),
        "non_daily_budget_total": to_money_number(non_daily_budget_total_d),
        "non_daily_budget_total_formatted": format_rupiah(non_daily_budget_total_d),
        "non_daily_remaining": (
            to_money_number(non_daily_rem_d) if non_daily_rem_d is not None else None
        ),
        "non_daily_remaining_formatted": (
            format_rupiah(non_daily_rem_d) if non_daily_rem_d is not None else ""
        ),
        "non_daily_is_over": bool(
            non_daily_rem_d is not None and non_daily_rem_d < Decimal("0.00")
        ),
        "non_daily_days_count": int(non_daily_days_count),
    }

    return sanitize_payload(
        {
            "year": y,
            "month": m,
            "month_label": format_period_range_short(period_start, period_end),
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "period_range_label": format_period_range_full(period_start, period_end),
            "active_days_count": active_days_count,
            "is_cross_month": is_cross_month,
            "reference_date": ref_date.isoformat(),
            "default_selected_date": default_date.isoformat(),
            "effective_start_date": eff_start.isoformat() if eff_start else None,
            "effective_end_date": eff_end.isoformat() if eff_end else None,
            "period_exists": period_exists,
            "period_closed": bool(snapshot.budget_period.period_closed),
            "weekdays": list(WEEKDAY_SHORT_LABELS),
            "period_scope_summary": period_scope_summary,
            "dynamic_plan": {
                "monthly_budget": dynamic_plan["monthly_budget"],
                "monthly_budget_formatted": format_rupiah(dynamic_plan["monthly_budget"]),
                "default_daily_budget": dynamic_plan["default_daily_budget"],
                "default_daily_budget_formatted": format_rupiah(dynamic_plan["default_daily_budget"]),
                "override_count": int(dynamic_plan["override_count"]),
                "override_total": dynamic_plan["override_total"],
                "override_total_formatted": format_rupiah(dynamic_plan["override_total"]),
                "active_days_count": int(dynamic_plan["active_days_count"]),
                "non_override_active_days": int(dynamic_plan["non_override_active_days"]),
                "remaining_for_non_overrides": dynamic_plan["remaining_for_non_overrides"],
                "remaining_for_non_overrides_formatted": format_rupiah(dynamic_plan["remaining_for_non_overrides"]),
                "auto_rebalanced_daily_amount": dynamic_plan["auto_rebalanced_daily_amount"],
                "auto_rebalanced_daily_formatted": format_rupiah(dynamic_plan["auto_rebalanced_daily_amount"]),
                "total_planned_monthly": dynamic_plan["total_planned_monthly"],
                "is_over_allocated": bool(dynamic_plan["is_over_allocated"]),
                "over_allocated_amount": dynamic_plan["over_allocated_amount"],
                "warning_message": dynamic_plan["warning_message"],
                "overrides": dynamic_plan["overrides"],
            },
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
            "active_weeks": active_weeks_serialized,
            "active_days_list": active_days_list,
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
    if year is not None and month is not None:
        y, m = year, month
    elif year is None and month is None:
        owner = service.find_period_for_date(picked)
        if owner is not None:
            y, m = owner.year, owner.month
        else:
            y, m = picked.year, picked.month
    else:
        y = year if year is not None else picked.year
        m = month if month is not None else picked.month

    ref_date = parse_iso_date(as_of_date, fallback=None, field_name="Tanggal acuan") if as_of_date else None
    _, _, resolved_ref = resolve_period_and_date(service, year=y, month=m, as_of_date=ref_date.isoformat() if ref_date else None)

    period_exists = service.get_budget_period(y, m) is not None
    snapshot = service.get_dashboard_snapshot(y, m, as_of_date=resolved_ref)
    day = next((d for d in snapshot.daily_summaries if d.target_date == picked), None)
    if day is None:
        p_start, p_end = service.get_period_date_range(y, m)
        raise ValidationError(
            f"Tanggal {picked.isoformat()} tidak berada di periode "
            f"{format_period_range_short(p_start, p_end)}."
        )

    status_label, status_code = classify_calendar_day_status(day)
    if not period_exists:
        status_label, status_code = "Belum Diatur", "future"

    is_cutoff_day = bool(
        getattr(day, "is_before_cutoff", False) or getattr(day, "is_after_cutoff", False)
    )
    source_txs = snapshot.transactions
    source_incomes = snapshot.incomes
    if is_cutoff_day:
        other_owner = service.find_period_for_date(picked)
        if other_owner is None or (other_owner.year == y and other_owner.month == m):
            source_txs = service.transaction_repo.list_by_date_range(
                picked, picked, include_deleted=False
            )
            source_incomes = (
                service.income_repo.list_by_date_range(picked, picked, include_deleted=False)
                if service.income_repo is not None
                else []
            )
        else:
            source_txs = []
            source_incomes = []

    day_expenses = []
    daily_expenses = []
    non_daily_expenses = []
    special_day_total_d = Decimal("0.00")
    non_daily_day_total_d = Decimal("0.00")
    for tx in source_txs:
        if tx.transaction_date != picked:
            continue
        is_special_tx = bool(
            tx.is_reward or getattr(tx, "category_budget_scope", "daily") == "special"
        )
        is_non_daily_tx = bool(
            is_special_tx or getattr(tx, "locked_pocket_id", None) is not None
        )
        if is_special_tx and tx.transaction_type == "expense":
            special_day_total_d += to_money_decimal(tx.amount)
        if is_non_daily_tx and tx.transaction_type == "expense":
            non_daily_day_total_d += to_money_decimal(tx.amount)
        item = serialize_transaction(tx)
        item["is_special_budget"] = is_special_tx
        item["special_budget_label"] = "Budget Khusus" if is_special_tx else ""
        item["is_non_daily"] = is_non_daily_tx
        item["scope_label"] = "Non-Harian" if is_non_daily_tx else "Harian"
        day_expenses.append(item)
        if is_non_daily_tx:
            non_daily_expenses.append(item)
        else:
            daily_expenses.append(item)
    day_incomes = [
        serialize_income(inc)
        for inc in source_incomes
        if inc.entry_date == picked
    ]

    is_custom = bool(getattr(day, "is_custom_override", False))
    base_v = to_money_number(day.daily_base_budget) if (period_exists or is_custom) else 0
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
            "year": y,
            "month": m,
            "day_summary": {
                "is_elapsed": bool(day.is_elapsed),
                "is_before_cutoff": bool(getattr(day, "is_before_cutoff", False)),
                "is_after_cutoff": bool(getattr(day, "is_after_cutoff", False)),
                "is_custom_override": is_custom,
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
                "special_budget_spending_today": to_money_number(special_day_total_d),
                "special_budget_spending_formatted": format_rupiah(special_day_total_d),
                "non_daily_spent": to_money_number(non_daily_day_total_d),
                "non_daily_spent_formatted": format_rupiah(non_daily_day_total_d),
                "locked_pocket_spending_today": locked_v,
                "locked_pocket_formatted": format_rupiah(locked_v),
                "closing_rollover": close_roll_v,
                "closing_rollover_formatted": (
                    format_signed_rupiah(close_roll_v) if period_exists else format_rupiah(0)
                ),
                "guardrail_message": sanitize_copy(day.guardrail_message) if day.guardrail_message else None,
            },
            "expenses": day_expenses,
            "daily_expenses": daily_expenses,
            "non_daily_expenses": non_daily_expenses,
            "incomes": day_incomes,
        }
    )


@router.put("/overrides")
def save_calendar_overrides(
    body: DailyOverridesSaveRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    parsed_amt = (
        None
        if (body.reset_to_auto or body.custom_amount is None or str(body.custom_amount).strip() == "")
        else parse_rupiah_input(body.custom_amount, "Jatah harian custom", allow_zero=True)
    )
    plan = service.save_daily_overrides(
        year=body.year,
        month=body.month,
        target_dates=body.dates,
        custom_amount=parsed_amt,
        reset_to_auto=body.reset_to_auto,
        notes=body.notes,
    )
    trigger_sheets_sync_after_write(service, reason="save_daily_overrides")
    return sanitize_payload(
        {
            "ok": True,
            "message": (
                f"Jatah {len(body.dates)} tanggal dikembalikan ke pembagian otomatis."
                if (body.reset_to_auto or parsed_amt is None)
                else f"Jatah custom untuk {len(body.dates)} tanggal tersimpan & sisa hari di-rebalance otomatis."
            ),
            "dynamic_plan": plan,
        }
    )


@router.post("/overrides/preset")
def apply_calendar_override_preset(
    body: DailyOverridePresetRequest,
    service: BudgetControlService = Depends(get_service),
) -> dict:
    wd_amt = (
        None
        if (body.weekday_amount is None or str(body.weekday_amount).strip() == "")
        else parse_rupiah_input(body.weekday_amount, "Jatah Weekday", allow_zero=True)
    )
    we_amt = (
        None
        if (body.weekend_amount is None or str(body.weekend_amount).strip() == "")
        else parse_rupiah_input(body.weekend_amount, "Jatah Weekend", allow_zero=True)
    )
    plan = service.apply_daily_override_preset(
        year=body.year,
        month=body.month,
        preset_type=body.preset_type,
        weekday_amount=wd_amt,
        weekend_amount=we_amt,
    )
    trigger_sheets_sync_after_write(service, reason="save_daily_overrides")
    return sanitize_payload(
        {
            "ok": True,
            "message": (
                "Seluruh jatah custom dikembalikan ke otomatis."
                if body.preset_type == "reset_all"
                else "Pola jatah Weekday & Weekend berhasil diterapkan ke bulan aktif."
            ),
            "dynamic_plan": plan,
        }
    )
