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
    resolve_elapsed_days,
)
from utils.formatting import (
    format_indonesian_date,
    format_pacing_index,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
    round_rupiah_half_up,
    safe_float,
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
) -> tuple[dict[date, int], dict[date, int], list[Transaction]]:
    """Mengelompokkan transaksi aktif bulan berjalan menjadi eligible dan reward expenses.

    Aturan:
    - Transaksi yang sudah di-soft-delete (`deleted_at is not None`) diabaikan.
    - Transaksi di luar bulan aktif tidak dimasukkan.
    - `is_reward == False` masuk ke eligible expenses (mengurangi budget reguler).
    - `is_reward == True` dipisahkan ke reward expenses agar tidak mendistorsi
      penggunaan budget reguler.
    """
    month_start, month_end = get_month_date_range(year, month)
    eligible_by_day: dict[date, int] = defaultdict(int)
    reward_by_day: dict[date, int] = defaultdict(int)
    active_month_txs: list[Transaction] = []

    for tx in transactions:
        if tx.deleted_at is not None:
            continue
        if tx.transaction_type != "expense":
            continue
        if tx.transaction_date < month_start or tx.transaction_date > month_end:
            continue

        active_month_txs.append(tx)
        if tx.is_reward:
            reward_by_day[tx.transaction_date] += int(tx.amount)
        else:
            eligible_by_day[tx.transaction_date] += int(tx.amount)

    return eligible_by_day, reward_by_day, active_month_txs


