"""Validasi ketat input pengguna dengan pesan error Bahasa Indonesia.

Aturan utama:
- Seluruh nominal uang wajib berupa integer rupiah (menolak float, boolean, atau teks desimal).
- Transaksi wajib memiliki nominal > 0, kategori valid, tanggal valid, dan deskripsi wajar.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from config.settings import ALLOWED_ACCOUNT_TYPES, VALIDATION_LIMITS


class ValidationError(ValueError):
    """Exception khusus untuk pelanggaran aturan validasi input pengguna."""


def validate_rupiah_amount(
    value: Any,
    field_label: str = "Nominal",
    *,
    allow_zero: bool = False,
) -> int:
    """Memvalidasi nominal uang agar murni integer rupiah (bukan float/bool)."""
    if value is None or isinstance(value, bool):
        raise ValidationError(f"{field_label} wajib diisi berupa bilangan bulat rupiah.")

    if isinstance(value, float):
        raise ValidationError(
            f"{field_label} tidak boleh menggunakan angka desimal (float). Gunakan bilangan bulat rupiah."
        )

    if isinstance(value, str):
        cleaned = value.strip().replace(".", "").replace(",", "")
        if "." in value or "," in value:
            # Cek apakah tanda titik/koma digunakan sebagai desimal (misal "10000.5" atau "100,5")
            parts_dot = value.strip().split(".")
            parts_comma = value.strip().split(",")
            if (len(parts_dot) == 2 and len(parts_dot[1]) != 3) or (
                len(parts_comma) == 2 and len(parts_comma[1]) != 3
            ):
                raise ValidationError(
                    f"{field_label} tidak boleh menggunakan desimal. Masukkan bilangan bulat rupiah (contoh: 100000)."
                )
        if not cleaned or not (cleaned.isdigit() or (cleaned.startswith("-") and cleaned[1:].isdigit())):
            raise ValidationError(
                f"{field_label} harus berupa angka bulat rupiah yang valid (contoh: 100000)."
            )
        parsed = int(cleaned)
    elif isinstance(value, int):
        parsed = value
    else:
        raise ValidationError(f"{field_label} harus berupa bilangan bulat rupiah.")

    min_allowed = 0 if allow_zero else VALIDATION_LIMITS.min_amount_rupiah
    if parsed < min_allowed:
        if allow_zero:
            raise ValidationError(f"{field_label} tidak boleh bernilai negatif.")
        raise ValidationError(f"{field_label} wajib lebih besar dari Rp0.")

    if parsed > VALIDATION_LIMITS.max_amount_rupiah:
        raise ValidationError(
            f"{field_label} melebihi batas maksimum yang wajar (Rp1.000.000.000.000)."
        )

    return parsed


def validate_date_value(value: Any, field_label: str = "Tanggal") -> date:
    """Memvalidasi tanggal menjadi objek `datetime.date` yang valid."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise ValidationError(
                f"{field_label} tidak valid. Gunakan format YYYY-MM-DD (contoh: 2026-11-15)."
            ) from exc
    raise ValidationError(f"{field_label} wajib berupa tanggal yang valid.")


def validate_description(description: Any) -> str:
    """Memvalidasi dan membersihkan deskripsi transaksi."""
    if description is None:
        return ""
    if not isinstance(description, str):
        raise ValidationError("Deskripsi transaksi harus berupa teks.")
    cleaned = description.strip()
    if len(cleaned) > VALIDATION_LIMITS.max_description_length:
        raise ValidationError(
            f"Deskripsi terlalu panjang (maksimal {VALIDATION_LIMITS.max_description_length} karakter)."
        )
    return cleaned


