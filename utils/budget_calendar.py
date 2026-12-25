"""Utilitas murni Kalender Budget Bulanan (Senin sampai Minggu).

Seluruh fungsi di modul ini bebas ketergantungan UI framework sehingga dapat
dipakai oleh backend FastAPI, ekspor laporan, dan pengujian unit.
"""

from __future__ import annotations

import calendar
import html
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from models.domain import DailyBudgetSummary
from utils.date_utils import get_month_date_range, get_period_weeks
from utils.formatting import format_month_year, format_rupiah

WEEKDAY_SHORT_LABELS: tuple[str, ...] = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")

# Hari dianggap "Mepet" bila pengeluaran sudah >= 85% dari jatah hari itu atau membawa minus
TIGHT_USAGE_THRESHOLD_PCT = 85

STATUS_HEMAT = ("Hemat", "hemat")
STATUS_NO_SPEND = ("Rp0", "nospend")
STATUS_TIGHT = ("Mepet", "tight")
STATUS_OVER = ("Lewat", "over")
STATUS_FUTURE = ("Nanti", "future")
STATUS_CUTOFF = ("Di-cutoff", "cutoff")

STATUS_TOOLTIPS: dict[str, str] = {
    "hemat": "Belanja masih aman di bawah jatah hari ini.",
    "nospend": "Tidak ada pengeluaran budget hari ini.",
    "tight": "Belanja hampir kena batas harian (>= 85%) atau masih menutup minus.",
    "over": "Belanja hari ini lewat dari jatah harian.",
    "future": "Tanggal belum mulai.",
    "cutoff": "Di luar rentang aktif periode (dikecualikan dari rollover dan burn rate).",
}


@dataclass(frozen=True)
class CalendarMonthStats:
    """Ringkasan jumlah hari per status untuk pill kepatuhan bulanan."""

    hemat_days: int
    mepet_days: int
    over_days: int
    no_spend_days: int
    upcoming_days: int
    reward_days: int
    adherent_days: int
    elapsed_days: int


def classify_calendar_day_status(day: DailyBudgetSummary) -> tuple[str, str]:
    """Mengklasifikasikan satu hari menjadi (label singkat, kode CSS)."""
    if getattr(day, "is_before_cutoff", False) or getattr(day, "is_after_cutoff", False):
        return STATUS_CUTOFF
    if not day.is_elapsed:
        return STATUS_FUTURE

    adherent = (
        day.is_adherent
        if day.is_adherent is not None
        else day.actual_today <= day.effective_available_today
    )
    if not adherent:
        return STATUS_OVER
    if day.actual_today == 0:
        return STATUS_NO_SPEND
    if day.closing_rollover < 0:
        return STATUS_TIGHT
    if day.effective_available_today > 0 and (
        day.actual_today * 100 >= day.effective_available_today * TIGHT_USAGE_THRESHOLD_PCT
    ):
        return STATUS_TIGHT
    return STATUS_HEMAT


def compute_calendar_month_stats(daily_summaries: Sequence[DailyBudgetSummary]) -> CalendarMonthStats:
    """Menghitung jumlah hari Hemat, Mepet, Lewat Batas, Tanpa Belanja, Belum Jalan, dan Reward."""
    counts = {"hemat": 0, "tight": 0, "over": 0, "nospend": 0, "future": 0, "cutoff": 0}
    reward_days = 0
    adherent_days = 0
    elapsed_days = 0
    for day in daily_summaries:
        _, code = classify_calendar_day_status(day)
        counts[code] = counts.get(code, 0) + 1
        if day.is_elapsed and code != "cutoff":
            elapsed_days += 1
            if code != "over":
                adherent_days += 1
            if day.reward_spending_today > 0:
                reward_days += 1
    return CalendarMonthStats(
        hemat_days=counts["hemat"],
        mepet_days=counts["tight"],
        over_days=counts["over"],
        no_spend_days=counts["nospend"],
        upcoming_days=counts["future"],
        reward_days=reward_days,
        adherent_days=adherent_days,
        elapsed_days=elapsed_days,
    )


def build_calendar_weeks_grid(
    year: int,
    month: int,
    daily_summaries: Sequence[DailyBudgetSummary],
) -> list[list[DailyBudgetSummary | None]]:
    """Menyusun minggu kalender Senin sampai Minggu (7 kolom) dengan padding kosong di awal/akhir bulan."""
    by_date = {d.target_date: d for d in daily_summaries}
    weeks: list[list[DailyBudgetSummary | None]] = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row: list[DailyBudgetSummary | None] = []
        for day_date in week:
            row.append(by_date.get(day_date) if day_date.month == month else None)
        weeks.append(row)
    return [w for w in weeks if any(cell is not None for cell in w)]


