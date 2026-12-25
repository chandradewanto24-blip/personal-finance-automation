"""Logika murni pemilihan periode default dan label dropdown periode di sidebar."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from models.domain import BudgetPeriod
from utils.date_utils import resolve_period_date_range
from utils.formatting import format_month_year, format_period_range_short


def resolve_default_active_period(
    periods: Sequence[BudgetPeriod],
    today: date,
) -> tuple[int, int]:
    """Memilih periode default saat aplikasi dibuka.

    Prioritas:
    1. Periode tersimpan yang rentang tanggal [start_date, end_date]-nya mengandung `today`
       (prioritaskan yang masih terbuka, lalu (tahun, bulan) terbaru bila ada lebih dari satu).
    2. Periode `open` (belum ditutup) terbaru berdasarkan (tahun, bulan).
    3. Periode tersimpan terbaru (jika semuanya sudah ditutup).
    4. Bulan berjalan dari `today` (jika belum ada periode sama sekali).
    """
    matching: list[BudgetPeriod] = []
    for p in periods:
        p_start, p_end = resolve_period_date_range(
            p.year, p.month, p.effective_start_date, p.effective_end_date
        )
        if p_start <= today <= p_end:
            matching.append(p)
    if matching:
        matching_open = [p for p in matching if not p.period_closed]
        chosen = max(matching_open or matching, key=lambda p: (p.year, p.month))
        return chosen.year, chosen.month

    open_periods = sorted(
        (p for p in periods if not p.period_closed),
        key=lambda p: (p.year, p.month),
    )
    if open_periods:
        latest = open_periods[-1]
        return latest.year, latest.month
    if periods:
        latest_any = max(periods, key=lambda p: (p.year, p.month))
        return latest_any.year, latest_any.month
    return today.year, today.month


def build_period_options(
    periods: Sequence[BudgetPeriod],
    today: date,
    extra: Sequence[tuple[int, int]] = (),
) -> list[tuple[int, int]]:
    """Daftar (tahun, bulan) untuk dropdown: periode tersimpan (terbaru di atas), atau bulan ini bila kosong."""
    options = {(p.year, p.month) for p in periods}
    if not options:
        options.add((today.year, today.month))
    options.update(extra)
    return sorted(options, reverse=True)


def format_period_option(
    year_month: tuple[int, int],
    periods: Sequence[BudgetPeriod],
    today: date,
) -> str:
    """Label dropdown, contoh: `November 2026 (Aktif)`, `26 Des - 24 Jan 2027 (Aktif)`."""
    year, month = year_month
    by_ym = {(p.year, p.month): p for p in periods}
    active_ym = resolve_default_active_period(periods, today)
    period = by_ym.get(year_month)
    if period is None:
        return f"{format_month_year(year, month)} (Belum Diatur)"
    p_start, p_end = resolve_period_date_range(
        period.year, period.month, period.effective_start_date, period.effective_end_date
    )
    label_base = format_period_range_short(p_start, p_end)
    if period.period_closed:
        status = "Tertutup"
    elif year_month == active_ym:
        status = "Aktif"
    else:
        status = "Terbuka"
    return f"{label_base} ({status})"
