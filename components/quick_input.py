"""Helper bersama UI: antrean notifikasi toast, tanggal default form, dan aksi 1-klik Quick-Input."""

from __future__ import annotations

from datetime import date

import streamlit as st

from components.sidebar import get_service
from models.validators import ValidationError
from services.smart_parser import ParsedQuickInput, parse_quick_input
from utils.formatting import format_rupiah

TOAST_KEY = "pfa_toast"

QUICK_INPUT_SAMPLES: tuple[tuple[str, str], ...] = (
    ("🍜 Pengeluaran", "makan siang 35rb bca"),
    ("★ Reward", "kopi 45k reward gopay"),
    ("💰 Pemasukan", "gaji bulanan 8.5jt mandiri"),
    ("🔁 Transfer", "tf bca ke gopay 200rb admin 2500"),
)

KIND_LABELS: dict[str, str] = {
    "expense": "Pengeluaran",
    "income": "Pemasukan",
    "transfer": "Transfer",
}


def queue_toast(message: str) -> None:
    """Menyimpan pesan sukses untuk ditampilkan sebagai toast ringkas setelah rerun."""
    st.session_state[TOAST_KEY] = message


def flush_toast() -> None:
    """Menampilkan toast tertunda (dipanggil sekali per run dari `app.py`)."""
    message = st.session_state.pop(TOAST_KEY, None)
    if message:
        st.toast(message, icon="✅")


def default_entry_date(ref_date: date, month_start: date, month_end: date) -> date:
    """Tanggal default formulir: As-of Date bila berada di dalam bulan aktif, selain itu akhir/awal bulan."""
    if month_start <= ref_date <= month_end:
        return ref_date
    return month_end if ref_date > month_end else month_start


def save_parsed_quick_input(parsed: ParsedQuickInput) -> str:
    """Menyimpan hasil Smart Quick-Input yang sudah lengkap ke ledger/budget.

    Raises:
        ValidationError: jika data belum lengkap atau ditolak aturan bisnis (mis. periode tertutup).
    """
    service = get_service()
    if not parsed.is_ready or parsed.amount is None:
        raise ValidationError(
            "Data belum lengkap. Lengkapi nominal, kategori, atau akun di menu Transaksi & Auto-Input."
        )
    if parsed.kind == "expense":
        saved = service.record_expense(
            transaction_date=parsed.entry_date,
            amount=parsed.amount,
            category_id=parsed.category_id,
            description=parsed.description,
            is_reward=parsed.is_reward,
            is_complete=True,
            account_id=parsed.account_id,
        )
        reward_tag = " ★ Reward" if saved.is_reward else ""
        return f"Pengeluaran {format_rupiah(saved.amount)} ({saved.category_name}){reward_tag} tersimpan."
    if parsed.kind == "income":
        assert parsed.account_id is not None
        saved_inc = service.record_income(
            account_id=parsed.account_id,
            entry_date=parsed.entry_date,
            amount=parsed.amount,
            source=parsed.income_source or "Lainnya",
            notes=parsed.description,
        )
        return f"Pemasukan {format_rupiah(saved_inc.amount)} ke {saved_inc.account_name} tersimpan."
    assert parsed.from_account_id is not None and parsed.to_account_id is not None
    saved_tr = service.record_transfer(
        from_account_id=parsed.from_account_id,
        to_account_id=parsed.to_account_id,
        transfer_date=parsed.entry_date,
        amount=parsed.amount,
        fee_amount=parsed.fee_amount,
        notes=parsed.description,
    )
    return (
        f"Transfer {format_rupiah(saved_tr.amount)} {saved_tr.from_account_name} → "
        f"{saved_tr.to_account_name} tersimpan."
    )


def parse_with_service(text: str, ref_date: date) -> ParsedQuickInput:
    """Menjalankan parser Bahasa Indonesia menggunakan kategori & akun aktif di database."""
    service = get_service()
    return parse_quick_input(
        text,
        categories=service.list_categories(active_only=True),
        accounts=service.list_accounts(active_only=True),
        reference_date=ref_date,
    )


def quick_save_callback(text_key: str, error_key: str, ref_date: date) -> None:
    """Callback tombol Simpan 1-klik: parse, simpan, lalu kosongkan kotak input."""
    text = str(st.session_state.get(text_key, "")).strip()
    if not text:
        st.session_state[error_key] = "Ketik catatan transaksi terlebih dahulu."
        return
    try:
        message = save_parsed_quick_input(parse_with_service(text, ref_date))
    except ValidationError as exc:
        st.session_state[error_key] = str(exc)
        return
    st.session_state[text_key] = ""
    st.session_state.pop(error_key, None)
    queue_toast(message)


def set_text_callback(text_key: str, value: str) -> None:
    """Mengisi contoh teks ke input Quick-Input via callback aman."""
    st.session_state[text_key] = value
