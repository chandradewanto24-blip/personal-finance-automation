"""Mesin perhitungan deterministik untuk daily budget, rollover, mingguan, bulanan, forecast, dan KPI.

Prinsip arsitektur:
- 100% bebas dari ketergantungan Streamlit dan SQLite.
- Deterministik: input yang sama selalu menghasilkan output yang identik.
- Seluruh nominal uang menggunakan integer rupiah (`int`) dan aritmetika rasional
  `Decimal` untuk rasio/persentase guna menghindari anomali floating-point.
- Tidak pernah menghasilkan NaN, Infinity, atau error division-by-zero.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal

from config.settings import (
    ADHERENCE_THRESHOLDS,
    PACING_THRESHOLDS,
    AdherenceThresholds,
    PacingThresholds,
)
from models.domain import (
    BudgetPeriod,
    Category,
    CategoryBreakdownItem,
    DailyBudgetOverride,
    DailyBudgetSummary,
    ForecastSummary,
    KpiMetric,
    KpiReport,
    MonthlyBudgetSummary,
    ProjectionInsights,
    Transaction,
    WeeklyBudgetSummary,
)
from utils.date_utils import (
    get_calendar_weeks_in_month,
    get_days_in_month,
    get_month_date_range,
    get_month_dates,
    get_period_dates,
    get_period_weeks,
    resolve_active_days_count,
    resolve_effective_end_date,
    resolve_effective_start_date,
    resolve_elapsed_days,
    resolve_period_date_range,
)
from utils.formatting import (
    MoneyAmount,
    format_indonesian_date,
    format_pacing_index,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
    round_rupiah_half_up,
    safe_float,
    to_money_decimal,
    to_money_number,
)


def classify_pacing_index(
    pacing_index: Decimal | float | None,
    thresholds: PacingThresholds = PACING_THRESHOLDS,
) -> tuple[str, str]:
    """Mengklasifikasikan Pacing Index menjadi (label Bahasa Indonesia, status_tone).

    Threshold default (bersumber dari `config/settings.py`):
    - <= 0,90             : Lebih Hemat dari Rencana (green)
    - > 0,90 dan <= 1,05  : Sesuai Rencana (green)
    - > 1,05 dan <= 1,20  : Berisiko (yellow)
    - > 1,20              : Keluar Jalur (red)
    """
    if pacing_index is None:
        return thresholds.label_not_started, "neutral"

    value = pacing_index if isinstance(pacing_index, Decimal) else Decimal(str(pacing_index))
    if not value.is_finite():
        return thresholds.label_not_started, "neutral"

    if value <= thresholds.ahead_max:
        return thresholds.label_ahead, "green"
    if value <= thresholds.on_track_max:
        return thresholds.label_on_track, "green"
    if value <= thresholds.at_risk_max:
        return thresholds.label_at_risk, "yellow"
    return thresholds.label_off_track, "red"


def classify_adherence(
    adherence_pct: Decimal | float | None,
    thresholds: AdherenceThresholds = ADHERENCE_THRESHOLDS,
) -> tuple[str, str]:
    """Mengklasifikasikan persentase Daily/Weekly Adherence menjadi (label, status_tone).

    Threshold default (bersumber dari `config/settings.py`):
    - >= 90%              : Sangat Baik (green)
    - >= 80% dan < 90%    : Baik (green)
    - >= 70% dan < 80%    : Perlu Dipantau (yellow)
    - < 70%               : Perlu Tindakan (red)
    """
    if adherence_pct is None:
        return thresholds.label_not_started, "neutral"

    value = adherence_pct if isinstance(adherence_pct, Decimal) else Decimal(str(adherence_pct))
    if not value.is_finite():
        return thresholds.label_not_started, "neutral"

    if value >= thresholds.excellent_min:
        return thresholds.label_excellent, "green"
    if value >= thresholds.good_min:
        return thresholds.label_good, "green"
    if value >= thresholds.monitor_min:
        return thresholds.label_monitor, "yellow"
    return thresholds.label_action_needed, "red"


def _filter_active_month_expenses(
    transactions: list[Transaction],
    year: int,
    month: int,
    *,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> tuple[dict[date, Decimal], dict[date, Decimal], dict[date, Decimal], list[Transaction]]:
    """Mengelompokkan transaksi aktif periode berjalan menjadi eligible, reward, dan pos terkunci."""
    month_start, month_end = get_month_date_range(year, month)
    period_start, period_end = resolve_period_date_range(
        year, month, effective_start_date, effective_end_date
    )
    cross_month = period_start < month_start or period_end > month_end
    range_start = period_start if cross_month else month_start
    range_end = period_end if cross_month else month_end

    eligible_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    reward_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    locked_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    active_month_txs: list[Transaction] = []

    for tx in transactions:
        if tx.deleted_at is not None:
            continue
        if tx.transaction_type != "expense":
            continue
        if tx.transaction_date < range_start or tx.transaction_date > range_end:
            continue

        active_month_txs.append(tx)
        amt = to_money_decimal(tx.amount)
        if tx.is_reward:
            reward_by_day[tx.transaction_date] += amt
        elif (
            getattr(tx, "locked_pocket_id", None) is not None
            or getattr(tx, "category_budget_scope", "daily") == "special"
        ):
            locked_by_day[tx.transaction_date] += amt
        else:
            eligible_by_day[tx.transaction_date] += amt

    return eligible_by_day, reward_by_day, locked_by_day, active_month_txs


def resolve_dynamic_daily_budget_plan(
    period: BudgetPeriod,
    daily_overrides: list[DailyBudgetOverride] | None = None,
) -> dict[str, object]:
    """Menghitung distribusi jatah harian dinamis dengan auto-rebalance agar total periode tetap 100% terjaga."""
    cutoff_start, cutoff_end = resolve_period_date_range(
        period.year,
        period.month,
        getattr(period, "effective_start_date", None),
        getattr(period, "effective_end_date", None),
    )
    active_dates = get_period_dates(cutoff_start, cutoff_end)
    monthly_budget_d = max(Decimal("0.00"), to_money_decimal(period.monthly_budget))
    default_daily_d = max(Decimal("0.00"), to_money_decimal(period.default_daily_budget))

    active_overrides: dict[date, Decimal] = {}
    override_notes: dict[date, str] = {}
    for ov in daily_overrides or []:
        if (
            ov.year == period.year
            and ov.month == period.month
            and cutoff_start <= ov.target_date <= cutoff_end
        ):
            active_overrides[ov.target_date] = max(Decimal("0.00"), to_money_decimal(ov.custom_amount))
            if getattr(ov, "notes", ""):
                override_notes[ov.target_date] = str(ov.notes)

    if not active_overrides:
        daily_base_by_date = {d: default_daily_d for d in active_dates}
        return {
            "daily_base_by_date": daily_base_by_date,
            "override_dates": set(),
            "override_notes": {},
            "override_count": 0,
            "override_total": 0,
            "active_days_count": len(active_dates),
            "non_override_active_days": len(active_dates),
            "remaining_for_non_overrides": to_money_number(monthly_budget_d),
            "auto_rebalanced_daily_amount": to_money_number(default_daily_d),
            "total_planned_monthly": to_money_number(sum(daily_base_by_date.values(), Decimal("0.00"))),
            "is_over_allocated": False,
            "over_allocated_amount": 0,
            "warning_message": None,
        }

    override_dates = set(active_overrides.keys())
    non_override_dates = [d for d in active_dates if d not in active_overrides]
    override_total_d = sum(active_overrides.values(), Decimal("0.00"))
    remaining_d = monthly_budget_d - override_total_d
    is_over_allocated = override_total_d > monthly_budget_d
    over_allocated_d = max(Decimal("0.00"), override_total_d - monthly_budget_d)

    daily_base_by_date: dict[date, Decimal] = {}
    for d in override_dates:
        daily_base_by_date[d] = active_overrides[d]

    auto_rebalanced_base_d = Decimal("0.00")
    if non_override_dates and remaining_d > Decimal("0.00"):
        n_rem = len(non_override_dates)
        if remaining_d == remaining_d.to_integral_value():
            q_int = int(remaining_d) // n_rem
            rem_rp = int(remaining_d) - (q_int * n_rem)
            auto_rebalanced_base_d = Decimal(q_int)
            for idx, d in enumerate(non_override_dates):
                extra = 1 if idx >= (n_rem - rem_rp) else 0
                daily_base_by_date[d] = Decimal(q_int + extra)
        else:
            q_d = (remaining_d / Decimal(n_rem)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
            diff_cents = int(
                ((remaining_d - (q_d * Decimal(n_rem))) * Decimal(100)).to_integral_value(rounding=ROUND_FLOOR)
            )
            auto_rebalanced_base_d = q_d
            for idx, d in enumerate(non_override_dates):
                extra_d = Decimal("0.01") if idx >= (n_rem - diff_cents) else Decimal("0.00")
                daily_base_by_date[d] = q_d + extra_d
    else:
        for d in non_override_dates:
            daily_base_by_date[d] = Decimal("0.00")

    warning_message: str | None = None
    if is_over_allocated:
        warning_message = (
            f"Total jatah custom ({format_rupiah(override_total_d)}) melebihi target bulanan "
            f"({format_rupiah(monthly_budget_d)}) sebesar {format_rupiah(over_allocated_d)}. "
            "Sisa hari otomatis menjadi Rp0 agar batas bulanan tetap terjaga."
        )
    elif len(non_override_dates) == 0 and override_total_d < monthly_budget_d:
        unused_d = monthly_budget_d - override_total_d
        warning_message = (
            f"Seluruh {len(active_dates)} hari aktif dikunci custom; masih ada {format_rupiah(unused_d)} "
            "dari target bulanan yang belum dialokasikan."
        )

    return {
        "daily_base_by_date": daily_base_by_date,
        "override_dates": override_dates,
        "override_notes": override_notes,
        "override_count": len(override_dates),
        "override_total": to_money_number(override_total_d),
        "active_days_count": len(active_dates),
        "non_override_active_days": len(non_override_dates),
        "remaining_for_non_overrides": to_money_number(max(Decimal("0.00"), remaining_d)),
        "auto_rebalanced_daily_amount": to_money_number(auto_rebalanced_base_d),
        "total_planned_monthly": to_money_number(sum(daily_base_by_date.values(), Decimal("0.00"))),
        "is_over_allocated": is_over_allocated,
        "over_allocated_amount": to_money_number(over_allocated_d),
        "warning_message": warning_message,
    }


def calculate_daily_summaries(
    period: BudgetPeriod,
    transactions: list[Transaction],
    as_of_date: date,
    *,
    daily_overrides: list[DailyBudgetOverride] | None = None,
) -> list[DailyBudgetSummary]:
    """Menghitung rangkaian rollover harian untuk periode aktif (termasuk lintas bulan)."""
    month_start, month_end = get_month_date_range(period.year, period.month)
    cutoff_start, cutoff_end = resolve_period_date_range(
        period.year,
        period.month,
        getattr(period, "effective_start_date", None),
        getattr(period, "effective_end_date", None),
    )
    cross_month = cutoff_start < month_start or cutoff_end > month_end

    eligible_by_day, reward_by_day, locked_by_day, _ = _filter_active_month_expenses(
        transactions,
        period.year,
        period.month,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )
    _, period_status = resolve_elapsed_days(
        period.year,
        period.month,
        as_of_date,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )

    dynamic_plan = resolve_dynamic_daily_budget_plan(period, daily_overrides)
    daily_base_by_date: dict[date, Decimal] = dynamic_plan["daily_base_by_date"]  # type: ignore[assignment]
    override_dates: set[date] = dynamic_plan["override_dates"]  # type: ignore[assignment]

    summaries: list[DailyBudgetSummary] = []
    opening_rollover_d = Decimal("0.00")
    cumulative_eligible_d = Decimal("0.00")

    monthly_budget_d = to_money_decimal(period.monthly_budget)
    default_daily_base_d = to_money_decimal(period.default_daily_budget)
    release_pct = int(getattr(period, "rollover_release_percentage", 100))
    raw_cap = getattr(period, "max_daily_rollover_cap", None)
    daily_rollover_cap_d = (
        to_money_decimal(raw_cap)
        if raw_cap is not None and to_money_decimal(raw_cap) > Decimal("0.00")
        else None
    )
    protected_buffer_d = max(
        Decimal("0.00"),
        to_money_decimal(getattr(period, "protected_savings_buffer", 0)),
    )

    iter_dates = (
        get_period_dates(cutoff_start, cutoff_end)
        if cross_month
        else get_month_dates(period.year, period.month)
    )
    for day_date in iter_dates:
        is_before_cutoff = day_date < cutoff_start
        is_after_cutoff = day_date > cutoff_end
        actual_today_d = eligible_by_day.get(day_date, Decimal("0.00"))
        reward_today_d = reward_by_day.get(day_date, Decimal("0.00"))
        locked_today_d = locked_by_day.get(day_date, Decimal("0.00"))
        total_outflow_today_d = actual_today_d + reward_today_d + locked_today_d

        if is_before_cutoff or is_after_cutoff:
            summaries.append(
                DailyBudgetSummary(
                    target_date=day_date,
                    daily_base_budget=0,
                    opening_rollover=0,
                    available_before_monthly_cap=0,
                    monthly_remaining_before_today=to_money_number(monthly_budget_d - cumulative_eligible_d),
                    effective_available_today=0,
                    actual_today=to_money_number(actual_today_d),
                    reward_spending_today=to_money_number(reward_today_d),
                    closing_rollover=0,
                    is_monthly_cap_applied=False,
                    guardrail_message=None,
                    is_elapsed=False,
                    is_adherent=None,
                    status_label=(
                        "Sebelum Mulai / Di-cutoff"
                        if is_before_cutoff
                        else "Setelah Selesai / Di-cutoff"
                    ),
                    status_tone="neutral",
                    total_cash_outflow_today=to_money_number(total_outflow_today_d),
                    usable_opening_rollover=0,
                    rollover_guardrail_applied=False,
                    is_before_cutoff=is_before_cutoff,
                    locked_pocket_spending_today=to_money_number(locked_today_d),
                    is_custom_override=False,
                    is_after_cutoff=is_after_cutoff,
                )
            )
            continue

        daily_base_d = daily_base_by_date.get(day_date, default_daily_base_d)
        is_elapsed = period_status == "past" or (
            period_status == "current" and day_date <= as_of_date
        )

        available_before_cap_d = daily_base_d + opening_rollover_d
        monthly_remaining_before_d = monthly_budget_d - cumulative_eligible_d

        # Phase 2 Rollover Guardrails (hanya membatasi rollover POSITIF; defisit selalu penuh!)
        guardrail_notes: list[str] = []
        if opening_rollover_d > Decimal("0.00"):
            after_protected_d = max(Decimal("0.00"), opening_rollover_d - protected_buffer_d)
            unit = Decimal("1") if after_protected_d == after_protected_d.to_integral_value() else Decimal("0.01")
            released_rollover_d = (
                (after_protected_d * Decimal(release_pct)) / Decimal(100)
            ).quantize(unit, rounding=ROUND_FLOOR)
            if daily_rollover_cap_d is not None:
                usable_opening_d = min(released_rollover_d, daily_rollover_cap_d)
            else:
                usable_opening_d = released_rollover_d

            if usable_opening_d < opening_rollover_d:
                parts: list[str] = []
                if protected_buffer_d > Decimal("0.00"):
                    parts.append(f"protected savings buffer {format_rupiah(protected_buffer_d)}")
                if release_pct < 100:
                    parts.append(f"release {release_pct}%")
                if daily_rollover_cap_d is not None and released_rollover_d > daily_rollover_cap_d:
                    parts.append(f"cap harian {format_rupiah(daily_rollover_cap_d)}")
                guardrail_notes.append(
                    f"Kontrol Rollover Aktif ({', '.join(parts)}): rollover positif "
                    f"{format_rupiah(opening_rollover_d)} dilepas menjadi {format_rupiah(usable_opening_d)}."
                )
        else:
            usable_opening_d = opening_rollover_d

        usable_available_before_monthly_d = daily_base_d + usable_opening_d
        rollover_guardrail_applied = usable_opening_d < opening_rollover_d

        spendable_monthly_remaining_d = monthly_remaining_before_d - protected_buffer_d
        monthly_cap_ceiling_d = max(Decimal("0.00"), spendable_monthly_remaining_d)
        effective_available_d = min(usable_available_before_monthly_d, monthly_cap_ceiling_d)
        is_monthly_cap_applied = usable_available_before_monthly_d > spendable_monthly_remaining_d
        if protected_buffer_d > Decimal("0.00") and usable_available_before_monthly_d > monthly_cap_ceiling_d:
            rollover_guardrail_applied = True

        if is_monthly_cap_applied:
            if monthly_remaining_before_d <= Decimal("0.00"):
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan Aktif: Budget bulanan telah terlampaui sebesar "
                    f"{format_rupiah(abs(monthly_remaining_before_d))}. Available budget hari ini "
                    f"dibatasi menjadi {format_rupiah(effective_available_d)} "
                    f"(nilai rollover sebelum batas: {format_rupiah(available_before_cap_d)})."
                )
            elif protected_buffer_d > Decimal("0.00") and spendable_monthly_remaining_d < monthly_remaining_before_d:
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan & Protected Savings Aktif: Sisa bulanan "
                    f"{format_rupiah(monthly_remaining_before_d)} dikurangi protected buffer "
                    f"{format_rupiah(protected_buffer_d)} menyisakan kapasitas bulanan "
                    f"{format_rupiah(monthly_cap_ceiling_d)}. Available hari ini dibatasi menjadi "
                    f"{format_rupiah(effective_available_d)}."
                )
            else:
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan Aktif: Perhitungan rollover "
                    f"({format_rupiah(available_before_cap_d)}) melebihi sisa budget bulanan "
                    f"({format_rupiah(monthly_remaining_before_d)}). Available budget hari ini "
                    f"dibatasi menjadi {format_rupiah(effective_available_d)}."
                )

        guardrail_message = " ".join(guardrail_notes) if guardrail_notes else None
        closing_rollover_d = available_before_cap_d - actual_today_d

        if not is_elapsed:
            is_adherent: bool | None = None
            status_label = "Belum Berjalan"
            status_tone = "neutral"
        else:
            is_adherent = actual_today_d <= effective_available_d
            if actual_today_d == Decimal("0.00") and is_adherent:
                status_label = "Tanpa Pengeluaran"
                status_tone = "green"
            elif is_adherent and closing_rollover_d >= Decimal("0.00"):
                status_label = "Sesuai Budget"
                status_tone = "green"
            elif is_adherent and closing_rollover_d < Decimal("0.00"):
                status_label = "Pemulihan Defisit"
                status_tone = "yellow"
            else:
                status_label = "Melebihi Budget"
                status_tone = "red"

        summaries.append(
            DailyBudgetSummary(
                target_date=day_date,
                daily_base_budget=to_money_number(daily_base_d),
                opening_rollover=to_money_number(opening_rollover_d),
                available_before_monthly_cap=to_money_number(available_before_cap_d),
                monthly_remaining_before_today=to_money_number(monthly_remaining_before_d),
                effective_available_today=to_money_number(effective_available_d),
                actual_today=to_money_number(actual_today_d),
                reward_spending_today=to_money_number(reward_today_d),
                closing_rollover=to_money_number(closing_rollover_d),
                is_monthly_cap_applied=is_monthly_cap_applied,
                guardrail_message=guardrail_message,
                is_elapsed=is_elapsed,
                is_adherent=is_adherent,
                status_label=status_label,
                status_tone=status_tone,
                total_cash_outflow_today=to_money_number(total_outflow_today_d),
                usable_opening_rollover=to_money_number(usable_opening_d),
                rollover_guardrail_applied=rollover_guardrail_applied,
                is_before_cutoff=False,
                locked_pocket_spending_today=to_money_number(locked_today_d),
                is_custom_override=(day_date in override_dates),
                is_after_cutoff=False,
            )
        )

        opening_rollover_d = closing_rollover_d
        cumulative_eligible_d += actual_today_d

    return summaries


def calculate_weekly_summaries(
    year: int,
    month: int,
    daily_summaries: list[DailyBudgetSummary],
    adherence_thresholds: AdherenceThresholds = ADHERENCE_THRESHOLDS,
) -> list[WeeklyBudgetSummary]:
    """Mengagregasi ringkasan harian ke minggu kalender Senin sampai Minggu dalam periode aktif."""
    by_date = {d.target_date: d for d in daily_summaries}
    month_start, month_end = get_month_date_range(year, month)
    if by_date and (min(by_date.keys()) < month_start or max(by_date.keys()) > month_end):
        week_ranges = get_period_weeks(min(by_date.keys()), max(by_date.keys()))
    else:
        week_ranges = get_calendar_weeks_in_month(year, month)
    weekly_results: list[WeeklyBudgetSummary] = []

    for idx, (week_start, week_end) in enumerate(week_ranges, start=1):
        week_days = [
            by_date[d]
            for d in sorted(by_date.keys())
            if week_start <= d <= week_end
        ]
        if not week_days:
            continue

        days_in_week = len(week_days)
        is_partial_week = days_in_week < 7
        active_week_days = [
            d
            for d in week_days
            if not d.is_before_cutoff and not getattr(d, "is_after_cutoff", False)
        ]
        elapsed_days = [d for d in week_days if d.is_elapsed]
        completed_days_count = len(elapsed_days)
        adherent_days_count = sum(1 for d in elapsed_days if d.is_adherent is True)

        planned_base_d = sum((to_money_decimal(d.daily_base_budget) for d in week_days), Decimal("0.00"))
        opening_rollover_d = (
            to_money_decimal(active_week_days[0].opening_rollover)
            if active_week_days
            else Decimal("0.00")
        )
        total_available_d = planned_base_d + opening_rollover_d
        actual_expenses_d = sum((to_money_decimal(d.actual_today) for d in elapsed_days), Decimal("0.00"))
        reward_expenses_d = sum((to_money_decimal(d.reward_spending_today) for d in elapsed_days), Decimal("0.00"))
        locked_expenses_d = sum((to_money_decimal(d.locked_pocket_spending_today) for d in elapsed_days), Decimal("0.00"))
        total_cash_outflow_d = actual_expenses_d + reward_expenses_d + locked_expenses_d
        closing_rollover_d = (
            to_money_decimal(elapsed_days[-1].closing_rollover) if elapsed_days else opening_rollover_d
        )
        variance_d = total_available_d - actual_expenses_d

        if completed_days_count == 0:
            adherence_pct: float | None = None
            status_label = adherence_thresholds.label_not_started
            status_tone = "neutral"
        else:
            adherence_decimal = (
                Decimal(adherent_days_count) * Decimal(100)
            ) / Decimal(completed_days_count)
            adherence_pct = safe_float(round(adherence_decimal, 2))
            if variance_d < Decimal("0.00"):
                status_label = "Melebihi Budget"
                status_tone = "red"
            else:
                status_label, status_tone = classify_adherence(
                    adherence_decimal, adherence_thresholds
                )

        weekly_results.append(
            WeeklyBudgetSummary(
                week_number=idx,
                start_date=week_start,
                end_date=week_end,
                days_in_week=days_in_week,
                is_partial_week=is_partial_week,
                completed_days_count=completed_days_count,
                adherent_days_count=adherent_days_count,
                planned_base_budget=to_money_number(planned_base_d),
                opening_rollover=to_money_number(opening_rollover_d),
                total_available=to_money_number(total_available_d),
                actual_expenses=to_money_number(actual_expenses_d),
                closing_rollover=to_money_number(closing_rollover_d),
                variance=to_money_number(variance_d),
                adherence_percentage=adherence_pct,
                status_label=status_label,
                status_tone=status_tone,
                reward_expenses=to_money_number(reward_expenses_d),
                total_cash_outflow=to_money_number(total_cash_outflow_d),
                locked_pocket_expenses=to_money_number(locked_expenses_d),
            )
        )

    return weekly_results


def calculate_forecast(
    period: BudgetPeriod,
    daily_summaries: list[DailyBudgetSummary],
    as_of_date: date,
) -> ForecastSummary:
    """Menghitung proyeksi pengeluaran akhir periode secara deterministik dan aman."""
    month_start, month_end = get_month_date_range(period.year, period.month)
    cutoff_start, cutoff_end = resolve_period_date_range(
        period.year,
        period.month,
        getattr(period, "effective_start_date", None),
        getattr(period, "effective_end_date", None),
    )
    cross_month = cutoff_start < month_start or cutoff_end > month_end
    active_days = resolve_active_days_count(period.year, period.month, cutoff_start, cutoff_end)
    total_days = active_days if cross_month else get_days_in_month(period.year, period.month)
    elapsed_days, period_status = resolve_elapsed_days(
        period.year,
        period.month,
        as_of_date,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )
    remaining_days = max(0, active_days - elapsed_days)

    monthly_budget_d = to_money_decimal(period.monthly_budget)
    actual_to_date_d = sum(
        (to_money_decimal(d.actual_today) for d in daily_summaries if d.is_elapsed),
        Decimal("0.00"),
    )
    actual_to_date = to_money_number(actual_to_date_d)

    if elapsed_days == 0:
        return ForecastSummary(
            reference_date=as_of_date,
            period_status=period_status,
            total_days_in_month=total_days,
            elapsed_days=0,
            remaining_days=active_days,
            actual_to_date=0,
            average_daily_spending=0,
            projected_end_of_month_spending=0,
            projected_surplus_or_deficit=to_money_number(monthly_budget_d),
            is_projected_deficit=False,
            status_label="Belum Dimulai",
            status_tone="neutral",
            explanation=(
                "Periode efektif bulan ini belum dimulai pada tanggal referensi. "
                "Proyeksi akan dihitung setelah hari aktif pertama berjalan."
            ),
        )

    avg_exact = actual_to_date_d / Decimal(elapsed_days)
    is_whole_inputs = actual_to_date_d == actual_to_date_d.to_integral_value() and monthly_budget_d == monthly_budget_d.to_integral_value()
    average_daily = round_rupiah_half_up(avg_exact) if is_whole_inputs else to_money_number(avg_exact)

    if period_status == "past" or remaining_days == 0:
        projected_eom_d = actual_to_date_d
    elif is_whole_inputs:
        projected_eom_d = Decimal(round_rupiah_half_up(avg_exact * Decimal(active_days)))
    else:
        projected_eom_d = to_money_decimal(avg_exact * Decimal(active_days))

    projected_eom = to_money_number(projected_eom_d)
    projected_variance_d = monthly_budget_d - projected_eom_d
    projected_variance = to_money_number(projected_variance_d)
    is_deficit = projected_variance_d < Decimal("0.00")

    if actual_to_date_d == Decimal("0.00"):
        status_label = "Belum Ada Pengeluaran"
        status_tone = "green"
        explanation = (
            f"Belum terdapat pengeluaran hingga hari ke-{elapsed_days}. "
            f"Proyeksi akhir bulan saat ini Rp0 dengan proyeksi surplus "
            f"{format_rupiah(monthly_budget_d)}."
        )
    elif not is_deficit:
        utilization_projected = projected_eom_d / monthly_budget_d
        if utilization_projected <= Decimal("0.90"):
            status_label = "Proyeksi Surplus Sehat"
        else:
            status_label = "Proyeksi Sesuai Budget"
        status_tone = "green"
        explanation = (
            f"Dengan rata-rata belanja {format_rupiah(average_daily)}/hari selama "
            f"{elapsed_days} hari berjalan, pengeluaran akhir bulan diproyeksikan "
            f"{format_rupiah(projected_eom)} (proyeksi surplus {format_rupiah(projected_variance)})."
        )
    else:
        deficit_ratio = abs(projected_variance_d) / monthly_budget_d
        if deficit_ratio <= Decimal("0.10"):
            status_label = "Proyeksi Defisit (Berisiko)"
            status_tone = "yellow"
        else:
            status_label = "Proyeksi Defisit (Keluar Jalur)"
            status_tone = "red"
        explanation = (
            f"Dengan laju belanja rata-rata {format_rupiah(average_daily)}/hari, "
            f"pengeluaran akhir bulan diproyeksikan {format_rupiah(projected_eom)} "
            f"(proyeksi defisit {format_rupiah(abs(projected_variance_d))})."
        )

    return ForecastSummary(
        reference_date=as_of_date,
        period_status=period_status,
        total_days_in_month=total_days,
        elapsed_days=elapsed_days,
        remaining_days=remaining_days,
        actual_to_date=actual_to_date,
        average_daily_spending=average_daily,
        projected_end_of_month_spending=projected_eom,
        projected_surplus_or_deficit=projected_variance,
        is_projected_deficit=is_deficit,
        status_label=status_label,
        status_tone=status_tone,
        explanation=explanation,
    )


def calculate_monthly_summary(
    period: BudgetPeriod,
    daily_summaries: list[DailyBudgetSummary],
    weekly_summaries: list[WeeklyBudgetSummary],
    forecast: ForecastSummary,
    active_transaction_count: int,
    as_of_date: date,
    *,
    pacing_thresholds: PacingThresholds = PACING_THRESHOLDS,
    adherence_thresholds: AdherenceThresholds = ADHERENCE_THRESHOLDS,
    total_cash_inflow: MoneyAmount = 0,
) -> MonthlyBudgetSummary:
    """Menghitung seluruh agregasi periode, pacing index, required daily limit, dan adherence."""
    month_start, month_end = get_month_date_range(period.year, period.month)
    cutoff_start, cutoff_end = resolve_period_date_range(
        period.year,
        period.month,
        getattr(period, "effective_start_date", None),
        getattr(period, "effective_end_date", None),
    )
    cross_month = cutoff_start < month_start or cutoff_end > month_end
    active_days = resolve_active_days_count(period.year, period.month, cutoff_start, cutoff_end)
    total_days = active_days if cross_month else get_days_in_month(period.year, period.month)
    elapsed_days, period_status = resolve_elapsed_days(
        period.year,
        period.month,
        as_of_date,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )
    remaining_days = max(0, active_days - elapsed_days)

    monthly_budget_d = to_money_decimal(period.monthly_budget)
    elapsed_daily = [d for d in daily_summaries if d.is_elapsed]
    expenses_to_date_d = sum((to_money_decimal(d.actual_today) for d in elapsed_daily), Decimal("0.00"))
    reward_expenses_to_date_d = sum((to_money_decimal(d.reward_spending_today) for d in elapsed_daily), Decimal("0.00"))
    locked_expenses_d = sum(
        (
            to_money_decimal(d.locked_pocket_spending_today)
            for d in daily_summaries
            if period_status != "future" and d.target_date <= as_of_date
        ),
        Decimal("0.00"),
    )
    remaining_budget_d = monthly_budget_d - expenses_to_date_d

    budget_utilization_dec = (
        (expenses_to_date_d * Decimal(100)) / monthly_budget_d
        if monthly_budget_d > Decimal("0.00")
        else Decimal("0")
    )
    time_elapsed_dec = (
        (Decimal(elapsed_days) * Decimal(100)) / Decimal(active_days)
        if active_days > 0
        else Decimal("0")
    )

    if elapsed_days == 0 or time_elapsed_dec == 0 or monthly_budget_d <= Decimal("0.00"):
        pacing_decimal: Decimal | None = None
        pacing_index_float: float | None = None
    else:
        pacing_decimal = (expenses_to_date_d * Decimal(active_days)) / (
            monthly_budget_d * Decimal(elapsed_days)
        )
        pacing_index_float = safe_float(round(pacing_decimal, 4))

    pacing_label, pacing_tone = classify_pacing_index(pacing_decimal, pacing_thresholds)

    if remaining_days <= 0:
        required_daily_limit: MoneyAmount | None = None
    elif remaining_budget_d <= Decimal("0.00"):
        required_daily_limit = 0
    elif remaining_budget_d == remaining_budget_d.to_integral_value():
        required_daily_limit = int(remaining_budget_d) // remaining_days
    else:
        required_daily_limit = to_money_number(
            (remaining_budget_d / Decimal(remaining_days)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
        )

    accumulated_rollover = to_money_number(elapsed_daily[-1].closing_rollover) if elapsed_daily else 0

    adherent_days_count = sum(1 for d in elapsed_daily if d.is_adherent is True)
    if elapsed_days == 0:
        daily_adherence_dec: Decimal | None = None
        daily_adherence_float: float | None = None
    else:
        daily_adherence_dec = (
            Decimal(adherent_days_count) * Decimal(100)
        ) / Decimal(elapsed_days)
        daily_adherence_float = safe_float(round(daily_adherence_dec, 2))

    daily_adh_label, daily_adh_tone = classify_adherence(
        daily_adherence_dec, adherence_thresholds
    )

    evaluated_weeks = [w for w in weekly_summaries if w.completed_days_count > 0]
    if not evaluated_weeks:
        weekly_adherence_dec: Decimal | None = None
        weekly_adherence_float: float | None = None
    else:
        latest_week = evaluated_weeks[-1]
        weekly_adherence_dec = (
            Decimal(latest_week.adherent_days_count) * Decimal(100)
        ) / Decimal(latest_week.completed_days_count)
        weekly_adherence_float = safe_float(round(weekly_adherence_dec, 2))

    weekly_adh_label, weekly_adh_tone = classify_adherence(
        weekly_adherence_dec, adherence_thresholds
    )

    total_outflow_d = expenses_to_date_d + reward_expenses_to_date_d + locked_expenses_d
    clean_inflow_d = to_money_decimal(total_cash_inflow)
    net_cash_flow_d = clean_inflow_d - total_outflow_d

    expenses_to_date = to_money_number(expenses_to_date_d)
    reward_expenses_to_date = to_money_number(reward_expenses_to_date_d)

    return MonthlyBudgetSummary(
        year=period.year,
        month=period.month,
        reference_date=as_of_date,
        period_status=period_status,
        monthly_budget=to_money_number(monthly_budget_d),
        default_daily_budget=to_money_number(period.default_daily_budget),
        expenses_to_date=expenses_to_date,
        reward_expenses_to_date=reward_expenses_to_date,
        remaining_budget=to_money_number(remaining_budget_d),
        budget_utilization_pct=safe_float(round(budget_utilization_dec, 2)),
        total_days_in_month=total_days,
        elapsed_days=elapsed_days,
        remaining_days=remaining_days,
        time_elapsed_pct=safe_float(round(time_elapsed_dec, 2)),
        pacing_index=pacing_index_float,
        pacing_status_label=pacing_label,
        pacing_status_tone=pacing_tone,
        average_daily_spending=forecast.average_daily_spending,
        required_daily_spending_limit=required_daily_limit,
        projected_end_of_month_spending=forecast.projected_end_of_month_spending,
        projected_surplus_or_deficit=forecast.projected_surplus_or_deficit,
        accumulated_rollover=accumulated_rollover,
        adherent_days_count=adherent_days_count,
        daily_adherence_pct=daily_adherence_float,
        daily_adherence_status_label=daily_adh_label,
        daily_adherence_status_tone=daily_adh_tone,
        weekly_adherence_pct=weekly_adherence_float,
        weekly_adherence_status_label=weekly_adh_label,
        weekly_adherence_status_tone=weekly_adh_tone,
        active_transaction_count=active_transaction_count,
        core_budget_expense=expenses_to_date,
        reward_expense=reward_expenses_to_date,
        total_cash_outflow=to_money_number(total_outflow_d),
        total_cash_inflow=to_money_number(clean_inflow_d),
        net_cash_flow=to_money_number(net_cash_flow_d),
        effective_start_date=cutoff_start,
        active_days_in_month=active_days,
        locked_pocket_expense=to_money_number(locked_expenses_d),
        effective_end_date=cutoff_end,
    )


def build_kpi_report(
    monthly: MonthlyBudgetSummary,
    forecast: ForecastSummary,
) -> KpiReport:
    """Menyusun laporan 8 KPI budgeting utama beserta status, penjelasan, dan formula."""
    # 1. Budget utilization
    if monthly.budget_utilization_pct > 100.0:
        util_label, util_tone = "Melampaui Budget", "red"
    elif monthly.budget_utilization_pct >= 85.0:
        util_label, util_tone = "Mendekati Batas", "yellow"
    else:
        util_label, util_tone = "Terkendali", "green"

    kpi_utilization = KpiMetric(
        key="budget_utilization",
        label="Budget Utilization",
        raw_value=monthly.budget_utilization_pct,
        formatted_value=format_percentage(monthly.budget_utilization_pct),
        status_label=util_label,
        status_tone=util_tone,
        explanation=(
            f"Pengeluaran eligible sebesar {format_rupiah(monthly.expenses_to_date)} dari "
            f"monthly budget {format_rupiah(monthly.monthly_budget)}."
        ),
        formula="(eligible_expenses_to_date / monthly_budget) × 100%",
    )

    # 2. Time elapsed
    period_label_map = {
        "past": "Bulan Selesai",
        "current": "Bulan Berjalan",
        "future": "Belum Dimulai",
    }
    kpi_time = KpiMetric(
        key="time_elapsed",
        label="Time Elapsed",
        raw_value=monthly.time_elapsed_pct,
        formatted_value=format_percentage(monthly.time_elapsed_pct),
        status_label=period_label_map.get(monthly.period_status, "Aktif"),
        status_tone="neutral",
        explanation=(
            f"{monthly.elapsed_days} dari {monthly.total_days_in_month} hari kalender "
            f"telah berjalan (sisa {monthly.remaining_days} hari)."
        ),
        formula="(elapsed_days / total_days_in_month) × 100%",
    )

    # 3. Pacing index
    kpi_pacing = KpiMetric(
        key="pacing_index",
        label="Pacing Index",
        raw_value=monthly.pacing_index,
        formatted_value=format_pacing_index(monthly.pacing_index, empty_label="Belum Dimulai"),
        status_label=monthly.pacing_status_label,
        status_tone=monthly.pacing_status_tone,
        explanation=(
            "Perbandingan laju serapan budget terhadap porsi waktu bulan yang telah berlalu."
            if monthly.pacing_index is not None
            else "Pacing Index belum dapat dihitung karena periode belum dimulai."
        ),
        formula="budget_utilization_pct / time_elapsed_pct",
    )

    # 4. Daily adherence
    kpi_daily_adh = KpiMetric(
        key="daily_adherence",
        label="Daily Adherence",
        raw_value=monthly.daily_adherence_pct,
        formatted_value=format_percentage(
            monthly.daily_adherence_pct, empty_label="Belum Dimulai"
        ),
        status_label=monthly.daily_adherence_status_label,
        status_tone=monthly.daily_adherence_status_tone,
        explanation=(
            f"{monthly.adherent_days_count} dari {monthly.elapsed_days} hari berjalan "
            f"berada di bawah atau sama dengan effective available budget."
            if monthly.elapsed_days > 0
            else "Belum ada hari berjalan yang dinilai pada periode ini."
        ),
        formula="(completed_days_with_actual_<=_effective_available / elapsed_days) × 100%",
    )

    # 5. Weekly adherence
    kpi_weekly_adh = KpiMetric(
        key="weekly_adherence",
        label="Weekly Adherence",
        raw_value=monthly.weekly_adherence_pct,
        formatted_value=format_percentage(
            monthly.weekly_adherence_pct, empty_label="Belum Dimulai"
        ),
        status_label=monthly.weekly_adherence_status_label,
        status_tone=monthly.weekly_adherence_status_tone,
        explanation=(
            "Kepatuhan harian pada minggu aktif terbaru berdasarkan kalender Senin sampai Minggu."
            if monthly.weekly_adherence_pct is not None
            else "Belum ada minggu dengan hari berjalan pada periode ini."
        ),
        formula="(completed_adherent_days_in_week / completed_days_in_week) × 100%",
    )

    # 6. Forecast variance
    fv_label = (
        f"Proyeksi Defisit {format_rupiah(abs(to_money_decimal(forecast.projected_surplus_or_deficit)))}"
        if forecast.is_projected_deficit
        else f"Proyeksi Surplus {format_rupiah(forecast.projected_surplus_or_deficit)}"
    )
    kpi_forecast_var = KpiMetric(
        key="forecast_variance",
        label="Forecast Variance",
        raw_value=forecast.projected_surplus_or_deficit,
        formatted_value=format_signed_rupiah(forecast.projected_surplus_or_deficit),
        status_label=forecast.status_label,
        status_tone=forecast.status_tone,
        explanation=f"{fv_label}. {forecast.explanation}",
        formula="monthly_budget - (average_daily_spending × total_days_in_month)",
    )

    # 7. Remaining monthly budget
    rem_d = to_money_decimal(monthly.remaining_budget)
    mb_d = to_money_decimal(monthly.monthly_budget)
    if rem_d < Decimal("0.00"):
        rem_label, rem_tone = "Defisit Bulanan", "red"
    elif rem_d <= (mb_d * Decimal("0.15")):
        rem_label, rem_tone = "Sisa Menipis", "yellow"
    else:
        rem_label, rem_tone = "Tersedia", "green"

    kpi_remaining = KpiMetric(
        key="remaining_monthly_budget",
        label="Remaining Monthly Budget",
        raw_value=monthly.remaining_budget,
        formatted_value=format_rupiah(monthly.remaining_budget),
        status_label=rem_label,
        status_tone=rem_tone,
        explanation=(
            f"Sisa budget bulanan setelah dikurangi pengeluaran eligible "
            f"{format_rupiah(monthly.expenses_to_date)}."
        ),
        formula="monthly_budget - eligible_monthly_expenses",
    )

    # 8. Closing rollover
    roll_d = to_money_decimal(monthly.accumulated_rollover)
    if roll_d > Decimal("0.00"):
        roll_label, roll_tone = "Buffer Positif", "green"
    elif roll_d == Decimal("0.00"):
        roll_label, roll_tone = "Seimbang", "neutral"
    else:
        roll_label, roll_tone = "Defisit Penutupan", "red"

    kpi_rollover = KpiMetric(
        key="closing_rollover",
        label="Saldo Rollover Penutupan",
        raw_value=monthly.accumulated_rollover,
        formatted_value=format_signed_rupiah(monthly.accumulated_rollover),
        status_label=roll_label,
        status_tone=roll_tone,
        explanation=(
            "Saldo rollover penutupan (buffer + atau defisit -) pada hari berjalan terakhir yang diteruskan ke hari berikutnya (bukan penjumlahan rollover harian)."
        ),
        formula="closing_rollover hari berjalan terakhir (= available_before_monthly_cap - actual_today)",
    )

    return KpiReport(
        budget_utilization=kpi_utilization,
        time_elapsed=kpi_time,
        pacing_index=kpi_pacing,
        daily_adherence=kpi_daily_adh,
        weekly_adherence=kpi_weekly_adh,
        forecast_variance=kpi_forecast_var,
        remaining_monthly_budget=kpi_remaining,
        closing_rollover=kpi_rollover,
    )


def calculate_category_breakdown(
    transactions: list[Transaction],
    year: int,
    month: int,
    as_of_date: date,
    *,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> list[CategoryBreakdownItem]:
    """Menghitung distribusi pengeluaran eligible periode (termasuk lintas bulan) per kategori."""
    cutoff_start, cutoff_end = resolve_period_date_range(
        year, month, effective_start_date, effective_end_date
    )
    _, period_status = resolve_elapsed_days(
        year,
        month,
        as_of_date,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )

    totals: dict[tuple[int | None, str], Decimal] = defaultdict(lambda: Decimal("0.00"))
    counts: dict[tuple[int | None, str], int] = defaultdict(int)

    for tx in transactions:
        if (
            tx.deleted_at is not None
            or tx.transaction_type != "expense"
            or tx.is_reward
            or getattr(tx, "locked_pocket_id", None) is not None
            or getattr(tx, "category_budget_scope", "daily") == "special"
        ):
            continue
        if tx.transaction_date < cutoff_start or tx.transaction_date > cutoff_end:
            continue
        if period_status == "current" and tx.transaction_date > as_of_date:
            continue
        if period_status == "future":
            continue

        cat_label = tx.category_name if tx.category_name else "Tanpa Kategori"
        key = (tx.category_id, cat_label)
        totals[key] += to_money_decimal(tx.amount)
        counts[key] += 1

    grand_total_d = sum(totals.values(), Decimal("0.00"))
    items: list[CategoryBreakdownItem] = []
    for (cat_id, cat_name), amount_d in sorted(
        totals.items(), key=lambda kv: (-kv[1], kv[0][1])
    ):
        pct = (
            safe_float(round((amount_d * Decimal(100)) / grand_total_d, 2))
            if grand_total_d > Decimal("0.00")
            else 0.0
        )
        items.append(
            CategoryBreakdownItem(
                category_id=cat_id,
                category_name=cat_name,
                total_amount=to_money_number(amount_d),
                transaction_count=counts[(cat_id, cat_name)],
                percentage_of_expenses=pct,
            )
        )
    return items


def calculate_projection_insights(
    period: BudgetPeriod,
    daily_summaries: list[DailyBudgetSummary],
    monthly_summary: MonthlyBudgetSummary,
    forecast: ForecastSummary,
    as_of_date: date,
) -> ProjectionInsights:
    """Menghitung analitik proyeksi otomatis bulan ini untuk Dashboard Mode Harian."""
    cutoff_start = resolve_effective_start_date(
        period.year, period.month, getattr(period, "effective_start_date", None)
    )
    cutoff_end = resolve_effective_end_date(
        period.year,
        period.month,
        getattr(period, "effective_end_date", None),
        effective_start_date=cutoff_start,
    )
    active_days = resolve_active_days_count(period.year, period.month, cutoff_start, cutoff_end)
    elapsed_days, period_status = resolve_elapsed_days(
        period.year,
        period.month,
        as_of_date,
        effective_start_date=cutoff_start,
        effective_end_date=cutoff_end,
    )
    remaining_days = max(0, active_days - elapsed_days)

    monthly_budget_d = to_money_decimal(period.monthly_budget)
    base_daily_d = max(Decimal("1.00"), to_money_decimal(period.default_daily_budget))
    remaining_budget_d = to_money_decimal(monthly_summary.remaining_budget)
    burn_rate_daily_d = to_money_decimal(forecast.average_daily_spending)
    burn_rate_daily = to_money_number(burn_rate_daily_d)
    burn_rate_pct = safe_float(
        round((burn_rate_daily_d * Decimal(100)) / base_daily_d, 1)
    )

    if period_status == "future" or elapsed_days == 0:
        return ProjectionInsights(
            period_status="future",
            remaining_days=active_days,
            adaptive_daily_safe_limit=to_money_number(period.default_daily_budget),
            delta_vs_base_daily=0,
            burn_rate_daily=0,
            burn_rate_pct_of_base=0.0,
            outcome_status="not_started",
            outcome_tone="neutral",
            outcome_label="Belum Dimulai",
            estimated_depletion_date=None,
            days_until_depleted=None,
            projected_end_balance=to_money_number(monthly_budget_d),
            headline="Periode efektif bulan ini belum dimulai",
            detail=(
                f"Target budget {format_rupiah(monthly_budget_d)} siap dipakai dengan "
                f"jatah dasar {format_rupiah(period.default_daily_budget)}/hari."
            ),
        )

    if remaining_days > 0:
        if remaining_budget_d <= Decimal("0.00"):
            adaptive_safe_d = Decimal("0.00")
        elif remaining_budget_d == remaining_budget_d.to_integral_value():
            adaptive_safe_d = Decimal(int(remaining_budget_d) // remaining_days)
        else:
            adaptive_safe_d = (remaining_budget_d / Decimal(remaining_days)).quantize(
                Decimal("0.01"), rounding=ROUND_FLOOR
            )
    else:
        adaptive_safe_d = max(Decimal("0.00"), remaining_budget_d)

    adaptive_safe = to_money_number(adaptive_safe_d)
    delta_vs_base = to_money_number(adaptive_safe_d - to_money_decimal(period.default_daily_budget))

    if period_status == "past":
        if remaining_budget_d >= Decimal("0.00"):
            return ProjectionInsights(
                period_status="past",
                remaining_days=0,
                adaptive_daily_safe_limit=0,
                delta_vs_base_daily=0,
                burn_rate_daily=burn_rate_daily,
                burn_rate_pct_of_base=burn_rate_pct,
                outcome_status="completed",
                outcome_tone="green",
                outcome_label="Selesai Surplus",
                estimated_depletion_date=None,
                days_until_depleted=None,
                projected_end_balance=to_money_number(remaining_budget_d),
                headline=f"Bulan selesai dengan surplus {format_rupiah(remaining_budget_d)}",
                detail=(
                    f"Rata-rata belanja {format_rupiah(burn_rate_daily)}/hari "
                    f"({burn_rate_pct:.0f}% dari jatah dasar {format_rupiah(base_daily_d)})."
                ),
            )
        return ProjectionInsights(
            period_status="past",
            remaining_days=0,
            adaptive_daily_safe_limit=0,
            delta_vs_base_daily=to_money_number(-base_daily_d),
            burn_rate_daily=burn_rate_daily,
            burn_rate_pct_of_base=burn_rate_pct,
            outcome_status="depleted",
            outcome_tone="red",
            outcome_label="Lewat Budget",
            estimated_depletion_date=None,
            days_until_depleted=0,
            projected_end_balance=to_money_number(remaining_budget_d),
            headline=f"Bulan selesai lewat target {format_rupiah(abs(remaining_budget_d))}",
            detail=(
                f"Rata-rata belanja {format_rupiah(burn_rate_daily)}/hari melampaui "
                f"budget bulanan {format_rupiah(monthly_budget_d)}."
            ),
        )

    # Bulan berjalan ("current")
    if remaining_budget_d <= Decimal("0.00"):
        cum_d = Decimal("0.00")
        crossed_date = as_of_date
        for d in daily_summaries:
            if not d.is_elapsed:
                break
            cum_d += to_money_decimal(d.actual_today)
            if cum_d >= monthly_budget_d:
                crossed_date = d.target_date
                break
        return ProjectionInsights(
            period_status="current",
            remaining_days=remaining_days,
            adaptive_daily_safe_limit=0,
            delta_vs_base_daily=to_money_number(-base_daily_d),
            burn_rate_daily=burn_rate_daily,
            burn_rate_pct_of_base=burn_rate_pct,
            outcome_status="depleted",
            outcome_tone="red",
            outcome_label="Budget Sudah Habis",
            estimated_depletion_date=crossed_date,
            days_until_depleted=0,
            projected_end_balance=to_money_number(forecast.projected_surplus_or_deficit),
            headline=f"Budget habis sejak {format_indonesian_date(crossed_date)}",
            detail=(
                f"Total belanja sudah mencapai {format_rupiah(monthly_summary.expenses_to_date)} "
                f"dari target {format_rupiah(monthly_budget_d)}. Sisa {remaining_days} hari bulan ini perlu rem penuh."
            ),
        )

    if not forecast.is_projected_deficit:
        proj_surplus_d = to_money_decimal(forecast.projected_surplus_or_deficit)
        proj_surplus = to_money_number(proj_surplus_d)
        tone = "green"
        label = "Estimasi Surplus" if proj_surplus_d > Decimal("0.00") else "Pas Target"
        headline = (
            f"Akhir bulan bakal surplus sekitar {format_rupiah(proj_surplus)}"
            if proj_surplus_d > Decimal("0.00")
            else "Akhir bulan diperkirakan pas sesuai target"
        )
        if remaining_days > 0:
            detail = (
                f"Dengan laju {format_rupiah(burn_rate_daily)}/hari, jatah amanmu untuk "
                f"{remaining_days} hari tersisa adalah {format_rupiah(adaptive_safe)}/hari."
            )
        else:
            detail = (
                f"Hari terakhir bulan ini, sisa amanmu masih {format_rupiah(remaining_budget_d)}."
            )
        return ProjectionInsights(
            period_status="current",
            remaining_days=remaining_days,
            adaptive_daily_safe_limit=adaptive_safe,
            delta_vs_base_daily=delta_vs_base,
            burn_rate_daily=burn_rate_daily,
            burn_rate_pct_of_base=burn_rate_pct,
            outcome_status="surplus",
            outcome_tone=tone,
            outcome_label=label,
            estimated_depletion_date=None,
            days_until_depleted=None,
            projected_end_balance=proj_surplus,
            headline=headline,
            detail=detail,
        )

    # Proyeksi defisit: hitung tanggal perkiraan budget habis dengan ritme saat ini
    avg_exact = to_money_decimal(monthly_summary.expenses_to_date) / Decimal(elapsed_days)
    if avg_exact > Decimal("0.00"):
        runway_days = int((remaining_budget_d / avg_exact).to_integral_value(rounding=ROUND_FLOOR))
        days_left_until_zero = max(1, runway_days)
        est_date = min(cutoff_end, as_of_date + timedelta(days=days_left_until_zero))
    else:
        days_left_until_zero = None
        est_date = None

    deficit_abs_d = abs(to_money_decimal(forecast.projected_surplus_or_deficit))
    deficit_ratio = deficit_abs_d / max(Decimal("1.00"), monthly_budget_d)
    tone = "yellow" if deficit_ratio <= Decimal("0.12") else "red"
    date_text = format_indonesian_date(est_date) if est_date is not None else "akhir bulan"
    return ProjectionInsights(
        period_status="current",
        remaining_days=remaining_days,
        adaptive_daily_safe_limit=adaptive_safe,
        delta_vs_base_daily=delta_vs_base,
        burn_rate_daily=burn_rate_daily,
        burn_rate_pct_of_base=burn_rate_pct,
        outcome_status="depleting",
        outcome_tone=tone,
        outcome_label=f"Habis sekitar tgl {est_date.day}" if est_date else "Berisiko Defisit",
        estimated_depletion_date=est_date,
        days_until_depleted=days_left_until_zero,
        projected_end_balance=to_money_number(-deficit_abs_d),
        headline=f"Dengan ritme sekarang, budget diperkirakan habis {date_text}",
        detail=(
            f"Kecepatan belanja {format_rupiah(burn_rate_daily)}/hari terlalu cepat. "
            f"Turunkan ke maksimal {format_rupiah(adaptive_safe)}/hari untuk {remaining_days} hari tersisa "
            f"supaya akhir bulan tetap aman."
        ),
    )


def _normalize_weights_to_100(weights: dict[int, int]) -> dict[int, int]:
    """Mengonversi bobot integer positif menjadi persentase integer yang jumlahnya tepat 100%."""
    if not weights:
        return {}
    total_w = sum(max(0, w) for w in weights.values())
    cat_ids = list(weights.keys())
    if total_w <= 0:
        base = 100 // len(cat_ids)
        rem = 100 - base * len(cat_ids)
        return {cid: base + (1 if idx < rem else 0) for idx, cid in enumerate(cat_ids)}

    exact = {cid: (Decimal(max(0, weights[cid])) * Decimal(100)) / Decimal(total_w) for cid in cat_ids}
    floored = {cid: int(val.to_integral_value(rounding=ROUND_FLOOR)) for cid, val in exact.items()}
    remainder = 100 - sum(floored.values())
    ranked = sorted(cat_ids, key=lambda cid: (exact[cid] - floored[cid], weights[cid]), reverse=True)
    for cid in ranked[: max(0, remainder)]:
        floored[cid] += 1
    return floored


def build_allocation_presets(
    categories: list[Category],
    history_totals_by_cat_id: dict[int, int],
) -> dict[str, dict[str, object]]:
    """Menghasilkan preset rekomendasi cepat Visual Budget Planner (50/30/20, Mode Hemat, Bagi Rata, Riwayat).

    Kategori 'Reward Pribadi' diset 0% karena dana reward dicatat terpisah dari budget harian.
    """
    eligible = [c for c in categories if c.id is not None and c.is_active and c.name.lower() != "reward pribadi"]
    if not eligible:
        eligible = [c for c in categories if c.id is not None and c.is_active]

    if not eligible:
        return {}

    def _match_bucket(name: str) -> str:
        low = name.lower()
        if any(k in low for k in ("makan", "minum")):
            return "food"
        if any(k in low for k in ("kebutuhan", "dapur", "rumah", "sembako")):
            return "daily"
        if any(k in low for k in ("tagihan", "utilitas", "listrik", "sewa", "kos")):
            return "bills"
        if any(k in low for k in ("transport", "bensin", "komuter")):
            return "transport"
        if any(k in low for k in ("kesehatan", "obat", "gym")):
            return "health"
        if any(k in low for k in ("hiburan", "gaya hidup", "nongkrong", "kopi")):
            return "lifestyle"
        if any(k in low for k in ("pendidikan", "belajar", "pengembangan")):
            return "education"
        return "other"

    # 1. Preset 50/30/20 (50% Kebutuhan Utama, 30% Fleksibel & Gaya Hidup, 20% Pengembangan & Cadangan)
    weights_503020_map = {
        "food": 24,
        "daily": 10,
        "bills": 8,
        "transport": 8,  # total kebutuhan pokok = 50
        "lifestyle": 18,
        "health": 12,  # total fleksibel = 30
        "education": 10,
        "other": 10,  # total pengembangan / cadangan = 20
    }
    w_503020 = {int(c.id): weights_503020_map[_match_bucket(c.name)] for c in eligible if c.id is not None}

    # 2. Preset Mode Hemat (prioritas penuh kebutuhan esensial, tekan hiburan seminimal mungkin)
    weights_hemat_map = {
        "food": 30,
        "daily": 18,
        "bills": 18,
        "transport": 14,
        "health": 10,
        "education": 5,
        "lifestyle": 3,
        "other": 2,
    }
    w_hemat = {int(c.id): weights_hemat_map[_match_bucket(c.name)] for c in eligible if c.id is not None}

    # 3. Preset Bagi Rata
    w_equal = {int(c.id): 1 for c in eligible if c.id is not None}

    # 4. Preset Rekomendasi Otomatis dari Riwayat Transaksi
    hist_positive = {
        int(c.id): max(0, int(history_totals_by_cat_id.get(int(c.id), 0)))
        for c in eligible
        if c.id is not None
    }
    has_history = sum(hist_positive.values()) > 0
    pct_history = _normalize_weights_to_100(hist_positive) if has_history else _normalize_weights_to_100(w_503020)

    all_active_ids = [int(c.id) for c in categories if c.id is not None and c.is_active]

    def _pad(pct_map: dict[int, int]) -> dict[str, int]:
        return {str(cid): int(pct_map.get(cid, 0)) for cid in all_active_ids}

    return {
        "balanced_50_30_20": {
            "label": "50/30/20 Seimbang",
            "description": "50% kebutuhan pokok, 30% fleksibel & gaya hidup, 20% pengembangan & cadangan.",
            "percentages": _pad(_normalize_weights_to_100(w_503020)),
        },
        "frugal": {
            "label": "Mode Hemat",
            "description": "Prioritas tinggi untuk makan, kebutuhan pokok, tagihan, dan transport; hiburan ditekan minimal.",
            "percentages": _pad(_normalize_weights_to_100(w_hemat)),
        },
        "history": {
            "label": "Rekomendasi Riwayat",
            "description": (
                "Dihitung otomatis dari pola belanja nyatamu beberapa bulan terakhir."
                if has_history
                else "Belum ada riwayat belanja yang cukup, memakai pola seimbang sebagai awal."
            ),
            "has_history": has_history,
            "percentages": _pad(pct_history),
        },
        "equal": {
            "label": "Bagi Rata",
            "description": "Membagi target budget sama rata ke semua kategori aktif.",
            "percentages": _pad(_normalize_weights_to_100(w_equal)),
        },
    }

