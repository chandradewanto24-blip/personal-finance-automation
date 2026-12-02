"""Halaman Pencatatan Pengeluaran Harian dengan validasi ketat integer rupiah."""

from __future__ import annotations

from datetime import date

import streamlit as st

from components.metrics import render_guardrail_alert, render_metric_card, render_page_header
from components.sidebar import get_active_context
from config.settings import VALIDATION_LIMITS
from models.validators import ValidationError
from utils.date_utils import get_month_date_range
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
)

service, year, month, ref_date = get_active_context()
month_start, month_end = get_month_date_range(year, month)
categories = service.list_categories(active_only=True)

render_page_header(
    f"Catat Pengeluaran Harian — {format_month_year(year, month)}",
    "Catat pengeluaran simulasi (dummy) dalam bilangan bulat rupiah. Seluruh rollover dan KPI akan langsung diperbarui.",
)

# Default tanggal formulir berada di dalam bulan aktif
default_tx_date = ref_date if month_start <= ref_date <= month_end else month_end

# Ringkasan singkat budget hari fokus sebelum input
snapshot_before = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
focus_day = snapshot_before.focus_day

if snapshot_before.budget_period.period_closed:
    st.warning(
        f"**Periode {format_month_year(year, month)} sudah ditutup dan dikonfirmasi.** "
        "Pencatatan transaksi baru pada periode tertutup akan ditolak oleh sistem. "
        "Buka kembali periode melalui halaman **Evaluasi Reward** terlebih dahulu jika ingin menambah transaksi."
    )

if focus_day is not None:
    if focus_day.is_monthly_cap_applied and focus_day.guardrail_message:
        render_guardrail_alert(focus_day.guardrail_message)

    k1, k2, k3 = st.columns(3)
    with k1:
        render_metric_card(
            f"Available Efektif ({format_indonesian_date(focus_day.target_date)})",
            format_rupiah(focus_day.effective_available_today),
            f"Base {format_rupiah(focus_day.daily_base_budget)} + Opening {format_signed_rupiah(focus_day.opening_rollover)}",
        )
    with k2:
        render_metric_card(
            "Actual Hari Ini",
            format_rupiah(focus_day.actual_today),
            status_label=focus_day.status_label,
            status_tone=focus_day.status_tone,
        )
    with k3:
        render_metric_card(
            "Closing Rollover Saat Ini",
            format_signed_rupiah(focus_day.closing_rollover),
            f"Sisa budget bulanan: {format_rupiah(snapshot_before.monthly_summary.remaining_budget)}",
            status_label="Buffer" if focus_day.closing_rollover >= 0 else "Defisit",
            status_tone="green" if focus_day.closing_rollover >= 0 else "red",
        )

if not categories:
    st.error("Belum ada kategori aktif tersedia. Tambahkan kategori terlebih dahulu di bawah ini.")
else:
    cat_options = {f"{c.name}": int(c.id) for c in categories if c.id is not None}
    cat_names = list(cat_options.keys())
    accounts = service.list_accounts(active_only=True)
    acc_options = {
        f"{a.name} (Saldo: {format_rupiah(a.current_balance)})": int(a.id)
        for a in accounts
        if a.id is not None
    }
    acc_labels = ["(Tanpa Akun — hanya catat budget)"] + list(acc_options.keys())

    with st.form("record_expense_form", clear_on_submit=True):
        st.subheader("Formulir Transaksi Pengeluaran")

        f1, f2 = st.columns(2)
        with f1:
            tx_date = st.date_input(
                "Tanggal Transaksi",
                value=default_tx_date,
                help="Tanggal terjadinya pengeluaran (wajib valid).",
            )
        with f2:
            amount_text = st.text_input(
                "Nominal Pengeluaran (Rp, bilangan bulat)",
                value="",
                placeholder="Contoh: 45000",
                help="Masukkan bilangan bulat rupiah tanpa desimal (misal 45000 untuk Rp45.000).",
            )

        ca1, ca2 = st.columns(2)
        with ca1:
            selected_cat_name = st.selectbox(
                "Kategori Pengeluaran",
                options=["-- Pilih Kategori --"] + cat_names,
                index=0,
                help="Kategori wajib dipilih untuk menjaga integritas data dan kelayakan reward.",
            )
        with ca2:
            selected_acc_label = st.selectbox(
                "Akun Sumber Dana (opsional)",
                options=acc_labels,
                index=0,
                help="Jika dipilih, saldo akun terkait akan otomatis dikurangi secara deterministik.",
            )

        description = st.text_input(
            "Deskripsi Transaksi",
            value="",
            max_chars=VALIDATION_LIMITS.max_description_length,
            placeholder="Contoh: Makan siang kantin (dummy)",
            help=f"Maksimal {VALIDATION_LIMITS.max_description_length} karakter.",
        )

        c_flag1, c_flag2 = st.columns(2)
        with c_flag1:
            is_reward = st.checkbox(
                "Tandai sebagai Pengeluaran Reward (is_reward)",
                value=False,
                help=(
                    "Pengeluaran reward dipisahkan dari eligible expense budget reguler "
                    "agar penggunaan reward yang sudah diperoleh tidak mengurangi alokasi harian reguler."
                ),
            )
        with c_flag2:
            is_complete = st.checkbox(
                "Transaksi sudah lengkap (is_complete)",
                value=True,
                help="Hapus centang hanya jika catatan masih sementara (akan mengunci reward hingga dilengkapi).",
            )

        submitted = st.form_submit_button("Simpan Pengeluaran", type="primary")
        if submitted:
            try:
                if selected_cat_name == "-- Pilih Kategori --":
                    raise ValidationError("Kategori pengeluaran wajib dipilih.")
                if not amount_text.strip():
                    raise ValidationError("Nominal pengeluaran wajib diisi dan lebih besar dari Rp0.")

                chosen_account_id = acc_options.get(selected_acc_label)
                saved_tx = service.record_expense(
                    transaction_date=tx_date if isinstance(tx_date, date) else default_tx_date,
                    amount=amount_text,  # divalidasi ketat sebagai integer rupiah (menolak float!)
                    category_id=cat_options[selected_cat_name],
                    description=description,
                    is_reward=bool(is_reward),
                    is_complete=bool(is_complete),
                    require_category=True,
                    account_id=chosen_account_id,
                )
                acc_note = f" | Akun: {saved_tx.account_name}" if saved_tx.account_name else ""
                st.session_state["last_saved_tx_message"] = (
                    f"Transaksi berhasil disimpan (#{saved_tx.id}): "
                    f"{format_rupiah(saved_tx.amount)} pada {format_indonesian_date(saved_tx.transaction_date)} "
                    f"[{selected_cat_name}]{acc_note}"
                    + (" — Pengeluaran Reward" if saved_tx.is_reward else "")
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Gagal menyimpan transaksi: {exc}")

if "last_saved_tx_message" in st.session_state:
    st.success(st.session_state.pop("last_saved_tx_message"))

st.divider()
with st.expander("Tambah Kategori Pengeluaran Baru", expanded=False):
    with st.form("add_category_form", clear_on_submit=True):
        new_cat_name = st.text_input(
            "Nama Kategori Baru",
            max_chars=VALIDATION_LIMITS.max_category_name_length,
            placeholder="Contoh: Olahraga & Kebugaran",
        )
        add_cat_btn = st.form_submit_button("Simpan Kategori")
        if add_cat_btn:
            try:
                created = service.create_category(new_cat_name)
                st.success(f"Kategori '{created.name}' berhasil ditambahkan.")
                st.rerun()
            except ValidationError as exc:
                st.error(str(exc))