def build_period_calendar_weeks_grid(
    start_date: date,
    end_date: date,
    daily_summaries: Sequence[DailyBudgetSummary],
) -> list[list[DailyBudgetSummary | None]]:
    """Menyusun grid kalender 7 kolom (Senin sampai Minggu) hanya untuk hari aktif [start_date, end_date]."""
    if end_date < start_date:
        return []
    by_date = {d.target_date: d for d in daily_summaries}
    weeks: list[list[DailyBudgetSummary | None]] = []
    for w_start, w_end in get_period_weeks(start_date, end_date):
        row: list[DailyBudgetSummary | None] = [None] * 7
        cur = w_start
        while cur <= w_end:
            row[cur.weekday()] = by_date.get(cur)
            cur = cur + timedelta(days=1)
        if any(cell is not None for cell in row):
            weeks.append(row)
    return weeks


def format_rupiah_short(amount: int | float) -> str:
    """Format rupiah ringkas agar kotak kalender tidak pernah terpotong.

    Di bawah Rp1.000.000 tampil penuh (mis. `Rp75.000`, `Rp745.142,89`).
    Mulai Rp1.000.000 disingkat rapi (mis. `Rp1,25jt`, `Rp3jt`) sedangkan nominal
    penuh selalu tampil di tooltip dan Panel Detail Tanggal.
    """
    from decimal import Decimal
    from utils.formatting import to_money_decimal

    d = to_money_decimal(amount)
    sign = "-" if d < Decimal("0.00") else ""
    abs_d = abs(d)
    if abs_d < Decimal("1000000"):
        return f"{sign}{format_rupiah(abs_d)}"
    abs_val = int(abs_d)
    whole_jt = abs_val // 1_000_000
    rem_10k = (abs_val % 1_000_000) // 10_000
    if rem_10k == 0:
        return f"{sign}Rp{whole_jt}jt"
    frac = f"{rem_10k:02d}".rstrip("0")
    return f"{sign}Rp{whole_jt},{frac}jt"


def format_rupiah_compact_sub(amount: int | float) -> str:
    """Format super ringkas untuk sub-label kalender (mis. `100rb`, `1,25jt`, `Rp0`)."""
    from decimal import Decimal
    from utils.formatting import round_rupiah_half_up, to_money_decimal

    d = to_money_decimal(amount)
    sign = "-" if d < Decimal("0.00") else ""
    abs_val = round_rupiah_half_up(abs(d))
    if abs_val == 0:
        return "Rp0"
    if abs_val < 1_000:
        return f"{sign}Rp{abs_val}"
    if abs_val < 1_000_000:
        whole_rb = abs_val // 1_000
        rem_100 = (abs_val % 1_000) // 100
        if rem_100 == 0:
            return f"{sign}{whole_rb}rb"
        return f"{sign}{whole_rb},{rem_100}rb"
    whole_jt = abs_val // 1_000_000
    rem_10k = (abs_val % 1_000_000) // 10_000
    if rem_10k == 0:
        return f"{sign}{whole_jt}jt"
    frac = f"{rem_10k:02d}".rstrip("0")
    return f"{sign}{whole_jt},{frac}jt"


def format_rupiah_mobile_cell(amount: int | float) -> str:
    """Format nominal super ringkas (maks ~5 karakter) khusus sel kalender HP (< 640px).

    Contoh: 0 -> `0`, 35_000 -> `35rb`, 745_142.89 -> `745rb`, 1_250_000 -> `1,2jt`.
    """
    from decimal import Decimal
    from utils.formatting import round_rupiah_half_up, to_money_decimal

    d = to_money_decimal(amount)
    sign = "-" if d < Decimal("0.00") else ""
    abs_val = round_rupiah_half_up(abs(d))
    if abs_val == 0:
        return "0"
    if abs_val < 1_000:
        return f"{sign}{abs_val}"
    if abs_val < 1_000_000:
        whole_rb = abs_val // 1_000
        rem_100 = (abs_val % 1_000) // 100
        if whole_rb < 10 and rem_100 > 0:
            return f"{sign}{whole_rb},{rem_100}rb"
        rounded_rb = (abs_val + 500) // 1_000
        if rounded_rb >= 1_000:
            return f"{sign}1jt"
        return f"{sign}{rounded_rb}rb"
    whole_jt = abs_val // 1_000_000
    rem_100k = (abs_val % 1_000_000) // 100_000
    if whole_jt < 10 and rem_100k > 0:
        return f"{sign}{whole_jt},{rem_100k}jt"
    return f"{sign}{whole_jt}jt"


def format_signed_compact(amount: int | float) -> str:
    """Format sisa bawaan bertanda secara ringkas: `+Rp12.000`, `-Rp5.000`, atau `Rp0`."""
    from decimal import Decimal
    from utils.formatting import to_money_decimal

    d = to_money_decimal(amount)
    if d > Decimal("0.00"):
        return f"+{format_rupiah_short(d)}"
    if d < Decimal("0.00"):
        return format_rupiah_short(d)
    return format_rupiah(0)


