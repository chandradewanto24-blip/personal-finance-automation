"""Utilitas kalender deterministik untuk agregasi harian, mingguan, dan bulanan."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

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


def get_month_dates(year: int, month: int) -> list[date]:
    """Mengembalikan seluruh objek `date` berurutan dari hari ke-1 sampai akhir bulan."""
    total_days = get_days_in_month(year, month)
    return [date(year, month, day) for day in range(1, total_days + 1)]


def get_calendar_weeks_in_month(year: int, month: int) -> list[tuple[date, date]]:
    """Membagi satu bulan kalender menjadi rentang minggu Senin–Minggu.

    Minggu parsial di awal dan akhir bulan dipotong agar hanya mencakup tanggal
    di dalam bulan aktif (tidak pernah menarik hari dari bulan lain).
    """
    month_start, month_end = get_month_date_range(year, month)
    weeks: list[tuple[date, date]] = []

    current_start = month_start
    while current_start <= month_end:
        # weekday(): Senin=0 ... Minggu=6
        days_until_sunday = 6 - current_start.weekday()
        current_end = min(current_start + timedelta(days=days_until_sunday), month_end)
        weeks.append((current_start, current_end))
        current_start = current_end + timedelta(days=1)

    return weeks


def resolve_elapsed_days(year: int, month: int, as_of_date: date) -> tuple[int, str]:
    """Menentukan jumlah hari yang sudah berjalan dan status periode bulan.

    Aturan referensi tanggal:
    - Bulan yang sudah selesai (`as_of_date > month_end`): seluruh hari dalam bulan
      dianggap telah berjalan (`period_status = "past"`).
    - Bulan yang sedang berjalan (`month_start <= as_of_date <= month_end`):
      jumlah hari berjalan = `as_of_date.day` (`period_status = "current"`).
    - Bulan di masa depan (`as_of_date < month_start`):
      jumlah hari berjalan = 0 (`period_status = "future"`).
    """
    month_start, month_end = get_month_date_range(year, month)
    total_days = month_end.day

    if as_of_date < month_start:
        return 0, "future"
    if as_of_date > month_end:
        return total_days, "past"
    return as_of_date.day, "current"


def shift_year_month(year: int, month: int, delta_months: int) -> tuple[int, int]:
    """Menggeser (year, month) sebanyak `delta_months` (bisa negatif atau positif)."""
    zero_based = (year * 12 + (month - 1)) + delta_months
    new_year, new_month_zero = divmod(zero_based, 12)
    return new_year, new_month_zero + 1
