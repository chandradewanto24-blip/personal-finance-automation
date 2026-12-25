"""Utilitas kalender dan timezone Indonesia (WIB / Asia/Jakarta) untuk hitungan harian, mingguan, dan bulanan."""

from __future__ import annotations

import calendar
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

INDONESIAN_MONTHS: dict[int, str] = {
    1: "Januari",
    2: "Februari",
    3: "Maret",
    4: "April",
    5: "Mei",
    6: "Juni",
    7: "Juli",
    8: "Agustus",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Desember",
}

INDONESIAN_MONTHS_SHORT: dict[int, str] = {
    1: "Jan",
    2: "Feb",
    3: "Mar",
    4: "Apr",
    5: "Mei",
    6: "Jun",
    7: "Jul",
    8: "Agu",
    9: "Sep",
    10: "Okt",
    11: "Nov",
    12: "Des",
}

INDONESIAN_WEEKDAYS: dict[int, str] = {
    0: "Senin",
    1: "Selasa",
    2: "Rabu",
    3: "Kamis",
    4: "Jumat",
    5: "Sabtu",
    6: "Minggu",
}


def get_app_timezone() -> ZoneInfo:
    """Mengembalikan ZoneInfo aplikasi (env `APP_TIMEZONE`, bawaan `Asia/Jakarta` WIB)."""
    tz_name = os.environ.get("APP_TIMEZONE", "Asia/Jakarta").strip() or "Asia/Jakarta"
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Jakarta")


def get_now_wib(utc_now: datetime | None = None) -> datetime:
    """Mengembalikan datetime saat ini di zona waktu Asia/Jakarta (atau APP_TIMEZONE)."""
    tz = get_app_timezone()
    if utc_now is None:
        return datetime.now(tz)
    base = utc_now if utc_now.tzinfo is not None else utc_now.replace(tzinfo=timezone.utc)
    return base.astimezone(tz)


def get_today_wib(utc_now: datetime | None = None) -> date:
    """Mengembalikan tanggal kalender 'Hari Ini' menurut Asia/Jakarta (mencegah bug offset UTC)."""
    return get_now_wib(utc_now).date()


def get_days_in_month(year: int, month: int) -> int:
    """Mengembalikan jumlah hari dalam bulan tertentu (28, 29 kabisat, 30, atau 31)."""
    if month < 1 or month > 12:
        raise ValueError(f"Bulan tidak valid: {month}. Harus antara 1 dan 12.")
    _, total_days = calendar.monthrange(year, month)
    return total_days


def get_month_date_range(year: int, month: int) -> tuple[date, date]:
    """Mengembalikan tuple (tanggal pertama, tanggal terakhir) bulan aktif."""
    total_days = get_days_in_month(year, month)
    return date(year, month, 1), date(year, month, total_days)


