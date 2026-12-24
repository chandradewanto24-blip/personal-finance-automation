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


def resolve_effective_start_date(
    year: int,
    month: int,
    effective_start_date: date | None = None,
) -> date:
    """Mengembalikan tanggal cutoff mulai efektif periode di dalam bulan [month_start, month_end]."""
    month_start, month_end = get_month_date_range(year, month)
    if effective_start_date is None:
        return month_start
    if effective_start_date < month_start:
        return month_start
    if effective_start_date > month_end:
        return month_end
    return effective_start_date


def resolve_effective_end_date(
    year: int,
    month: int,
    effective_end_date: date | None = None,
    *,
    effective_start_date: date | None = None,
) -> date:
    """Mengembalikan tanggal cutoff akhir efektif periode di dalam [cutoff_start, month_end]."""
    month_start, month_end = get_month_date_range(year, month)
    cutoff_start = resolve_effective_start_date(year, month, effective_start_date)
    if effective_end_date is None:
        return month_end
    if effective_end_date > month_end:
        return month_end
    if effective_end_date < month_start:
        return cutoff_start
    if effective_end_date < cutoff_start:
        return cutoff_start
    return effective_end_date


def resolve_active_days_count(
    year: int,
    month: int,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> int:
    """Jumlah hari aktif dari cutoff mulai sampai cutoff akhir (default akhir bulan)."""
    cutoff_start = resolve_effective_start_date(year, month, effective_start_date)
    cutoff_end = resolve_effective_end_date(
        year,
        month,
        effective_end_date,
        effective_start_date=cutoff_start,
    )
    return max(1, (cutoff_end - cutoff_start).days + 1)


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
    weeks: list[tuple[date, date]] = []

    current_start = month_start
    while current_start <= month_end:
        days_until_sunday = 6 - current_start.weekday()
        current_end = min(current_start + timedelta(days=days_until_sunday), month_end)
        weeks.append((current_start, current_end))
        current_start = current_end + timedelta(days=1)

    return weeks


def resolve_elapsed_days(
    year: int,
    month: int,
    as_of_date: date,
    *,
    effective_start_date: date | None = None,
    effective_end_date: date | None = None,
) -> tuple[int, str]:
    """Menentukan jumlah hari aktif yang sudah berjalan dan status periode bulan."""
    month_start, month_end = get_month_date_range(year, month)
    cutoff_start = resolve_effective_start_date(year, month, effective_start_date)
    cutoff_end = resolve_effective_end_date(
        year,
        month,
        effective_end_date,
        effective_start_date=cutoff_start,
    )
    active_days = (cutoff_end - cutoff_start).days + 1

    if as_of_date < month_start:
        return 0, "future"
    if as_of_date > month_end:
        return active_days, "past"
    if as_of_date < cutoff_start:
        return 0, "current"
    effective_as_of = min(as_of_date, cutoff_end)
    return min(active_days, (effective_as_of - cutoff_start).days + 1), "current"


def shift_year_month(year: int, month: int, delta_months: int) -> tuple[int, int]:
    """Menggeser (year, month) sebanyak `delta_months` (bisa negatif atau positif)."""
    zero_based = (year * 12 + (month - 1)) + delta_months
    new_year, new_month_zero = divmod(zero_based, 12)
    return new_year, new_month_zero + 1
