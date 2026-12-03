"""Utilitas pemformatan rupiah, persentase, angka aman, dan tanggal Indonesia."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from utils.date_utils import INDONESIAN_MONTHS, INDONESIAN_WEEKDAYS


def round_rupiah_half_up(value: Decimal | int) -> int:
    """Membulatkan nilai Decimal ke integer rupiah terdekat dengan metode ROUND_HALF_UP.

    Contoh:
    - 100.4 -> 100
    - 100.5 -> 101
    - -100.5 -> -101
    """
    if isinstance(value, bool):
        raise TypeError("Nilai boolean tidak valid sebagai nominal rupiah.")
    if isinstance(value, int):
        return value
    if not isinstance(value, Decimal):
        raise TypeError("Gunakan Decimal atau int untuk pembulatan rupiah, bukan float.")
    if not value.is_finite():
        raise ValueError("Nilai rupiah harus bersifat finite (bukan NaN atau Infinity).")
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def safe_float(value: float | Decimal | None, fallback: float = 0.0) -> float:
    """Memastikan output float selalu finite (tidak pernah NaN atau Infinity)."""
    if value is None:
        return fallback
    numeric = float(value)
    if not math.isfinite(numeric):
        return fallback
    return numeric


def format_rupiah(amount: int) -> str:
    """Memformat integer rupiah ke tampilan standar Indonesia: Rp100.000 atau -Rp30.000."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise TypeError(f"format_rupiah hanya menerima integer, bukan {type(amount).__name__}.")
    formatted = f"{abs(amount):,}".replace(",", ".")
    if amount < 0:
        return f"-Rp{formatted}"
    return f"Rp{formatted}"


def format_signed_rupiah(amount: int) -> str:
    """Memformat integer rupiah dengan tanda + atau - (+Rp30.000 / -Rp30.000 / Rp0)."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise TypeError(
            f"format_signed_rupiah hanya menerima integer, bukan {type(amount).__name__}."
        )
    if amount > 0:
        return f"+{format_rupiah(amount)}"
    return format_rupiah(amount)


def format_percentage(value: float | Decimal | None, decimals: int = 1, empty_label: str = "Belum Tersedia") -> str:
    """Memformat persentase secara aman tanpa pernah menampilkan NaN/Infinity."""
    if value is None:
        return empty_label
    numeric = float(value)
    if not math.isfinite(numeric):
        return empty_label
    formatted = f"{numeric:.{decimals}f}".replace(".", ",")
    return f"{formatted}%"


def format_pacing_index(value: float | Decimal | None, empty_label: str = "Belum Tersedia") -> str:
    """Memformat angka laju belanja dengan 2 angka desimal (format koma Indonesia, misal 0,95x)."""
    if value is None:
        return empty_label
    numeric = float(value)
    if not math.isfinite(numeric):
        return empty_label
    formatted = f"{numeric:.2f}".replace(".", ",")
    return f"{formatted}x"


def format_indonesian_date(target_date: date, include_weekday: bool = False) -> str:
    """Memformat tanggal ke Bahasa Indonesia, misalnya '15 Oktober 2026'."""
    month_name = INDONESIAN_MONTHS[target_date.month]
    base = f"{target_date.day} {month_name} {target_date.year}"
    if include_weekday:
        weekday_name = INDONESIAN_WEEKDAYS[target_date.weekday()]
        return f"{weekday_name}, {base}"
    return base


def format_month_year(year: int, month: int) -> str:
    """Memformat bulan dan tahun, misalnya 'November 2026'."""
    return f"{INDONESIAN_MONTHS[month]} {year}"