def validate_category_name(name: Any) -> str:
    """Memvalidasi nama kategori pengeluaran."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama kategori wajib diisi.")
    cleaned = name.strip()
    if len(cleaned) > VALIDATION_LIMITS.max_category_name_length:
        raise ValidationError(
            f"Nama kategori maksimal {VALIDATION_LIMITS.max_category_name_length} karakter."
        )
    return cleaned


def validate_allocation_percentages(
    savings_percentage: Any,
    reward_percentage: Any,
    next_month_buffer_percentage: Any,
) -> tuple[int, int, int]:
    """Memvalidasi bahwa persentase alokasi berupa integer 0..100 dan berjumlah tepat 100%."""
    values: list[int] = []
    labels = (
        ("Persentase tabungan", savings_percentage),
        ("Persentase reward", reward_percentage),
        ("Persentase buffer bulan berikutnya", next_month_buffer_percentage),
    )
    for label, raw in labels:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValidationError(f"{label} harus berupa bilangan bulat antara 0 hingga 100.")
        if raw < 0 or raw > 100:
            raise ValidationError(f"{label} harus berada pada rentang 0% sampai 100%.")
        values.append(raw)

    total = sum(values)
    if total != 100:
        raise ValidationError(
            f"Total persentase alokasi harus tepat 100% (saat ini {total}%)."
        )

    return values[0], values[1], values[2]


def validate_budget_period_input(
    *,
    year: Any,
    month: Any,
    monthly_budget: Any,
    default_daily_budget: Any,
    savings_percentage: Any = 80,
    reward_percentage: Any = 10,
    next_month_buffer_percentage: Any = 10,
    maximum_reward: Any = 100_000,
    rollover_release_percentage: Any = 100,
    max_daily_rollover_cap: Any = None,
    protected_savings_buffer: Any = 0,
) -> dict[str, int | None]:
    """Memvalidasi seluruh field konfigurasi periode budget bulanan (Phase 1 & Phase 2)."""
    if isinstance(year, bool) or not isinstance(year, int):
        raise ValidationError("Tahun periode wajib berupa bilangan bulat.")
    if year < VALIDATION_LIMITS.min_year or year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun periode harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    if isinstance(month, bool) or not isinstance(month, int) or month < 1 or month > 12:
        raise ValidationError("Bulan periode wajib antara 1 (Januari) hingga 12 (Desember).")

    clean_monthly = validate_rupiah_amount(monthly_budget, "Monthly budget", allow_zero=False)
    clean_daily = validate_rupiah_amount(
        default_daily_budget, "Default daily budget", allow_zero=False
    )
    if clean_daily > clean_monthly:
        raise ValidationError(
            "Default daily budget tidak boleh lebih besar daripada monthly budget."
        )

    clean_savings_pct, clean_reward_pct, clean_buffer_pct = validate_allocation_percentages(
        savings_percentage, reward_percentage, next_month_buffer_percentage
    )
    clean_max_reward = validate_rupiah_amount(
        maximum_reward, "Maksimum reward bulanan", allow_zero=True
    )

    if (
        isinstance(rollover_release_percentage, bool)
        or not isinstance(rollover_release_percentage, int)
        or rollover_release_percentage < 0
        or rollover_release_percentage > 100
    ):
        raise ValidationError(
            "Persentase pelepasan rollover (rollover_release_percentage) wajib bilangan bulat 0 hingga 100."
        )

    clean_rollover_cap: int | None
    if max_daily_rollover_cap is None or max_daily_rollover_cap == 0:
        clean_rollover_cap = None
    else:
        clean_rollover_cap = validate_rupiah_amount(
            max_daily_rollover_cap, "Maksimum rollover harian", allow_zero=True
        )
        if clean_rollover_cap == 0:
            clean_rollover_cap = None

    clean_protected_buffer = validate_rupiah_amount(
        protected_savings_buffer, "Protected savings buffer", allow_zero=True
    )
    if clean_protected_buffer > clean_monthly:
        raise ValidationError(
            "Protected savings buffer tidak boleh melebihi monthly budget."
        )

    return {
        "year": year,
        "month": month,
        "monthly_budget": clean_monthly,
        "default_daily_budget": clean_daily,
        "savings_percentage": clean_savings_pct,
        "reward_percentage": clean_reward_pct,
        "next_month_buffer_percentage": clean_buffer_pct,
        "maximum_reward": clean_max_reward,
        "rollover_release_percentage": rollover_release_percentage,
        "max_daily_rollover_cap": clean_rollover_cap,
        "protected_savings_buffer": clean_protected_buffer,
    }


def validate_transaction_input(
    *,
    transaction_date: Any,
    amount: Any,
    category_id: Any,
    description: Any = "",
    is_reward: Any = False,
    is_complete: Any = True,
    transaction_type: str = "expense",
    require_category: bool = True,
    account_id: Any = None,
    idempotency_hash: Any = None,
) -> dict[str, Any]:
    """Memvalidasi input pencatatan atau pembaruan transaksi pengeluaran."""
    clean_date = validate_date_value(transaction_date, "Tanggal transaksi")
    if clean_date.year < VALIDATION_LIMITS.min_year or clean_date.year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun tanggal transaksi harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    clean_amount = validate_rupiah_amount(amount, "Nominal pengeluaran", allow_zero=False)

    if transaction_type not in VALIDATION_LIMITS.allowed_transaction_types:
        raise ValidationError(
            f"Tipe transaksi '{transaction_type}' tidak didukung (hanya 'expense')."
        )

    clean_category_id: int | None
    if category_id is None:
        if require_category:
            raise ValidationError("Kategori pengeluaran wajib dipilih.")
        clean_category_id = None
    else:
        if isinstance(category_id, bool) or not isinstance(category_id, int) or category_id <= 0:
            raise ValidationError("Kategori pengeluaran tidak valid.")
        clean_category_id = category_id

    clean_account_id: int | None
    if account_id is None:
        clean_account_id = None
    else:
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
            raise ValidationError("Akun sumber dana tidak valid.")
        clean_account_id = account_id

    clean_hash: str | None
    if idempotency_hash is None or (isinstance(idempotency_hash, str) and not idempotency_hash.strip()):
        clean_hash = None
    elif isinstance(idempotency_hash, str):
        clean_hash = idempotency_hash.strip()
    else:
        raise ValidationError("Idempotency hash harus berupa teks.")

    clean_description = validate_description(description)

    if not isinstance(is_reward, bool):
        raise ValidationError("Penanda pengeluaran reward harus berupa nilai benar/salah.")
    if not isinstance(is_complete, bool):
        raise ValidationError("Status kelengkapan transaksi harus berupa nilai benar/salah.")

    return {
        "transaction_date": clean_date,
        "transaction_type": transaction_type,
        "amount": clean_amount,
        "category_id": clean_category_id,
        "description": clean_description,
        "is_reward": is_reward,
        "is_complete": is_complete,
        "account_id": clean_account_id,
        "idempotency_hash": clean_hash,
    }


def validate_account_input(
    *,
    name: Any,
    account_type: Any,
    initial_balance: Any = 0,
) -> dict[str, Any]:
    """Memvalidasi input pembuatan akun personal ledger."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama akun wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > VALIDATION_LIMITS.max_account_name_length:
        raise ValidationError(
            f"Nama akun maksimal {VALIDATION_LIMITS.max_account_name_length} karakter."
        )

    if not isinstance(account_type, str) or account_type.strip() not in ALLOWED_ACCOUNT_TYPES:
        allowed_str = ", ".join(ALLOWED_ACCOUNT_TYPES)
        raise ValidationError(f"Tipe akun tidak valid. Pilihan yang didukung: {allowed_str}.")

    clean_balance = validate_rupiah_amount(initial_balance, "Saldo awal akun", allow_zero=True)
    return {
        "name": clean_name,
        "account_type": account_type.strip(),
        "initial_balance": clean_balance,
    }