def resolve_period_date_range(
    year: int,
    month: int,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> tuple[date, date]:
    """Mengembalikan rentang tanggal aktual (start, end) suatu periode tanpa memotong tanggal lintas bulan."""
    month_start, month_end = get_month_date_range(year, month)
    start = effective_start_date if effective_start_date is not None else month_start
    end = effective_end_date if effective_end_date is not None else month_end
    if end < start:
        end = start
    return start, end


def is_cross_month_period(
    year: int,
    month: int,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> bool:
    """Benar bila rentang periode melintasi batas bulan kalender slot (year, month)."""
    month_start, month_end = get_month_date_range(year, month)
    start, end = resolve_period_date_range(year, month, effective_start_date, effective_end_date)
    return start < month_start or end > month_end


def resolve_effective_start_date(
    year: int,
    month: int,
    effective_start_date: date | None = None,
) -> date:
    """Mengembalikan tanggal mulai efektif periode (mendukung lintas bulan)."""
    start, _ = resolve_period_date_range(year, month, effective_start_date, None)
    return start


def resolve_effective_end_date(
    year: int,
    month: int,
    effective_end_date: date | None = None,
    *,
    effective_start_date: date | None = None,
) -> date:
    """Mengembalikan tanggal akhir efektif periode (mendukung lintas bulan)."""
    _, end = resolve_period_date_range(year, month, effective_start_date, effective_end_date)
    return end


def resolve_active_days_count(
    year: int,
    month: int,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> int:
    """Jumlah hari aktif dari tanggal mulai sampai tanggal akhir periode (inklusif)."""
    start, end = resolve_period_date_range(year, month, effective_start_date, effective_end_date)
    return max(1, (end - start).days + 1)


def get_period_dates(start_date: date, end_date: date) -> list[date]:
    """Mengembalikan seluruh objek `date` berurutan dalam rentang [start_date, end_date]."""
    if end_date < start_date:
        return []
    total_days = (end_date - start_date).days + 1
    return [start_date + timedelta(days=offset) for offset in range(total_days)]


def get_period_weeks(start_date: date, end_date: date) -> list[tuple[date, date]]:
    """Membagi rentang tanggal (termasuk lintas bulan/tahun) menjadi kelompok Senin sampai Minggu."""
    if end_date < start_date:
        return []
    weeks: list[tuple[date, date]] = []
    current_start = start_date
    while current_start <= end_date:
        days_until_sunday = 6 - current_start.weekday()
        current_end = min(current_start + timedelta(days=days_until_sunday), end_date)
        weeks.append((current_start, current_end))
        current_start = current_end + timedelta(days=1)
    return weeks


def compute_default_cycle_end_date(start_date: date) -> date:
    """Menghitung perkiraan tanggal selesai 1 siklus (~1 bulan ke depan minus 1 hari)."""
    if start_date.day == 1:
        return get_month_date_range(start_date.year, start_date.month)[1]
    next_year, next_month = shift_year_month(start_date.year, start_date.month, 1)
    max_day = get_days_in_month(next_year, next_month)
    same_day_next = date(next_year, next_month, min(start_date.day, max_day))
    return max(start_date, same_day_next - timedelta(days=1))


def get_month_dates(year: int, month: int) -> list[date]:
    """Mengembalikan seluruh objek `date` berurutan dari hari ke-1 sampai akhir bulan."""
    total_days = get_days_in_month(year, month)
    return [date(year, month, day) for day in range(1, total_days + 1)]


def get_calendar_weeks_in_month(year: int, month: int) -> list[tuple[date, date]]:
    """Membagi satu bulan kalender menjadi rentang minggu Senin sampai Minggu.

    Minggu parsial di awal dan akhir bulan dipotong agar hanya mencakup tanggal
    di dalam bulan aktif (tidak pernah menarik hari dari bulan lain).
    """
    month_start, month_end = get_month_date_range(year, month)
    return get_period_weeks(month_start, month_end)


def resolve_elapsed_days(
    year: int,
    month: int,
    as_of_date: date,
    *,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> tuple[int, str]:
    """Menentukan jumlah hari aktif yang sudah berjalan dan status periode."""
    month_start, month_end = get_month_date_range(year, month)
    period_start, period_end = resolve_period_date_range(
        year, month, effective_start_date, effective_end_date
    )
    active_days = max(1, (period_end - period_start).days + 1)
    cross_month = period_start < month_start or period_end > month_end

    if cross_month:
        if as_of_date < period_start:
            return 0, "future"
        if as_of_date > period_end:
            return active_days, "past"
        return min(active_days, (as_of_date - period_start).days + 1), "current"

    if as_of_date < month_start:
        return 0, "future"
    if as_of_date > month_end:
        return active_days, "past"
    if as_of_date < period_start:
        return 0, "current"
    effective_as_of = min(as_of_date, period_end)
    return min(active_days, (effective_as_of - period_start).days + 1), "current"


def shift_year_month(year: int, month: int, delta_months: int) -> tuple[int, int]:
    """Menggeser (year, month) sebanyak `delta_months` (bisa negatif atau positif)."""
    zero_based = (year * 12 + (month - 1)) + delta_months
    new_year, new_month_zero = divmod(zero_based, 12)
    return new_year, new_month_zero + 1
