"""Utilitas pemformatan rupiah, persentase, angka aman, dan tanggal Indonesia."""

from __future__ import annotations

import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from utils.date_utils import (
    INDONESIAN_MONTHS,
    INDONESIAN_MONTHS_SHORT,
    INDONESIAN_WEEKDAYS,
    get_days_in_month,
)

MoneyAmount = int | float
MONEY_QUANT = Decimal("0.01")


def to_money_decimal(value: MoneyAmount | Decimal | str) -> Decimal:
    """Mengonversi nilai numerik menjadi Decimal eksak dengan presisi 2 angka desimal (sen)."""
    if isinstance(value, bool):
        raise TypeError("Nilai boolean tidak valid sebagai nominal rupiah.")
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Nilai rupiah harus bersifat finite (bukan NaN atau Infinity).")
        d = Decimal(str(value))
    elif isinstance(value, str):
        return parse_nominal_decimal(value, allow_zero=True, allow_negative=True)
    else:
        raise TypeError(f"Nominal rupiah harus berupa angka, bukan {type(value).__name__}.")

    if not d.is_finite():
        raise ValueError("Nilai rupiah harus bersifat finite (bukan NaN atau Infinity).")
    return d.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def to_money_number(value: MoneyAmount | Decimal) -> MoneyAmount:
    """Mengembalikan int bila nominal bulat, atau float tepat 2 desimal bila memiliki sen."""
    d = to_money_decimal(value)
    if d == Decimal("0.00"):
        return 0
    if d == d.to_integral_value():
        return int(d)
    return float(d)


def round_money(value: Decimal | MoneyAmount) -> MoneyAmount:
    """Membulatkan nilai moneter ke 2 angka desimal (ROUND_HALF_UP) bebas error floating-point."""
    return to_money_number(to_money_decimal(value))


def sum_money(values: Any) -> MoneyAmount:
    """Menjumlahkan kumpulan nilai moneter menggunakan Decimal agar bebas galat floating-point."""
    total = Decimal("0.00")
    for item in values:
        if item is not None:
            total += to_money_decimal(item)
    return to_money_number(total)


def _validate_thousand_groups(int_part: str, sep: str) -> str | None:
    """Memvalidasi bagian integer dengan pemisah ribuan (`.` atau `,`) lalu mengembalikan digit polos."""
    parts = int_part.split(sep)
    if len(parts) < 2:
        return None
    if not parts[0].isdigit() or not (1 <= len(parts[0]) <= 3):
        return None
    if any(len(p) != 3 or not p.isdigit() for p in parts[1:]):
        return None
    return "".join(parts)