def _cell_html(
    day: DailyBudgetSummary,
    *,
    reference_date: date | None,
    selected_date: date | None,
) -> str:
    label, code = classify_calendar_day_status(day)
    classes = ["pfa-cal-cell", f"pfa-st-{code}"]
    is_today = reference_date is not None and day.target_date == reference_date
    if is_today:
        classes.append("pfa-today")
    if selected_date is not None and day.target_date == selected_date and not is_today:
        classes.append("pfa-selected")

    star = (
        '<span class="pfa-cal-star" title="Ada pengeluaran Reward">★</span>'
        if day.is_elapsed and day.reward_spending_today > 0
        else ""
    )
    today_tag = '<span class="pfa-cal-today-tag">Hari Ini</span>' if is_today else ""
    status = (
        f'<span class="pfa-cal-status" title="{html.escape(STATUS_TOOLTIPS[code])}">'
        f"{html.escape(label)}</span>"
    )

    if day.is_elapsed:
        actual_text = format_rupiah_short(day.actual_today)
        sub_text = f"Batas {format_rupiah_compact_sub(day.effective_available_today)}"
        roll = day.closing_rollover
        roll_class = "pfa-roll-pos" if roll > 0 else "pfa-roll-neg" if roll < 0 else "pfa-roll-zero"
        roll_html = f'<div class="pfa-cal-roll {roll_class}">{html.escape(format_signed_compact(roll))}</div>'
        tooltip = (
            f"{day.target_date.isoformat()} | Terpakai {format_rupiah(day.actual_today)} | "
            f"Jatah {format_rupiah(day.effective_available_today)} "
            f"(Dasar {format_rupiah(day.daily_base_budget)} + Sisa {format_signed_compact(day.usable_opening_rollover)}) | "
            f"Sisa besok {format_signed_compact(day.closing_rollover)}"
            + (f" | Reward {format_rupiah(day.reward_spending_today)}" if day.reward_spending_today > 0 else "")
        )
    else:
        actual_text = format_rupiah_short(day.daily_base_budget)
        sub_text = "Budget dasar"
        roll_html = '<div class="pfa-cal-roll pfa-roll-zero">Belum jalan</div>'
        tooltip = (
            f"{day.target_date.isoformat()} | Belum berjalan | "
            f"Budget dasar harian {format_rupiah(day.daily_base_budget)}"
        )

    return (
        f'<div class="{" ".join(classes)}" title="{html.escape(tooltip)}" data-date="{day.target_date.isoformat()}">'
        f'<div class="pfa-cal-top"><span class="pfa-cal-day">{day.target_date.day}{star}</span>{status}</div>'
        f"{today_tag}"
        f'<div class="pfa-cal-actual">{html.escape(actual_text)}</div>'
        f'<div class="pfa-cal-jatah">{html.escape(sub_text)}</div>'
        f"{roll_html}</div>"
    )


def render_budget_calendar_html(
    year: int,
    month: int,
    daily_summaries: Sequence[DailyBudgetSummary],
    *,
    reference_date: date | None = None,
    selected_date: date | None = None,
) -> str:
    """Menghasilkan HTML grid kalender 7 kolom tanpa indentasi."""
    head = "".join(f'<div class="pfa-cal-head">{label}</div>' for label in WEEKDAY_SHORT_LABELS)
    cells: list[str] = []
    for week in build_calendar_weeks_grid(year, month, daily_summaries):
        for cell in week:
            if cell is None:
                cells.append('<div class="pfa-cal-empty"></div>')
            else:
                cells.append(
                    _cell_html(cell, reference_date=reference_date, selected_date=selected_date)
                )
    legend = (
        '<div class="pfa-cal-legend">'
        "<span><b>Angka utama</b> = Terpakai</span>"
        "<span><b>Batas</b> = Jatah hari itu</span>"
        '<span><b class="pfa-roll-pos">+</b> / <b class="pfa-roll-neg">-</b> = Sisa ke besok</span>'
        '<span><b class="pfa-cal-star">★</b> = Ada Reward</span>'
        "</div>"
    )
    return (
        f'<div class="pfa-cal-wrap" aria-label="Kalender Budget {html.escape(format_month_year(year, month))}">'
        f'<div class="pfa-cal">{head}{"".join(cells)}</div>{legend}</div>'
    )


def resolve_default_calendar_date(
    year: int,
    month: int,
    reference_date: date,
    focus_date: date | None = None,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> date:
    """Tanggal awal Panel Detail: Hari Ini (tanggal acuan) bila di dalam rentang periode, lalu hari fokus."""
    if start_date is not None and end_date is not None:
        start, end = start_date, end_date
    else:
        start, end = get_month_date_range(year, month)
    if start <= reference_date <= end:
        return reference_date
    if focus_date is not None and start <= focus_date <= end:
        return focus_date
    return end if reference_date > end else start