def calculate_daily_summaries(
    period: BudgetPeriod,
    transactions: list[Transaction],
    as_of_date: date,
) -> list[DailyBudgetSummary]:
    """Menghitung rangkaian rollover harian untuk seluruh hari kalender pada bulan aktif.

    Formula per hari:
    - opening_rollover = 0 (hari ke-1), atau closing_rollover hari sebelumnya
    - available_before_monthly_cap = daily_base_budget + opening_rollover
    - monthly_remaining_before_today = monthly_budget - total eligible expense hari sebelumnya
    - effective_available_today = min(available_before_monthly_cap, max(0, monthly_remaining_before_today))
    - closing_rollover = available_before_monthly_cap - actual_today

    Hari yang telah berjalan tanpa transaksi dihitung memiliki `actual_today = 0`.
    Hari di masa depan tidak dinilai sebagai completed day (`is_elapsed = False`, `is_adherent = None`).
    """
    eligible_by_day, reward_by_day, _ = _filter_active_month_expenses(
        transactions, period.year, period.month
    )
    _, period_status = resolve_elapsed_days(period.year, period.month, as_of_date)

    summaries: list[DailyBudgetSummary] = []
    opening_rollover = 0
    cumulative_eligible_before_today = 0

    release_pct = int(getattr(period, "rollover_release_percentage", 100))
    raw_cap = getattr(period, "max_daily_rollover_cap", None)
    daily_rollover_cap = int(raw_cap) if raw_cap is not None and int(raw_cap) > 0 else None
    protected_buffer = max(0, int(getattr(period, "protected_savings_buffer", 0)))

    for day_date in get_month_dates(period.year, period.month):
        is_elapsed = period_status == "past" or (
            period_status == "current" and day_date <= as_of_date
        )

        daily_base = int(period.default_daily_budget)
        available_before_cap = daily_base + opening_rollover
        monthly_remaining_before = int(period.monthly_budget) - cumulative_eligible_before_today

        # Phase 2 Rollover Guardrails (hanya membatasi rollover POSITIF; defisit selalu penuh!)
        guardrail_notes: list[str] = []
        if opening_rollover > 0:
            after_protected = max(0, opening_rollover - protected_buffer)
            released_rollover = (after_protected * release_pct) // 100
            if daily_rollover_cap is not None:
                usable_opening = min(released_rollover, daily_rollover_cap)
            else:
                usable_opening = released_rollover

            if usable_opening < opening_rollover:
                parts: list[str] = []
                if protected_buffer > 0:
                    parts.append(f"protected savings buffer {format_rupiah(protected_buffer)}")
                if release_pct < 100:
                    parts.append(f"release {release_pct}%")
                if daily_rollover_cap is not None and released_rollover > daily_rollover_cap:
                    parts.append(f"cap harian {format_rupiah(daily_rollover_cap)}")
                guardrail_notes.append(
                    f"Kontrol Rollover Aktif ({', '.join(parts)}): rollover positif "
                    f"{format_rupiah(opening_rollover)} dilepas menjadi {format_rupiah(usable_opening)}."
                )
        else:
            usable_opening = opening_rollover

        usable_available_before_monthly = daily_base + usable_opening
        rollover_guardrail_applied = usable_opening < opening_rollover

        # Guardrail bulanan + protected savings buffer:
        # effective_available_today tidak pernah melebihi max(0, monthly_remaining_before - protected_buffer)
        # dan otomatis selalu <= max(0, monthly_remaining_before).
        spendable_monthly_remaining = monthly_remaining_before - protected_buffer
        monthly_cap_ceiling = max(0, spendable_monthly_remaining)
        effective_available = min(usable_available_before_monthly, monthly_cap_ceiling)
        is_monthly_cap_applied = usable_available_before_monthly > spendable_monthly_remaining
        if protected_buffer > 0 and usable_available_before_monthly > monthly_cap_ceiling:
            rollover_guardrail_applied = True

        if is_monthly_cap_applied:
            if monthly_remaining_before <= 0:
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan Aktif: Budget bulanan telah terlampaui sebesar "
                    f"{format_rupiah(abs(monthly_remaining_before))}. Available budget hari ini "
                    f"dibatasi menjadi {format_rupiah(effective_available)} "
                    f"(nilai rollover sebelum batas: {format_rupiah(available_before_cap)})."
                )
            elif protected_buffer > 0 and spendable_monthly_remaining < monthly_remaining_before:
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan & Protected Savings Aktif: Sisa bulanan "
                    f"{format_rupiah(monthly_remaining_before)} dikurangi protected buffer "
                    f"{format_rupiah(protected_buffer)} menyisakan kapasitas bulanan "
                    f"{format_rupiah(monthly_cap_ceiling)}. Available hari ini dibatasi menjadi "
                    f"{format_rupiah(effective_available)}."
                )
            else:
                guardrail_notes.append(
                    f"Guardrail Batas Bulanan Aktif: Perhitungan rollover "
                    f"({format_rupiah(available_before_cap)}) melebihi sisa budget bulanan "
                    f"({format_rupiah(monthly_remaining_before)}). Available budget hari ini "
                    f"dibatasi menjadi {format_rupiah(effective_available)}."
                )

        guardrail_message = " ".join(guardrail_notes) if guardrail_notes else None

        actual_today = int(eligible_by_day.get(day_date, 0))
        reward_today = int(reward_by_day.get(day_date, 0))
        total_outflow_today = actual_today + reward_today
        closing_rollover = available_before_cap - actual_today

        if not is_elapsed:
            is_adherent: bool | None = None
            status_label = "Belum Berjalan"
            status_tone = "neutral"
        else:
            is_adherent = actual_today <= effective_available
            if actual_today == 0 and is_adherent:
                status_label = "Tanpa Pengeluaran"
                status_tone = "green"
            elif is_adherent and closing_rollover >= 0:
                status_label = "Sesuai Budget"
                status_tone = "green"
            elif is_adherent and closing_rollover < 0:
                status_label = "Pemulihan Defisit"
                status_tone = "yellow"
            else:
                status_label = "Melebihi Budget"
                status_tone = "red"

        summaries.append(
            DailyBudgetSummary(
                target_date=day_date,
                daily_base_budget=daily_base,
                opening_rollover=opening_rollover,
                available_before_monthly_cap=available_before_cap,
                monthly_remaining_before_today=monthly_remaining_before,
                effective_available_today=effective_available,
                actual_today=actual_today,
                reward_spending_today=reward_today,
                closing_rollover=closing_rollover,
                is_monthly_cap_applied=is_monthly_cap_applied,
                guardrail_message=guardrail_message,
                is_elapsed=is_elapsed,
                is_adherent=is_adherent,
                status_label=status_label,
                status_tone=status_tone,
                total_cash_outflow_today=total_outflow_today,
                usable_opening_rollover=usable_opening,
                rollover_guardrail_applied=rollover_guardrail_applied,
            )
        )

        opening_rollover = closing_rollover
        cumulative_eligible_before_today += actual_today

    return summaries