def parse_nominal_decimal(
    raw: Any,
    *,
    field_label: str = "Nominal",
    allow_zero: bool = False,
    allow_negative: bool = False,
    round_extra_decimals: bool = False,
) -> Decimal:
    """Parser nominal rupiah tunggal mendukung pemisah ribuan & hingga 2 angka sen.

    Contoh yang didukung:
    - `745142.89` -> `Decimal('745142.89')`
    - `745142,89` -> `Decimal('745142.89')`
    - `745.142,89` -> `Decimal('745142.89')`
    - `745,142.89` -> `Decimal('745142.89')`
    - `100.000` -> `Decimal('100000.00')`
    - `3.000.000,00` -> `Decimal('3000000.00')`
    - `Rp 745.142,89` -> `Decimal('745142.89')`
    """
    if raw is None:
        if allow_zero:
            return Decimal("0.00")
        raise ValueError(f"{field_label} wajib diisi.")

    if isinstance(raw, bool):
        raise ValueError(f"{field_label} harus berupa angka nominal yang valid.")

    if isinstance(raw, Decimal):
        if not raw.is_finite():
            raise ValueError(f"{field_label} tidak valid (bukan angka finite).")
        if not round_extra_decimals and raw != raw.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP):
            raise ValueError(
                f"{field_label} hanya mendukung maksimal 2 angka di belakang koma (contoh: 745.142,89)."
            )
        parsed = raw.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    elif isinstance(raw, int):
        parsed = Decimal(raw).quantize(MONEY_QUANT)
    elif isinstance(raw, float):
        if not math.isfinite(raw):
            raise ValueError(f"{field_label} tidak valid (bukan angka finite).")
        dec = Decimal(str(raw))
        if not round_extra_decimals and dec != dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP):
            raise ValueError(
                f"{field_label} hanya mendukung maksimal 2 angka di belakang koma (contoh: 745.142,89)."
            )
        parsed = dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            if allow_zero:
                return Decimal("0.00")
            raise ValueError(f"{field_label} wajib diisi.")

        negative = False
        # Izinkan tanda minus sebelum atau sesudah prefix Rp (mis. "-Rp 100.000" atau "Rp -100.000")
        text = re.sub(r"\s+", "", text)
        if text.startswith("-"):
            negative = True
            text = text[1:]
        elif text.startswith("+"):
            text = text[1:]

        text = re.sub(r"(?i)^idr", "", text)
        text = re.sub(r"(?i)^rp\.?", "", text)

        if text.startswith("-"):
            negative = True
            text = text[1:]
        elif text.startswith("+"):
            text = text[1:]

        if not text:
            raise ValueError(f"{field_label} harus berupa angka yang valid (contoh: 100.000 atau 745.142,89).")

        has_dot = "." in text
        has_comma = "," in text

        try:
            if has_dot and has_comma:
                last_dot = text.rfind(".")
                last_comma = text.rfind(",")
                if last_comma > last_dot:
                    # Format Indonesia: 745.142,89
                    int_str, frac_str = text.rsplit(",", 1)
                    if "," in int_str:
                        raise ValueError("Format pemisah ribuan tidak valid.")
                    clean_int = _validate_thousand_groups(int_str, ".")
                    if clean_int is None:
                        raise ValueError("Format pemisah ribuan titik tidak valid.")
                else:
                    # Format m-Banking / Internasional: 745,142.89
                    int_str, frac_str = text.rsplit(".", 1)
                    if "." in int_str:
                        raise ValueError("Format pemisah ribuan tidak valid.")
                    clean_int = _validate_thousand_groups(int_str, ",")
                    if clean_int is None:
                        raise ValueError("Format pemisah ribuan koma tidak valid.")

                if not frac_str.isdigit():
                    raise ValueError("Bagian sen harus berupa angka.")
                if len(frac_str) == 0 or (len(frac_str) > 2 and not round_extra_decimals):
                    raise ValueError(
                        f"{field_label} hanya mendukung maksimal 2 angka di belakang koma (contoh: 745.142,89)."
                    )
                parsed = Decimal(f"{clean_int}.{frac_str}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

            elif has_comma:
                parts = text.split(",")
                if len(parts) == 2:
                    left, right = parts
                    if not left.isdigit() or not right.isdigit():
                        raise ValueError("Format nominal koma tidak valid.")
                    if len(right) in (1, 2):
                        parsed = Decimal(f"{left}.{right}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                    elif len(right) == 3 and 1 <= len(left) <= 3 and left != "0":
                        # Pemisah ribuan internasional, mis. 100,000
                        parsed = Decimal(f"{left}{right}").quantize(MONEY_QUANT)
                    elif round_extra_decimals and len(right) > 2:
                        parsed = Decimal(f"{left}.{right}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                    else:
                        raise ValueError(
                            f"{field_label} hanya mendukung maksimal 2 angka di belakang koma (contoh: 745.142,89)."
                        )
                elif (
                    len(parts) > 2
                    and parts[-1].isdigit()
                    and len(parts[-1]) in (1, 2)
                ):
                    clean_int = _validate_thousand_groups(",".join(parts[:-1]), ",")
                    if clean_int is None:
                        raise ValueError(f"{field_label} tidak valid (contoh: 100.000 atau 745.142,89).")
                    parsed = Decimal(f"{clean_int}.{parts[-1]}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                else:
                    clean_int = _validate_thousand_groups(text, ",")
                    if clean_int is None:
                        raise ValueError(f"{field_label} tidak valid (contoh: 100.000 atau 745.142,89).")
                    parsed = Decimal(clean_int).quantize(MONEY_QUANT)

            elif has_dot:
                parts = text.split(".")
                if len(parts) == 2:
                    left, right = parts
                    if not left.isdigit() or not right.isdigit():
                        raise ValueError("Format nominal titik tidak valid.")
                    if len(right) in (1, 2):
                        # Format m-Banking / desimal titik: 745142.89
                        parsed = Decimal(f"{left}.{right}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                    elif len(right) == 3 and 1 <= len(left) <= 3 and left != "0":
                        # Pemisah ribuan Indonesia: 100.000 atau 745.142
                        parsed = Decimal(f"{left}{right}").quantize(MONEY_QUANT)
                    elif round_extra_decimals and len(right) > 2:
                        parsed = Decimal(f"{left}.{right}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                    else:
                        raise ValueError(
                            f"{field_label} tidak valid. Gunakan titik untuk ribuan atau koma untuk 2 angka sen (contoh: 745.142,89)."
                        )
                elif (
                    len(parts) > 2
                    and parts[-1].isdigit()
                    and (len(parts[-1]) in (1, 2) or (round_extra_decimals and len(parts[-1]) > 3))
                ):
                    clean_int = _validate_thousand_groups(".".join(parts[:-1]), ".")
                    if clean_int is None:
                        raise ValueError(f"{field_label} tidak valid (contoh: 3.000.000 atau 745.142,89).")
                    parsed = Decimal(f"{clean_int}.{parts[-1]}").quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
                else:
                    clean_int = _validate_thousand_groups(text, ".")
                    if clean_int is None:
                        raise ValueError(f"{field_label} tidak valid (contoh: 3.000.000 atau 745.142,89).")
                    parsed = Decimal(clean_int).quantize(MONEY_QUANT)
            else:
                if not text.isdigit():
                    raise ValueError(f"{field_label} harus berupa angka yang valid (contoh: 100.000 atau 745.142,89).")
                parsed = Decimal(text).quantize(MONEY_QUANT)
        except InvalidOperation as exc:
            raise ValueError(
                f"{field_label} harus berupa angka nominal yang valid (contoh: 100.000 atau 745.142,89)."
            ) from exc

        if negative:
            parsed = -parsed
    else:
        raise ValueError(f"{field_label} harus berupa angka nominal yang valid.")

    if parsed < Decimal("0.00") and not allow_negative:
        if not allow_zero:
            raise ValueError(f"{field_label} wajib lebih besar dari Rp0.")
        raise ValueError(f"{field_label} tidak boleh bernilai negatif.")
    if parsed == Decimal("0.00") and not allow_zero:
        raise ValueError(f"{field_label} wajib lebih besar dari Rp0.")
    return parsed


def round_rupiah_half_up(value: Decimal | int | float) -> int:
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
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Nilai rupiah harus bersifat finite (bukan NaN atau Infinity).")
        value = Decimal(str(value))
    if not isinstance(value, Decimal):
        raise TypeError("Gunakan Decimal, int, atau float untuk pembulatan rupiah.")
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


def format_nominal_plain(amount: MoneyAmount | Decimal) -> str:
    """Memformat nominal polos Indonesia tanpa 'Rp' (mis. '3.000.000' atau '745.142,89')."""
    d = to_money_decimal(amount)
    is_neg = d < Decimal("0.00")
    abs_d = abs(d)
    whole = int(abs_d)
    cents = int((abs_d - Decimal(whole)) * 100)
    whole_str = f"{whole:,}".replace(",", ".")
    body = f"{whole_str},{cents:02d}" if cents > 0 else whole_str
    return f"-{body}" if is_neg else body


def format_rupiah(amount: MoneyAmount | Decimal) -> str:
    """Format Rupiah pintar: tampilkan sen jika tidak bulat (Rp745.142,89), ringkas tanpa ,00 jika bulat (Rp3.000.000)."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float, Decimal)):
        raise TypeError(f"format_rupiah hanya menerima angka (int/float/Decimal), bukan {type(amount).__name__}.")
    d = to_money_decimal(amount)
    is_neg = d < Decimal("0.00")
    plain = format_nominal_plain(abs(d))
    if is_neg:
        return f"-Rp{plain}"
    return f"Rp{plain}"


def format_signed_rupiah(amount: MoneyAmount | Decimal) -> str:
    """Memformat rupiah dengan tanda + atau - (+Rp30.000 / -Rp30.000 / Rp0 / +Rp745.142,89)."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float, Decimal)):
        raise TypeError(
            f"format_signed_rupiah hanya menerima angka (int/float/Decimal), bukan {type(amount).__name__}."
        )
    d = to_money_decimal(amount)
    if d > Decimal("0.00"):
        return f"+{format_rupiah(d)}"
    return format_rupiah(d)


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


def format_period_range_short(start_date: date, end_date: date) -> str:
    """Memformat rentang periode ringkas: 'Desember 2026' bila penuh 1 bulan, atau '26 Des - 24 Jan 2027'."""
    if start_date == end_date:
        return f"{start_date.day} {INDONESIAN_MONTHS_SHORT[start_date.month]} {start_date.year}"
    if (
        start_date.year == end_date.year
        and start_date.month == end_date.month
        and start_date.day == 1
        and end_date.day == get_days_in_month(start_date.year, start_date.month)
    ):
        return format_month_year(start_date.year, start_date.month)
    return (
        f"{start_date.day} {INDONESIAN_MONTHS_SHORT[start_date.month]} - "
        f"{end_date.day} {INDONESIAN_MONTHS_SHORT[end_date.month]} {end_date.year}"
    )


def format_period_range_full(start_date: date, end_date: date) -> str:
    """Memformat rentang periode lengkap termasuk tahun di sisi awal bila lintas tahun."""
    if start_date.year != end_date.year:
        return (
            f"{start_date.day} {INDONESIAN_MONTHS_SHORT[start_date.month]} {start_date.year} - "
            f"{end_date.day} {INDONESIAN_MONTHS_SHORT[end_date.month]} {end_date.year}"
        )
    return format_period_range_short(start_date, end_date)
