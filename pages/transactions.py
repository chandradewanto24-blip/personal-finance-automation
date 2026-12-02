"""Halaman Riwayat Transaksi — Filter, Edit Transaksi, Soft Delete, dan Pemulihan."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_empty_state, render_metric_card, render_page_header
from components.sidebar import get_active_context
from config.settings import VALIDATION_LIMITS
from models.validators import ValidationError
from utils.formatting import format_indonesian_date, format_month_year, format_rupiah

service, year, month, _ = get_active_context()
categories = service.list_categories(active_only=False)
cat_name_to_id = {c.name: int(c.id) for c in categories if c.id is not None}

render_page_header(
    f"Riwayat Transaksi — {format_month_year(year, month)}",
    "Lihat, filter, ubah (edit), atau hapus lembut (soft delete) transaksi. Perubahan transaksi masa lalu langsung menghitung ulang rollover secara deterministik.",
)

f1, f2, f3 = st.columns([1.2, 1.0, 1.0])
with f1:
    filter_cat = st.selectbox(
        "Filter Kategori",
        options=["Semua Kategori"] + sorted(cat_name_to_id.keys()),
    )
with f2:
    filter_type = st.selectbox(
        "Jenis Pengeluaran",
        options=["Semua", "Pengeluaran Reguler (Eligible)", "Pengeluaran Reward"],
    )
with f3:
    include_deleted = st.checkbox("Tampilkan transaksi terhapus (soft-deleted)", value=False)

all_txs = service.list_month_transactions(year, month, include_deleted=include_deleted)

filtered_txs = []
for tx in all_txs:
    cat_display = tx.category_name or "Tanpa Kategori"
    if filter_cat != "Semua Kategori" and cat_display != filter_cat:
        continue
    if filter_type == "Pengeluaran Reguler (Eligible)" and tx.is_reward:
        continue
    if filter_type == "Pengeluaran Reward" and not tx.is_reward:
        continue
    filtered_txs.append(tx)

active_filtered = [tx for tx in filtered_txs if tx.deleted_at is None]
eligible_total = sum(tx.amount for tx in active_filtered if not tx.is_reward)
reward_total = sum(tx.amount for tx in active_filtered if tx.is_reward)
total_outflow_filtered = eligible_total + reward_total

m1, m2, m3, m4 = st.columns(4)
with m1:
    render_metric_card("Jumlah Transaksi Aktif", str(len(active_filtered)), "Sesuai filter saat ini")
with m2:
    render_metric_card("Pengeluaran Budget Utama", format_rupiah(eligible_total), "Masuk perhitungan budget & KPI")
with m3:
    render_metric_card("Pengeluaran Reward", format_rupiah(reward_total), "Dipisahkan via is_reward = True")
with m4:
    render_metric_card("Total Arus Kas Keluar", format_rupiah(total_outflow_filtered), "Budget Utama + Pengeluaran Reward")

if not filtered_txs:
    render_empty_state(
        "Tidak Ada Transaksi Ditemukan",
        "Belum ada transaksi yang cocok dengan filter di bulan ini. Catat pengeluaran baru melalui menu Catat Pengeluaran.",
    )
else:
    rows = []
    for tx in reversed(filtered_txs):
        rows.append(
            {
                "ID": tx.id,
                "Tanggal": tx.transaction_date.isoformat(),
                "Kategori": tx.category_name or "Tanpa Kategori",
                "Akun": tx.account_name or "-",
                "Nominal": format_rupiah(tx.amount),
                "Deskripsi": tx.description or "-",
                "Jenis": "Reward" if tx.is_reward else "Reguler",
                "Lengkap": "Ya" if tx.is_complete else "Belum",
                "Status": "Terhapus (Soft Delete)" if tx.deleted_at else "Aktif",
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    st.divider()
    st.subheader("Edit atau Hapus Lembut (Soft Delete) Transaksi")

    active_period, _ = service.get_or_default_budget_period(year, month)
    if active_period.period_closed:
        st.warning(
            f"**Periode {format_month_year(year, month)} sudah ditutup dan dikonfirmasi.** "
            "Edit, hapus lembut (soft delete), dan pemulihan (restore) transaksi ditolak hingga periode "
            "dibuka kembali melalui halaman **Evaluasi Reward**."
        )

    tx_map = {
        f"#{tx.id} | {format_indonesian_date(tx.transaction_date)} | {format_rupiah(tx.amount)} | {tx.category_name or 'Tanpa Kategori'} — {tx.description[:40]}"
        + (" [TERHAPUS]" if tx.deleted_at else ""): tx
        for tx in reversed(filtered_txs)
        if tx.id is not None
    }
    selected_label = st.selectbox("Pilih Transaksi untuk Dikelola", options=list(tx_map.keys()))
    selected_tx = tx_map[selected_label]

    if selected_tx.deleted_at is not None:
        st.warning(
            f"Transaksi #{selected_tx.id} saat ini berstatus **Terhapus (Soft Delete)** dan "
            "tidak masuk dalam perhitungan budget/rollover."
        )
        if st.button("Pulihkan Transaksi Ini", type="primary"):
            try:
                assert selected_tx.id is not None
                service.restore_transaction(selected_tx.id)
                st.success(f"Transaksi #{selected_tx.id} berhasil dipulihkan.")
                st.rerun()
            except ValidationError as exc:
                st.error(f"Gagal memulihkan transaksi: {exc}")
    else:
        active_categories = service.list_categories(active_only=True)
        active_cat_map = {c.name: int(c.id) for c in active_categories if c.id is not None}
        active_cat_names = list(active_cat_map.keys())
        current_cat_idx = (
            active_cat_names.index(selected_tx.category_name)
            if selected_tx.category_name in active_cat_names
            else 0
        )

        all_accounts = service.list_accounts(active_only=False)
        acc_name_map = {a.name: int(a.id) for a in all_accounts if a.id is not None}
        acc_choices = ["(Tanpa Akun)"] + list(acc_name_map.keys())
        current_acc_idx = (
            acc_choices.index(selected_tx.account_name)
            if selected_tx.account_name in acc_choices
            else 0
        )

        with st.form("edit_transaction_form"):
            e1, e2 = st.columns(2)
            with e1:
                edit_date = st.date_input("Tanggal", value=selected_tx.transaction_date)
            with e2:
                edit_amount = st.text_input(
                    "Nominal (Rp, bilangan bulat)",
                    value=str(selected_tx.amount),
                )

            ec1, ec2 = st.columns(2)
            with ec1:
                edit_cat_name = st.selectbox(
                    "Kategori",
                    options=active_cat_names,
                    index=current_cat_idx,
                )
            with ec2:
                edit_acc_name = st.selectbox(
                    "Akun Sumber Dana",
                    options=acc_choices,
                    index=current_acc_idx,
                )

            edit_desc = st.text_input(
                "Deskripsi",
                value=selected_tx.description,
                max_chars=VALIDATION_LIMITS.max_description_length,
            )
            ef1, ef2 = st.columns(2)
            with ef1:
                edit_is_reward = st.checkbox("Pengeluaran Reward (is_reward)", value=selected_tx.is_reward)
            with ef2:
                edit_is_complete = st.checkbox("Transaksi Lengkap (is_complete)", value=selected_tx.is_complete)

            save_edit = st.form_submit_button("Simpan Perubahan", type="primary")
            if save_edit:
                try:
                    assert selected_tx.id is not None
                    new_acc_id = (
                        None if edit_acc_name == "(Tanpa Akun)" else acc_name_map.get(edit_acc_name)
                    )
                    service.update_expense(
                        selected_tx.id,
                        transaction_date=edit_date if isinstance(edit_date, date) else selected_tx.transaction_date,
                        amount=edit_amount,
                        category_id=active_cat_map[edit_cat_name],
                        description=edit_desc,
                        is_reward=bool(edit_is_reward),
                        is_complete=bool(edit_is_complete),
                        account_id=new_acc_id,
                    )
                    st.success(
                        f"Transaksi #{selected_tx.id} berhasil diperbarui. Rollover, KPI, dan saldo akun telah dihitung ulang."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal memperbarui transaksi: {exc}")

        if st.button(f"Hapus Lembut (Soft Delete) Transaksi #{selected_tx.id}", type="secondary"):
            try:
                assert selected_tx.id is not None
                service.soft_delete_transaction(selected_tx.id)
                st.success(
                    f"Transaksi #{selected_tx.id} telah dihapus lembut dan dikeluarkan dari perhitungan budget."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Gagal menghapus transaksi: {exc}")