def calculate_weekly_summaries(
    year: int,
    month: int,
    daily_summaries: list[DailyBudgetSummary],
    adherence_thresholds: AdherenceThresholds = ADHERENCE_THRESHOLDS,
) -> list[WeeklyBudgetSummary]:
    """Mengagregasi ringkasan harian ke minggu kalender Senin–Minggu dalam bulan aktif.

    Partial week di awal dan akhir bulan dipotong mengikuti batas bulan aktif.
    `closing_rollover` mingguan adalah closing rollover pada hari berjalan terakhir
    dalam minggu tersebut (BUKAN penjumlahan seluruh closing rollover harian).
    """
    by_date = {d.target_date: d for d in daily_summaries}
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
        elapsed_days = [d for d in week_days if d.is_elapsed]
        completed_days_count = len(elapsed_days)
        adherent_days_count = sum(1 for d in elapsed_days if d.is_adherent is True)

        planned_base_budget = sum(d.daily_base_budget for d in week_days)
        opening_rollover = week_days[0].opening_rollover
        total_available = planned_base_budget + opening_rollover
        actual_expenses = sum(d.actual_today for d in elapsed_days)
        reward_expenses = sum(d.reward_spending_today for d in elapsed_days)
        total_cash_outflow = actual_expenses + reward_expenses
        closing_rollover = (
            elapsed_days[-1].closing_rollover if elapsed_days else opening_rollover
        )
        variance = total_available - actual_expenses

        if completed_days_count == 0:
            adherence_pct: float | None = None
            status_label = adherence_thresholds.label_not_started
            status_tone = "neutral"
        else:
            adherence_decimal = (
                Decimal(adherent_days_count) * Decimal(100)
            ) / Decimal(completed_days_count)
            adherence_pct = safe_float(round(adherence_decimal, 2))
            if variance < 0:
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
                planned_base_budget=planned_base_budget,
                opening_rollover=opening_rollover,
                total_available=total_available,
                actual_expenses=actual_expenses,
                closing_rollover=closing_rollover,
                variance=variance,
                adherence_percentage=adherence_pct,
                status_label=status_label,
                status_tone=status_tone,
                reward_expenses=reward_expenses,
                total_cash_outflow=total_cash_outflow,
            )
        )

    return weekly_results