def validate_income_input(
    *,
    account_id: Any,
    entry_date: Any,
    amount: Any,
    source: Any,
    notes: Any = "",
    idempotency_hash: Any = None,
) -> dict[str, Any]:
    """Memvalidasi input pencatatan pemasukan kas (`income_entries`)."""
    if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
        raise ValidationError("Akun tujuan pemasukan wajib dipilih dan valid.")

    clean_date = validate_date_value(entry_date, "Tanggal pemasukan")
    if clean_date.year < VALIDATION_LIMITS.min_year or clean_date.year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun tanggal pemasukan harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    clean_amount = validate_rupiah_amount(amount, "Nominal pemasukan", allow_zero=False)

    if not isinstance(source, str) or not source.strip():
        raise ValidationError("Sumber / kategori pemasukan wajib diisi.")
    clean_source = source.strip()
    if len(clean_source) > VALIDATION_LIMITS.max_category_name_length:
        raise ValidationError(
            f"Sumber pemasukan maksimal {VALIDATION_LIMITS.max_category_name_length} karakter."
        )

    clean_notes = validate_description(notes)

    clean_hash: str | None
    if idempotency_hash is None or (isinstance(idempotency_hash, str) and not idempotency_hash.strip()):
        clean_hash = None
    elif isinstance(idempotency_hash, str):
        clean_hash = idempotency_hash.strip()
    else:
        raise ValidationError("Idempotency hash harus berupa teks.")

    return {
        "account_id": account_id,
        "entry_date": clean_date,
        "amount": clean_amount,
        "source": clean_source,
        "notes": clean_notes,
        "idempotency_hash": clean_hash,
    }


