"""Validasi ketat input pengguna dengan pesan error Bahasa Indonesia.

Aturan utama:
- Seluruh nominal uang mendukung presisi hingga 2 angka desimal/sen (menolak boolean, NaN, atau >2 angka sen).
- Transaksi wajib memiliki nominal > 0, kategori valid, tanggal valid, dan deskripsi wajar.
"""

from __future__ import annotations

from decimal import Decimal
from datetime import date, datetime, timedelta
import re
from typing import Any

from config.settings import (
    ALLOWED_ACCOUNT_TYPES,
    ALLOWED_ASSET_GROUPS,
    ALLOWED_LIABILITY_GROUPS,
    ALLOWED_LOCKED_POCKET_TYPES,
    ALLOWED_REIMBURSEMENT_DIRECTIONS,
    VALIDATION_LIMITS,
)
from utils.date_utils import get_month_date_range, get_today_wib
from utils.formatting import (
    MoneyAmount,
    parse_nominal_decimal,
    to_money_decimal,
    to_money_number,
)


class ValidationError(ValueError):
    """Exception khusus untuk pelanggaran aturan validasi input pengguna."""


def validate_rupiah_amount(
    value: Any,
    field_label: str = "Nominal",
    *,
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> MoneyAmount:
    """Memvalidasi nominal uang mendukung hingga 2 angka sen (contoh: 745.142,89 atau 3.000.000)."""
    if value is None or isinstance(value, bool):
        raise ValidationError(f"{field_label} wajib diisi berupa angka nominal rupiah.")

    try:
        parsed = parse_nominal_decimal(
            value,
            field_label=field_label,
            allow_zero=allow_zero,
            allow_negative=allow_negative,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    max_limit = Decimal(VALIDATION_LIMITS.max_amount_rupiah)
    if abs(parsed) > max_limit:
        raise ValidationError(
            f"{field_label} melebihi batas maksimum yang wajar (Rp1.000.000.000.000)."
        )

    return to_money_number(parsed)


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


def validate_category_budget_scope(scope: Any) -> str:
    """Memvalidasi tipe budget kategori ('daily' = Harian, 'special' = Budget Khusus)."""
    if scope is None:
        return "daily"
    if not isinstance(scope, str):
        raise ValidationError("Tipe budget kategori harus 'daily' (Harian) atau 'special' (Budget Khusus).")
    cleaned = scope.strip().lower()
    if not cleaned:
        return "daily"
    if cleaned not in ("daily", "special"):
        raise ValidationError("Tipe budget kategori harus 'daily' (Harian) atau 'special' (Budget Khusus).")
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
    effective_start_date: Any = None,
    effective_end_date: Any = None,
) -> dict[str, Any]:
    """Memvalidasi seluruh field konfigurasi periode budget bulanan termasuk cutoff tanggal mulai & akhir efektif."""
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

    clean_rollover_cap: MoneyAmount | None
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

    clean_eff_start: date | None = None
    if effective_start_date is not None and str(effective_start_date).strip():
        clean_eff_start = validate_date_value(effective_start_date, "Tanggal mulai periode")
        if (
            clean_eff_start.year < VALIDATION_LIMITS.min_year
            or clean_eff_start.year > VALIDATION_LIMITS.max_year
        ):
            raise ValidationError(
                f"Tahun tanggal mulai periode harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
            )

    clean_eff_end: date | None = None
    if effective_end_date is not None and str(effective_end_date).strip():
        clean_eff_end = validate_date_value(effective_end_date, "Tanggal akhir periode")
        if (
            clean_eff_end.year < VALIDATION_LIMITS.min_year
            or clean_eff_end.year > VALIDATION_LIMITS.max_year
        ):
            raise ValidationError(
                f"Tahun tanggal akhir periode harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
            )

    month_start, month_end = get_month_date_range(year, month)
    resolved_start = clean_eff_start if clean_eff_start is not None else month_start
    resolved_end = clean_eff_end if clean_eff_end is not None else month_end
    if resolved_end < resolved_start:
        raise ValidationError(
            "Tanggal akhir periode tidak boleh lebih awal dari tanggal mulai periode."
        )
    duration_days = (resolved_end - resolved_start).days + 1
    if duration_days < 1 or duration_days > 62:
        raise ValidationError(
            f"Durasi periode harus antara 1 sampai 62 hari (saat ini {duration_days} hari)."
        )
    if clean_eff_start is not None or clean_eff_end is not None:
        target_ym = year * 12 + (month - 1)
        start_ym = resolved_start.year * 12 + (resolved_start.month - 1)
        end_ym = resolved_end.year * 12 + (resolved_end.month - 1)
        mid_date = resolved_start + timedelta(days=(resolved_end - resolved_start).days // 2)
        mid_ym = mid_date.year * 12 + (mid_date.month - 1)
        if not (
            abs(start_ym - target_ym) <= 1
            or abs(end_ym - target_ym) <= 1
            or abs(mid_ym - target_ym) <= 1
        ):
            raise ValidationError(
                "Rentang tanggal periode terlalu jauh dari bulan slot yang dipilih (maksimal selisih 1 bulan)."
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
        "effective_start_date": clean_eff_start,
        "effective_end_date": clean_eff_end,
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
    locked_pocket_id: Any = None,
    split_bill_id: Any = None,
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

    clean_pocket_id: int | None
    if locked_pocket_id is None:
        clean_pocket_id = None
    else:
        if isinstance(locked_pocket_id, bool) or not isinstance(locked_pocket_id, int) or locked_pocket_id <= 0:
            raise ValidationError("Pos Terkunci yang dipilih tidak valid.")
        clean_pocket_id = locked_pocket_id

    clean_split_id: int | None
    if split_bill_id is None:
        clean_split_id = None
    else:
        if isinstance(split_bill_id, bool) or not isinstance(split_bill_id, int) or split_bill_id <= 0:
            raise ValidationError("ID Split Bill tidak valid.")
        clean_split_id = split_bill_id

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
    if is_reward and clean_pocket_id is not None:
        raise ValidationError("Pilih salah satu: dana Reward atau Ambil dari Pos Terkunci.")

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
        "locked_pocket_id": clean_pocket_id,
        "split_bill_id": clean_split_id,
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

    clean_actual = validate_rupiah_amount(actual_balance, "Saldo aktual akun", allow_zero=True, allow_negative=True)
    clean_notes = validate_description(notes)

    return {
        "account_id": account_id,
        "reconciliation_date": clean_date,
        "actual_balance": clean_actual,
        "notes": clean_notes,
    }


def validate_funding_mode(mode: Any) -> str:
    """Memvalidasi mode sumber budget: 'manual' atau 'accounts'."""
    if not isinstance(mode, str) or mode.strip() not in ("manual", "accounts"):
        raise ValidationError("Mode sumber budget harus 'manual' atau 'accounts'.")
    return mode.strip()


def validate_reimbursement_input(
    *,
    direction: Any,
    transaction_date: Any,
    counterparty: Any,
    description: Any = "",
    category_id: Any = None,
    total_amount: Any,
    personal_share: Any = 0,
    reimbursable_amount: Any = None,
    split_count: Any = 1,
    account_id: Any = None,
    due_date: Any = None,
    debt_category: Any = "",
    split_bill_id: Any = None,
) -> dict[str, Any]:
    """Memvalidasi input catatan utang, piutang, talangan, dan split bill."""
    if not isinstance(direction, str) or direction.strip() not in ALLOWED_REIMBURSEMENT_DIRECTIONS:
        raise ValidationError("Arah catatan harus 'receivable' (Piutang) atau 'payable' (Utang).")
    clean_dir = direction.strip()

    clean_date = validate_date_value(transaction_date, "Tanggal transaksi")
    if clean_date.year < VALIDATION_LIMITS.min_year or clean_date.year > VALIDATION_LIMITS.max_year:
        raise ValidationError(
            f"Tahun tanggal harus antara {VALIDATION_LIMITS.min_year} dan {VALIDATION_LIMITS.max_year}."
        )

    if not isinstance(counterparty, str) or not counterparty.strip():
        raise ValidationError("Nama teman atau pihak terkait wajib diisi.")
    clean_counterparty = counterparty.strip()
    if len(clean_counterparty) > 80:
        raise ValidationError("Nama pihak terkait maksimal 80 karakter.")

    clean_desc = validate_description(description)

    clean_total = validate_rupiah_amount(total_amount, "Total tagihan", allow_zero=False)
    clean_personal = validate_rupiah_amount(personal_share, "Porsi pribadi", allow_zero=True)

    if isinstance(split_count, bool) or not isinstance(split_count, int) or split_count < 1 or split_count > 100:
        raise ValidationError("Jumlah orang untuk bagi rata harus bilangan bulat antara 1 sampai 100.")

    if clean_dir == "receivable":
        if to_money_decimal(clean_personal) >= to_money_decimal(clean_total):
            raise ValidationError(
                "Untuk Piutang, porsi pribadi harus lebih kecil dari total tagihan."
            )
        derived_reimb = to_money_number(to_money_decimal(clean_total) - to_money_decimal(clean_personal))
        if reimbursable_amount is not None:
            clean_reimb = validate_rupiah_amount(reimbursable_amount, "Nominal piutang", allow_zero=False)
            if to_money_decimal(clean_reimb) != to_money_decimal(derived_reimb):
                clean_reimb = derived_reimb
        else:
            clean_reimb = derived_reimb
    else:
        if reimbursable_amount is not None:
            clean_reimb = validate_rupiah_amount(reimbursable_amount, "Nominal utang", allow_zero=False)
        else:
            clean_reimb = clean_personal if to_money_decimal(clean_personal) > Decimal("0.00") else clean_total
        if to_money_decimal(clean_reimb) > to_money_decimal(clean_total):
            raise ValidationError("Nominal utang tidak boleh melebihi total tagihan.")
        if to_money_decimal(clean_personal) > to_money_decimal(clean_reimb):
            raise ValidationError("Porsi pribadi tidak boleh melebihi nominal utang.")

    clean_cat_id: int | None
    if category_id is None:
        clean_cat_id = None
    else:
        if isinstance(category_id, bool) or not isinstance(category_id, int) or category_id <= 0:
            raise ValidationError("Kategori tidak valid.")
        clean_cat_id = category_id

    clean_acc_id: int | None
    if account_id is None:
        clean_acc_id = None
    else:
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
            raise ValidationError("Akun sumber dana tidak valid.")
        clean_acc_id = account_id

    clean_due = (
        validate_date_value(due_date, "Tanggal jatuh tempo")
        if due_date is not None and str(due_date).strip()
        else None
    )
    clean_debt_cat = str(debt_category or "").strip()[:60]
    clean_split_id = int(split_bill_id) if isinstance(split_bill_id, int) and split_bill_id > 0 else None

    if clean_dir == "payable" and clean_acc_id is not None:
        if clean_split_id is not None:
            raise ValidationError("Utang dari Split Bill tidak dapat dicairkan langsung ke dompet.")
        if to_money_decimal(clean_personal) > Decimal("0.00"):
            raise ValidationError(
                "Pinjaman masuk dompet wajib memiliki porsi pribadi Rp0 agar tidak memotong budget harian."
            )

    return {
        "direction": clean_dir,
        "transaction_date": clean_date,
        "counterparty": clean_counterparty,
        "description": clean_desc,
        "category_id": clean_cat_id,
        "total_amount": clean_total,
        "personal_share": clean_personal,
        "reimbursable_amount": clean_reimb,
        "split_count": split_count,
        "account_id": clean_acc_id,
        "due_date": clean_due,
        "debt_category": clean_debt_cat,
        "split_bill_id": clean_split_id,
    }


def validate_reimbursement_payment_input(
    *,
    account_id: Any,
    payment_date: Any = None,
    amount: Any,
    notes: Any = "",
    allow_null_account: bool = False,
) -> dict[str, Any]:
    """Memvalidasi input cicilan atau pelunasan utang dan piutang."""
    if account_id is None and allow_null_account:
        clean_account_id: int | None = None
    elif isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
        raise ValidationError("Pilih dompet/rekening yang valid untuk mencatat pembayaran.")
    else:
        clean_account_id = account_id
    clean_date = (
        validate_date_value(payment_date, "Tanggal pembayaran")
        if payment_date is not None and str(payment_date).strip()
        else get_today_wib()
    )
    clean_amount = validate_rupiah_amount(amount, "Nominal pembayaran", allow_zero=False)
    clean_notes = validate_description(notes)
    return {
        "account_id": clean_account_id,
        "payment_date": clean_date,
        "amount": clean_amount,
        "notes": clean_notes,
    }


def validate_locked_pocket_input(
    *,
    name: Any,
    pocket_type: Any = "savings_buffer",
    allocated_amount: Any = 0,
    account_id: Any = None,
    notes: Any = "",
    is_active: Any = True,
) -> dict[str, Any]:
    """Memvalidasi input Pos Terkunci (non-operasional)."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama Pos Terkunci wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 60:
        raise ValidationError("Nama Pos Terkunci maksimal 60 karakter.")
    clean_type = str(pocket_type or "savings_buffer").strip()
    if clean_type not in ALLOWED_LOCKED_POCKET_TYPES:
        raise ValidationError(
            "Tipe Pos Terkunci harus 'savings_buffer' (Tabungan / Buffer), 'routine_obligation' (Kewajiban Rutin), atau 'other'."
        )
    clean_amt = validate_rupiah_amount(allocated_amount, "Nominal Pos Terkunci", allow_zero=True)
    clean_acc: int | None = None
    if account_id is not None and str(account_id).strip():
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id <= 0:
            raise ValidationError("Rekening acuan Pos Terkunci tidak valid.")
        clean_acc = account_id
    clean_notes = validate_description(notes)
    return {
        "name": clean_name,
        "pocket_type": clean_type,
        "allocated_amount": clean_amt,
        "account_id": clean_acc,
        "notes": clean_notes,
        "is_active": bool(is_active),
    }


def validate_wealth_custom_category_input(
    *,
    entity_type: Any,
    name: Any,
    parent_group: Any,
) -> dict[str, str]:
    """Memvalidasi kategori custom Mode Kekayaan beserta pemetaan grup induk wajib."""
    clean_type = str(entity_type or "").strip().lower()
    if clean_type not in ("asset", "liability", "goal"):
        raise ValidationError("Tipe kategori custom harus 'asset', 'liability', atau 'goal'.")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama kategori custom wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 60:
        raise ValidationError("Nama kategori custom maksimal 60 karakter.")
    clean_parent = str(parent_group or "").strip().lower()
    if clean_type == "asset" and clean_parent not in ALLOWED_ASSET_GROUPS:
        raise ValidationError(
            "Grup induk Aset wajib dipilih: 'liquid' (Kas Likuid), 'investment' (Investasi Produktif), atau 'fixed' (Aset Tetap)."
        )
    if clean_type == "liability" and clean_parent not in ALLOWED_LIABILITY_GROUPS:
        raise ValidationError(
            "Grup induk Utang wajib dipilih: 'short_term' (Utang Jangka Pendek) atau 'long_term' (Utang Jangka Panjang)."
        )
    if clean_type == "goal":
        clean_parent = "goal"
    return {
        "entity_type": clean_type,
        "name": clean_name,
        "parent_group": clean_parent,
    }


def validate_wealth_asset_input(
    *,
    asset_group: Any,
    category: Any,
    name: Any,
    current_value: Any,
    acquisition_value: Any = 0,
    updated_date: Any = None,
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input aset kas likuid, investasi, atau aset tetap."""
    if not isinstance(asset_group, str) or asset_group.strip() not in ALLOWED_ASSET_GROUPS:
        raise ValidationError(
            "Grup aset harus 'liquid' (Kas Likuid), 'investment' (Aset Investasi), atau 'fixed' (Aset Tetap)."
        )
    if not isinstance(category, str) or not category.strip():
        raise ValidationError("Kategori aset wajib diisi.")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama aset wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 80:
        raise ValidationError("Nama aset maksimal 80 karakter.")
    clean_cat = category.strip()
    if len(clean_cat) > 60:
        raise ValidationError("Kategori aset maksimal 60 karakter.")

    clean_curr = validate_rupiah_amount(current_value, "Nilai aset saat ini", allow_zero=True)
    clean_acq = validate_rupiah_amount(acquisition_value, "Nilai perolehan", allow_zero=True)
    clean_date = (
        validate_date_value(updated_date, "Tanggal pembaruan aset")
        if updated_date is not None and str(updated_date).strip()
        else get_today_wib()
    )
    clean_notes = validate_description(notes)

    return {
        "asset_group": asset_group.strip(),
        "category": clean_cat,
        "name": clean_name,
        "current_value": clean_curr,
        "acquisition_value": clean_acq,
        "updated_date": clean_date,
        "notes": clean_notes,
    }


def validate_wealth_liability_input(
    *,
    liability_group: Any,
    category: Any,
    name: Any,
    remaining_amount: Any,
    monthly_installment: Any = 0,
    due_date: Any = None,
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input utang jangka pendek atau jangka panjang."""
    if not isinstance(liability_group, str) or liability_group.strip() not in ALLOWED_LIABILITY_GROUPS:
        raise ValidationError("Grup utang harus 'short_term' (Jangka Pendek) atau 'long_term' (Jangka Panjang).")
    if not isinstance(category, str) or not category.strip():
        raise ValidationError("Kategori utang wajib diisi.")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama utang wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 80:
        raise ValidationError("Nama utang maksimal 80 karakter.")
    clean_cat = category.strip()
    if len(clean_cat) > 60:
        raise ValidationError("Kategori utang maksimal 60 karakter.")

    clean_rem = validate_rupiah_amount(remaining_amount, "Sisa utang", allow_zero=True)
    clean_inst = validate_rupiah_amount(monthly_installment, "Cicilan per bulan", allow_zero=True)
    clean_due = (
        validate_date_value(due_date, "Tanggal jatuh tempo")
        if due_date is not None and str(due_date).strip()
        else None
    )
    clean_notes = validate_description(notes)

    return {
        "liability_group": liability_group.strip(),
        "category": clean_cat,
        "name": clean_name,
        "remaining_amount": clean_rem,
        "monthly_installment": clean_inst,
        "due_date": clean_due,
        "notes": clean_notes,
    }


def validate_net_worth_snapshot_input(
    *,
    year: Any,
    month: Any,
    snapshot_date: Any,
    cash_assets: Any,
    investment_assets: Any,
    fixed_assets: Any,
    short_term_liabilities: Any,
    long_term_liabilities: Any,
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input snapshot net worth bulanan."""
    if isinstance(year, bool) or not isinstance(year, int) or not (VALIDATION_LIMITS.min_year <= year <= VALIDATION_LIMITS.max_year):
        raise ValidationError("Tahun snapshot tidak valid.")
    if isinstance(month, bool) or not isinstance(month, int) or not (1 <= month <= 12):
        raise ValidationError("Bulan snapshot wajib antara 1 sampai 12.")

    clean_date = validate_date_value(snapshot_date, "Tanggal snapshot")
    clean_cash = validate_rupiah_amount(cash_assets, "Aset kas", allow_zero=True, allow_negative=True)
    clean_inv = validate_rupiah_amount(investment_assets, "Aset investasi", allow_zero=True)
    clean_fix = validate_rupiah_amount(fixed_assets, "Aset tetap", allow_zero=True)
    clean_st = validate_rupiah_amount(short_term_liabilities, "Utang jangka pendek", allow_zero=True)
    clean_lt = validate_rupiah_amount(long_term_liabilities, "Utang jangka panjang", allow_zero=True)

    total_assets_d = to_money_decimal(clean_cash) + to_money_decimal(clean_inv) + to_money_decimal(clean_fix)
    total_liab_d = to_money_decimal(clean_st) + to_money_decimal(clean_lt)
    net_worth_d = total_assets_d - total_liab_d
    clean_notes = validate_description(notes)

    return {
        "year": year,
        "month": month,
        "snapshot_date": clean_date,
        "cash_assets": clean_cash,
        "investment_assets": clean_inv,
        "fixed_assets": clean_fix,
        "total_assets": to_money_number(total_assets_d),
        "short_term_liabilities": clean_st,
        "long_term_liabilities": clean_lt,
        "total_liabilities": to_money_number(total_liab_d),
        "net_worth": to_money_number(net_worth_d),
        "notes": clean_notes,
    }


def validate_financial_goal_input(
    *,
    name: Any,
    category: Any = "Target Lainnya",
    target_amount: Any,
    current_amount: Any = 0,
    monthly_contribution: Any = 0,
    target_date: Any = None,
    notes: Any = "",
    linked_account_id: Any = None,
    linked_pocket_id: Any = None,
    linked_asset_id: Any = None,
) -> dict[str, Any]:
    """Memvalidasi input Target Finansial (Financial Goals)."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama target finansial wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 80:
        raise ValidationError("Nama target finansial maksimal 80 karakter.")

    clean_cat = category.strip() if isinstance(category, str) and category.strip() else "Target Lainnya"
    if len(clean_cat) > 60:
        raise ValidationError("Kategori target maksimal 60 karakter.")

    clean_target = validate_rupiah_amount(target_amount, "Target nominal", allow_zero=False)
    clean_current = validate_rupiah_amount(current_amount, "Dana terkumpul", allow_zero=True)
    clean_monthly = validate_rupiah_amount(monthly_contribution, "Target setoran bulanan", allow_zero=True)
    clean_due = (
        validate_date_value(target_date, "Target tanggal tercapai")
        if target_date is not None and str(target_date).strip()
        else None
    )
    clean_notes = validate_description(notes)

    clean_acc = int(linked_account_id) if isinstance(linked_account_id, int) and linked_account_id > 0 else None
    clean_pocket = int(linked_pocket_id) if isinstance(linked_pocket_id, int) and linked_pocket_id > 0 else None
    clean_asset = int(linked_asset_id) if isinstance(linked_asset_id, int) and linked_asset_id > 0 else None

    return {
        "name": clean_name,
        "category": clean_cat,
        "target_amount": clean_target,
        "current_amount": clean_current,
        "monthly_contribution": clean_monthly,
        "target_date": clean_due,
        "notes": clean_notes,
        "linked_account_id": clean_acc,
        "linked_pocket_id": clean_pocket,
        "linked_asset_id": clean_asset,
    }


def validate_person_profile_input(
    *,
    canonical_name: Any,
    aliases: Any = (),
    notes: Any = "",
) -> dict[str, Any]:
    """Memvalidasi input profil kontak orang beserta daftar alias panggilannya."""
    if not isinstance(canonical_name, str) or not canonical_name.strip():
        raise ValidationError("Nama utama orang wajib diisi.")
    clean_name = re.sub(r"\s+", " ", canonical_name.strip())
    if len(clean_name) > 80:
        raise ValidationError("Nama utama maksimal 80 karakter.")

    if aliases is None:
        raw_aliases: list[Any] = []
    elif isinstance(aliases, str):
        raw_aliases = [part for part in aliases.split(",")]
    elif isinstance(aliases, (list, tuple, set)):
        raw_aliases = list(aliases)
    else:
        raise ValidationError("Daftar alias harus berupa daftar teks atau teks dipisah koma.")

    clean_aliases: list[str] = []
    seen_keys: set[str] = {clean_name.casefold()}
    for raw_alias in raw_aliases:
        alias_text = re.sub(r"\s+", " ", str(raw_alias or "").strip())
        if not alias_text:
            continue
        if len(alias_text) > 80:
            raise ValidationError("Setiap nama alias maksimal 80 karakter.")
        alias_key = alias_text.casefold()
        if alias_key in seen_keys:
            continue
        seen_keys.add(alias_key)
        clean_aliases.append(alias_text)

    if len(clean_aliases) > 50:
        raise ValidationError("Maksimal 50 alias per profil orang.")

    clean_notes = validate_description(notes)
    return {
        "canonical_name": clean_name,
        "aliases": clean_aliases,
        "notes": clean_notes,
    }


def validate_account_automation_rules(
    *,
    interest_enabled: Any = False,
    interest_rate_pa: Any = 0,
    interest_frequency: Any = "daily",
    interest_day: Any = 1,
    interest_day_count: Any = 365,
    interest_rounding: Any = "floor_rupiah",
    interest_start_date: Any = None,
    interest_tax_mode: Any = "auto_id_7_5m",
    interest_tax_rate: Any = 0,
    admin_fee_enabled: Any = False,
    monthly_admin_fee: Any = 0,
    admin_fee_day: Any = 1,
    admin_fee_affects_budget: Any = False,
) -> dict[str, Any]:
    """Memvalidasi konfigurasi aturan bunga otomatis dan biaya admin bulanan per rekening."""
    int_en = bool(interest_enabled)
    fee_en = bool(admin_fee_enabled)

    try:
        rate_dec = parse_nominal_decimal(
            0 if interest_rate_pa is None or str(interest_rate_pa).strip() == "" else interest_rate_pa,
            field_label="Suku bunga tahunan (% p.a.)",
            allow_zero=True,
            allow_negative=False,
            round_extra_decimals=True,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if rate_dec > Decimal("100.00"):
        raise ValidationError("Suku bunga tahunan maksimal 100% p.a.")
    clean_rate = float(round(float(rate_dec), 4))

    freq = str(interest_frequency or "daily").strip().lower()
    if freq not in ("daily", "monthly"):
        raise ValidationError("Frekuensi bunga harus 'daily' (harian) atau 'monthly' (bulanan).")

    try:
        clean_int_day = int(interest_day if interest_day is not None else 1)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Tanggal jatuh tempo bunga harus angka 1-31.") from exc
    if clean_int_day < 1 or clean_int_day > 31:
        raise ValidationError("Tanggal jatuh tempo bunga harus antara 1 sampai 31.")

    try:
        clean_day_count = int(interest_day_count if interest_day_count is not None else 365)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Basis jumlah hari per tahun harus angka (misal 365).") from exc
    if clean_day_count < 360 or clean_day_count > 366:
        raise ValidationError("Basis jumlah hari per tahun harus antara 360 sampai 366.")

    rounding = str(interest_rounding or "floor_rupiah").strip().lower()
    if rounding not in ("floor_rupiah", "ceil_rupiah", "two_decimals"):
        raise ValidationError(
            "Pembulatan bunga harus 'floor_rupiah', 'ceil_rupiah', atau 'two_decimals'."
        )

    clean_start_date: date | None = None
    if interest_start_date is not None and str(interest_start_date).strip():
        clean_start_date = validate_date_value(interest_start_date, "Tanggal mulai bunga")

    tax_mode = str(interest_tax_mode or "auto_id_7_5m").strip().lower()
    if tax_mode not in ("auto_id_7_5m", "custom_rate", "none"):
        raise ValidationError("Mode pajak bunga harus 'auto_id_7_5m', 'custom_rate', atau 'none'.")

    try:
        tax_dec = parse_nominal_decimal(
            0 if interest_tax_rate is None or str(interest_tax_rate).strip() == "" else interest_tax_rate,
            field_label="Tarif pajak bunga (%)",
            allow_zero=True,
            allow_negative=False,
            round_extra_decimals=True,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if tax_dec > Decimal("100.00"):
        raise ValidationError("Tarif pajak bunga maksimal 100%.")
    clean_tax_rate = float(round(float(tax_dec), 4))

    clean_admin_fee = validate_rupiah_amount(
        0 if monthly_admin_fee is None or str(monthly_admin_fee).strip() == "" else monthly_admin_fee,
        "Biaya admin bulanan",
        allow_zero=True,
    )

    try:
        clean_fee_day = int(admin_fee_day if admin_fee_day is not None else 1)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Tanggal potong biaya admin harus angka 1-31.") from exc
    if clean_fee_day < 1 or clean_fee_day > 31:
        raise ValidationError("Tanggal potong biaya admin harus antara 1 sampai 31.")

    return {
        "interest_enabled": int_en,
        "interest_rate_pa": clean_rate,
        "interest_frequency": freq,
        "interest_day": clean_int_day,
        "interest_day_count": clean_day_count,
        "interest_rounding": rounding,
        "interest_start_date": clean_start_date,
        "interest_tax_mode": tax_mode,
        "interest_tax_rate": clean_tax_rate,
        "admin_fee_enabled": fee_en,
        "monthly_admin_fee": clean_admin_fee,
        "admin_fee_day": clean_fee_day,
        "admin_fee_affects_budget": bool(admin_fee_affects_budget),
    }


def validate_recurring_transaction_input(
    *,
    name: Any,
    tx_type: Any = "pengeluaran",
    amount: Any,
    category_id: Any = None,
    account_id: Any = None,
    locked_pocket_id: Any = None,
    due_day: Any = 1,
    income_source: Any = "Lainnya",
    notes: Any = "",
    is_active: Any = True,
) -> dict[str, Any]:
    """Memvalidasi template transaksi rutin bulanan."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Nama transaksi rutin wajib diisi.")
    clean_name = name.strip()
    if len(clean_name) > 80:
        raise ValidationError("Nama transaksi rutin maksimal 80 karakter.")

    clean_type = str(tx_type or "pengeluaran").strip().lower()
    if clean_type not in ("pengeluaran", "pemasukan", "pos_terkunci"):
        raise ValidationError("Tipe transaksi rutin harus 'pengeluaran', 'pemasukan', atau 'pos_terkunci'.")

    clean_amount = validate_rupiah_amount(amount, "Nominal transaksi rutin", allow_zero=False)

    try:
        clean_due_day = int(due_day)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Tanggal jatuh tempo harus berupa angka 1-31.") from exc
    if clean_due_day < 1 or clean_due_day > 31:
        raise ValidationError("Tanggal jatuh tempo harus antara 1 sampai 31.")

    clean_cat_id: int | None = None
    if category_id is not None and not isinstance(category_id, bool) and str(category_id).strip() != "":
        try:
            cid = int(category_id)
            if cid > 0:
                clean_cat_id = cid
        except (TypeError, ValueError):
            pass

    if clean_type in ("pengeluaran", "pos_terkunci") and clean_cat_id is None:
        raise ValidationError("Kategori wajib dipilih untuk pengeluaran atau pos terkunci rutin.")

    clean_acc_id: int | None = None
    if account_id is not None and not isinstance(account_id, bool) and str(account_id).strip() != "":
        try:
            aid = int(account_id)
            if aid > 0:
                clean_acc_id = aid
        except (TypeError, ValueError):
            pass

    if clean_type == "pemasukan" and clean_acc_id is None:
        raise ValidationError("Dompet tujuan wajib dipilih untuk pemasukan rutin.")

    clean_pocket_id: int | None = None
    if locked_pocket_id is not None and not isinstance(locked_pocket_id, bool) and str(locked_pocket_id).strip() != "":
        try:
            pid = int(locked_pocket_id)
            if pid > 0:
                clean_pocket_id = pid
        except (TypeError, ValueError):
            pass

    clean_source = str(income_source or "Lainnya").strip() or "Lainnya"
    if len(clean_source) > 60:
        clean_source = clean_source[:60]

    clean_notes = validate_description(notes)

    return {
        "name": clean_name,
        "tx_type": clean_type,
        "amount": clean_amount,
        "category_id": clean_cat_id,
        "account_id": clean_acc_id,
        "locked_pocket_id": clean_pocket_id,
        "due_day": clean_due_day,
        "income_source": clean_source,
        "notes": clean_notes,
        "is_active": bool(is_active),
    }