def calculate_forecast(
    period: BudgetPeriod,
    daily_summaries: list[DailyBudgetSummary],
    as_of_date: date,
) -> ForecastSummary:
    """Menghitung proyeksi pengeluaran akhir bulan secara deterministik dan aman.

    Formula Phase 1:
    projected_end_of_month_spending = (actual_to_date / elapsed_days) * total_days_in_month
    (dibulatkan ke integer rupiah dengan ROUND_HALF_UP; untuk bulan selesai sama
    dengan actual_to_date; untuk bulan masa depan bernilai 0 tanpa division by zero).
    """
    total_days = get_days_in_month(period.year, period.month)
    elapsed_days, period_status = resolve_elapsed_days(period.year, period.month, as_of_date)
    remaining_days = total_days - elapsed_days

    actual_to_date = sum(d.actual_today for d in daily_summaries if d.is_elapsed)

    if elapsed_days == 0:
        return ForecastSummary(
            reference_date=as_of_date,
            period_status=period_status,
            total_days_in_month=total_days,
            elapsed_days=0,
            remaining_days=total_days,
            actual_to_date=0,
            average_daily_spending=0,
            projected_end_of_month_spending=0,
            projected_surplus_or_deficit=period.monthly_budget,
            is_projected_deficit=False,
            status_label="Belum Dimulai",
            status_tone="neutral",
            explanation=(
                "Periode bulan ini belum dimulai pada tanggal referensi. "
                "Proyeksi akan dihitung setelah hari pertama berjalan."
            ),
        )

    avg_exact = Decimal(actual_to_date) / Decimal(elapsed_days)
    average_daily = round_rupiah_half_up(avg_exact)

    if period_status == "past":
        projected_eom = actual_to_date
    else:
        projected_eom = round_rupiah_half_up(avg_exact * Decimal(total_days))

    projected_variance = period.monthly_budget - projected_eom
    is_deficit = projected_variance < 0

    if actual_to_date == 0:
        status_label = "Belum Ada Pengeluaran"
        status_tone = "green"
        explanation = (
            f"Belum terdapat pengeluaran hingga hari ke-{elapsed_days}. "
            f"Proyeksi akhir bulan saat ini Rp0 dengan proyeksi surplus "
            f"{format_rupiah(period.monthly_budget)}."
        )
    elif not is_deficit:
        utilization_projected = Decimal(projected_eom) / Decimal(period.monthly_budget)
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
        deficit_ratio = Decimal(abs(projected_variance)) / Decimal(period.monthly_budget)
        if deficit_ratio <= Decimal("0.10"):
            status_label = "Proyeksi Defisit (Berisiko)"
            status_tone = "yellow"
        else:
            status_label = "Proyeksi Defisit (Keluar Jalur)"
            status_tone = "red"
        explanation = (
            f"Dengan laju belanja rata-rata {format_rupiah(average_daily)}/hari, "
            f"pengeluaran akhir bulan diproyeksikan {format_rupiah(projected_eom)} "
            f"(proyeksi defisit {format_rupiah(abs(projected_variance))})."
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
    total_cash_inflow: int = 0,
) -> MonthlyBudgetSummary:
    """Menghitung seluruh agregasi bulanan, pacing index, required daily limit, dan adherence."""
    total_days = get_days_in_month(period.year, period.month)
    elapsed_days, period_status = resolve_elapsed_days(period.year, period.month, as_of_date)
    remaining_days = total_days - elapsed_days

    elapsed_daily = [d for d in daily_summaries if d.is_elapsed]
    expenses_to_date = sum(d.actual_today for d in elapsed_daily)
    reward_expenses_to_date = sum(d.reward_spending_today for d in elapsed_daily)
    remaining_budget = period.monthly_budget - expenses_to_date

    budget_utilization_dec = (
        (Decimal(expenses_to_date) * Decimal(100)) / Decimal(period.monthly_budget)
        if period.monthly_budget > 0
        else Decimal("0")
    )
    time_elapsed_dec = (
        (Decimal(elapsed_days) * Decimal(100)) / Decimal(total_days)
        if total_days > 0
        else Decimal("0")
    )

    if elapsed_days == 0 or time_elapsed_dec == 0 or period.monthly_budget <= 0:
        pacing_decimal: Decimal | None = None
        pacing_index_float: float | None = None
    else:
        # Rasio eksak: (expenses * total_days) / (monthly_budget * elapsed_days)
        # identik secara aljabar dengan budget_utilization_pct / time_elapsed_pct
        pacing_decimal = (Decimal(expenses_to_date) * Decimal(total_days)) / (
            Decimal(period.monthly_budget) * Decimal(elapsed_days)
        )
        pacing_index_float = safe_float(round(pacing_decimal, 4))

    pacing_label, pacing_tone = classify_pacing_index(pacing_decimal, pacing_thresholds)

    # Required daily spending limit untuk sisa bulan (pembulatan ke bawah agar konservatif)
    if remaining_days <= 0:
        required_daily_limit: int | None = None
    elif remaining_budget <= 0:
        required_daily_limit = 0
    else:
        required_daily_limit = remaining_budget // remaining_days

    accumulated_rollover = elapsed_daily[-1].closing_rollover if elapsed_daily else 0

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

    # Weekly adherence KPI: mengambil minggu aktif terbaru yang memiliki completed days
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

    total_outflow = expenses_to_date + reward_expenses_to_date
    clean_inflow = int(total_cash_inflow)
    net_cash_flow = clean_inflow - total_outflow

    return MonthlyBudgetSummary(
        year=period.year,
        month=period.month,
        reference_date=as_of_date,
        period_status=period_status,
        monthly_budget=period.monthly_budget,
        default_daily_budget=period.default_daily_budget,
        expenses_to_date=expenses_to_date,
        reward_expenses_to_date=reward_expenses_to_date,
        remaining_budget=remaining_budget,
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
        total_cash_outflow=total_outflow,
        total_cash_inflow=clean_inflow,
        net_cash_flow=net_cash_flow,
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
            "Kepatuhan harian pada minggu aktif terbaru berdasarkan kalender Senin–Minggu."
            if monthly.weekly_adherence_pct is not None
            else "Belum ada minggu dengan hari berjalan pada periode ini."
        ),
        formula="(completed_adherent_days_in_week / completed_days_in_week) × 100%",
    )

    # 6. Forecast variance
    fv_label = (
        f"Proyeksi Defisit {format_rupiah(abs(forecast.projected_surplus_or_deficit))}"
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
    if monthly.remaining_budget < 0:
        rem_label, rem_tone = "Defisit Bulanan", "red"
    elif monthly.remaining_budget <= round_rupiah_half_up(
        Decimal(monthly.monthly_budget) * Decimal("0.15")
    ):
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
    if monthly.accumulated_rollover > 0:
        roll_label, roll_tone = "Buffer Positif", "green"
    elif monthly.accumulated_rollover == 0:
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
) -> list[CategoryBreakdownItem]:
    """Menghitung distribusi pengeluaran eligible bulanan per kategori."""
    month_start, month_end = get_month_date_range(year, month)
    _, period_status = resolve_elapsed_days(year, month, as_of_date)

    totals: dict[tuple[int | None, str], int] = defaultdict(int)
    counts: dict[tuple[int | None, str], int] = defaultdict(int)

    for tx in transactions:
        if tx.deleted_at is not None or tx.transaction_type != "expense" or tx.is_reward:
            continue
        if tx.transaction_date < month_start or tx.transaction_date > month_end:
            continue
        if period_status == "current" and tx.transaction_date > as_of_date:
            continue
        if period_status == "future":
            continue

        cat_label = tx.category_name if tx.category_name else "Tanpa Kategori"
        key = (tx.category_id, cat_label)
        totals[key] += int(tx.amount)
        counts[key] += 1

    grand_total = sum(totals.values())
    items: list[CategoryBreakdownItem] = []
    for (cat_id, cat_name), amount in sorted(
        totals.items(), key=lambda kv: (-kv[1], kv[0][1])
    ):
        pct = (
            safe_float(round((Decimal(amount) * Decimal(100)) / Decimal(grand_total), 2))
            if grand_total > 0
            else 0.0
        )
        items.append(
            CategoryBreakdownItem(
                category_id=cat_id,
                category_name=cat_name,
                total_amount=amount,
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
    """Menghitung analitik proyeksi otomatis bulan ini untuk Dashboard Mode Harian.

    Mencakup:
    - Jatah aman adaptif per sisa hari bulan ini (`adaptive_daily_safe_limit`)
    - Kecepatan belanja harian (`burn_rate_daily` & % terhadap budget dasar harian)
    - Estimasi akhir bulan: surplus RpX atau perkiraan tanggal budget habis
    """
    _, month_end = get_month_date_range(period.year, period.month)
    elapsed_days, period_status = resolve_elapsed_days(period.year, period.month, as_of_date)
    total_days = monthly_summary.total_days_in_month
    remaining_days = max(0, total_days - elapsed_days)
    base_daily = max(1, int(period.default_daily_budget))
    remaining_budget = int(monthly_summary.remaining_budget)
    burn_rate_daily = int(forecast.average_daily_spending)
    burn_rate_pct = safe_float(
        round((Decimal(burn_rate_daily) * Decimal(100)) / Decimal(base_daily), 1)
    )

    if period_status == "future" or elapsed_days == 0:
        return ProjectionInsights(
            period_status="future",
            remaining_days=total_days,
            adaptive_daily_safe_limit=int(period.default_daily_budget),
            delta_vs_base_daily=0,
            burn_rate_daily=0,
            burn_rate_pct_of_base=0.0,
            outcome_status="not_started",
            outcome_tone="neutral",
            outcome_label="Belum Dimulai",
            estimated_depletion_date=None,
            days_until_depleted=None,
            projected_end_balance=int(period.monthly_budget),
            headline="Bulan ini belum dimulai",
            detail=(
                f"Target budget {format_rupiah(period.monthly_budget)} siap dipakai dengan "
                f"jatah dasar {format_rupiah(period.default_daily_budget)}/hari."
            ),
        )

    if remaining_days > 0:
        adaptive_safe = max(0, remaining_budget // remaining_days)
    else:
        adaptive_safe = max(0, remaining_budget)
    delta_vs_base = adaptive_safe - int(period.default_daily_budget)

    if period_status == "past":
        if remaining_budget >= 0:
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
                projected_end_balance=remaining_budget,
                headline=f"Bulan selesai dengan surplus {format_rupiah(remaining_budget)}",
                detail=(
                    f"Rata-rata belanja {format_rupiah(burn_rate_daily)}/hari "
                    f"({burn_rate_pct:.0f}% dari jatah dasar {format_rupiah(base_daily)})."
                ),
            )
        return ProjectionInsights(
            period_status="past",
            remaining_days=0,
            adaptive_daily_safe_limit=0,
            delta_vs_base_daily=-base_daily,
            burn_rate_daily=burn_rate_daily,
            burn_rate_pct_of_base=burn_rate_pct,
            outcome_status="depleted",
            outcome_tone="red",
            outcome_label="Lewat Budget",
            estimated_depletion_date=None,
            days_until_depleted=0,
            projected_end_balance=remaining_budget,
            headline=f"Bulan selesai lewat target {format_rupiah(abs(remaining_budget))}",
            detail=(
                f"Rata-rata belanja {format_rupiah(burn_rate_daily)}/hari melampaui "
                f"budget bulanan {format_rupiah(period.monthly_budget)}."
            ),
        )

    # Bulan berjalan ("current")
    if remaining_budget <= 0:
        # Cari tanggal aktual saat pengeluaran kumulatif melewati monthly_budget
        cum = 0
        crossed_date = as_of_date
        for d in daily_summaries:
            if not d.is_elapsed:
                break
            cum += int(d.actual_today)
            if cum >= int(period.monthly_budget):
                crossed_date = d.target_date
                break
        return ProjectionInsights(
            period_status="current",
            remaining_days=remaining_days,
            adaptive_daily_safe_limit=0,
            delta_vs_base_daily=-base_daily,
            burn_rate_daily=burn_rate_daily,
            burn_rate_pct_of_base=burn_rate_pct,
            outcome_status="depleted",
            outcome_tone="red",
            outcome_label="Budget Sudah Habis",
            estimated_depletion_date=crossed_date,
            days_until_depleted=0,
            projected_end_balance=int(forecast.projected_surplus_or_deficit),
            headline=f"Budget habis sejak {format_indonesian_date(crossed_date)}",
            detail=(
                f"Total belanja sudah mencapai {format_rupiah(monthly_summary.expenses_to_date)} "
                f"dari target {format_rupiah(period.monthly_budget)}. Sisa {remaining_days} hari bulan ini perlu rem penuh."
            ),
        )

    if not forecast.is_projected_deficit:
        proj_surplus = int(forecast.projected_surplus_or_deficit)
        tone = "green"
        label = "Estimasi Surplus" if proj_surplus > 0 else "Pas Target"
        headline = (
            f"Akhir bulan bakal surplus sekitar {format_rupiah(proj_surplus)}"
            if proj_surplus > 0
            else "Akhir bulan diperkirakan pas sesuai target"
        )
        if remaining_days > 0:
            detail = (
                f"Dengan laju {format_rupiah(burn_rate_daily)}/hari, jatah amanmu untuk "
                f"{remaining_days} hari tersisa adalah {format_rupiah(adaptive_safe)}/hari."
            )
        else:
            detail = (
                f"Hari terakhir bulan ini, sisa amanmu masih {format_rupiah(remaining_budget)}."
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
    avg_exact = Decimal(monthly_summary.expenses_to_date) / Decimal(elapsed_days)
    if avg_exact > 0:
        runway_days = int((Decimal(remaining_budget) / avg_exact).to_integral_value(rounding=ROUND_FLOOR))
        days_left_until_zero = max(1, runway_days)
        est_date = min(month_end, as_of_date + timedelta(days=days_left_until_zero))
    else:
        days_left_until_zero = None
        est_date = None

    deficit_abs = abs(int(forecast.projected_surplus_or_deficit))
    deficit_ratio = Decimal(deficit_abs) / Decimal(max(1, int(period.monthly_budget)))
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
        projected_end_balance=-deficit_abs,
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