def validate_transfer_input(
    *,
    from_account_id: Any,
    to_account_id: Any,
    transfer_date: Any,
    amount: Any,
    fee_amount: Any = 0,
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input transfer antar-akun (`account_transfers`)."""
    if isinstance(from_account_id, bool) or not isinstance(from_account_id, int) or from_account_id <= 0:
        raise ValidationError("Akun asal transfer wajib dipilih dan valid.")
    if isinstance(to_account_id, bool) or not isinstance(to_account_id, int) or to_account_id <= 0:
        raise ValidationError("Akun tujuan transfer wajib dipilih dan valid.")
    if from_account_id == to_account_id:
        raise ValidationError("Akun asal dan akun tujuan transfer harus berbeda.")

    clean_date = validate_date_value(transfer_date, "Tanggal transfer")
    if clean_date.year < VALIDATION_LIMITS.min_year or clean_date.year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun tanggal transfer harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    clean_amount = validate_rupiah_amount(amount, "Nominal transfer", allow_zero=False)
    clean_fee = validate_rupiah_amount(fee_amount, "Biaya admin transfer", allow_zero=True)
    clean_notes = validate_description(notes)

    return {
        "from_account_id": from_account_id,
        "to_account_id": to_account_id,
        "transfer_date": clean_date,
        "amount": clean_amount,
        "fee_amount": clean_fee,
        "notes": clean_notes,
    }


def validate_reconciliation_input(
    *,
    account_id: Any,
    reconciliation_date: Any,
    actual_balance: Any,
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input rekonsiliasi saldo aktual akun (`balance_reconciliations`)."""
    if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
        raise ValidationError("Akun untuk rekonsiliasi wajib dipilih dan valid.")

    clean_date = validate_date_value(reconciliation_date, "Tanggal rekonsiliasi")
    if clean_date.year < VALIDATION_LIMITS.min_year or clean_date.year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun tanggal rekonsiliasi harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    clean_actual = validate_rupiah_amount(actual_balance, "Saldo aktual akun", allow_zero=True)
    clean_notes = validate_description(notes)

    return {
        "account_id": account_id,
        "reconciliation_date": clean_date,
        "actual_balance": clean_actual,
        "notes": clean_notes,
    }
