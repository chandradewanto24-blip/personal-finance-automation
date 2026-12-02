"""Halaman 3: Dompet & Saldo.

Menampilkan kartu saldo tiap akun, pencatatan pemasukan, transfer antar akun,
pencocokan saldo aktual, serta tambah, ubah, dan hapus akun.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_empty_state
from components.quick_input import default_entry_date, flush_toast, queue_toast
from components.sidebar import get_active_context
from config.settings import (
    ACCOUNT_TYPE_LABELS,
    ALLOWED_ACCOUNT_TYPES,
    DEFAULT_INCOME_SOURCES,
    VALIDATION_LIMITS,
)
from models.validators import ValidationError
from utils.date_utils import get_month_date_range
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
)
from utils.ui_theme import (
    account_card_html,
    account_grid_html,
    appbar_html,
    badge_html,
    note_html,
    stat_strip_html,
)

flush_toast()
service, year, month, ref_date = get_active_context()
month_start, month_end = get_month_date_range(year, month)
default_dt = default_entry_date(ref_date, month_start, month_end)

ledger = service.get_ledger_summary()
all_accounts = service.list_accounts(active_only=False)
active_accounts = [a for a in all_accounts if a.is_active and a.id is not None]
month_incomes = service.list_month_incomes(year, month, include_deleted=False)
all_transfers = service.list_transfers()
all_reconciliations = service.list_reconciliations()

st.markdown(
    appbar_html(
        f"Dompet & Saldo ({format_month_year(year, month)})",
        "Lihat saldo semua akun, catat pemasukan, pindahkan saldo, dan kelola daftar akunmu.",
        pills=[
            badge_html(f"{ledger.active_account_count} Akun Aktif", "teal", icon=False),
            badge_html(
                f"Total {format_rupiah(ledger.total_net_worth)}",
                "green" if ledger.total_net_worth >= 0 else "red",
                icon=False,
            ),
        ],
    ),
    unsafe_allow_html=True,
)

# 4 kartu saldo utama yang lega
st.markdown(
    stat_strip_html(
        [
            ("Total Saldo Semua Akun", format_rupiah(ledger.total_net_worth), f"{ledger.active_account_count} akun aktif", "teal"),
            ("Saldo Siap Pakai", format_rupiah(ledger.liquid_balance), "Bank, e-wallet, dan tunai", ""),
            ("Saldo Tabungan", format_rupiah(ledger.savings_balance), "Khusus akun tabungan", "green" if ledger.savings_balance > 0 else ""),
            ("Dompet Reward ★", format_rupiah(ledger.reward_wallet_balance), "Dana reward siap dipakai", "amber" if ledger.reward_wallet_balance > 0 else ""),
        ],
        columns=4,
    ),
    unsafe_allow_html=True,
)

# Grid kartu akun modern
st.markdown('<div class="pfa-section-title">Daftar Akun</div>', unsafe_allow_html=True)
if all_accounts:
    cards = []
    for acc in all_accounts:
        delta = acc.current_balance - acc.initial_balance
        delta_text = f"Saldo awal {format_rupiah(acc.initial_balance)} ({format_signed_rupiah(delta)})"
        cards.append(
            account_card_html(
                name=acc.name,
                account_type=acc.account_type,
                type_label=ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type),
                balance_text=format_rupiah(acc.current_balance),
                subtitle=delta_text,
                is_active=acc.is_active,
            )
        )
    st.markdown(account_grid_html(cards), unsafe_allow_html=True)
else:
    render_empty_state(
        "Belum Ada Akun",
        "Tambahkan rekening bank, e-wallet, atau tunai pertamamu melalui tab Kelola Akun di bawah.",
    )

# Tab operasi dompet & saldo
tab_income, tab_transfer, tab_reconcile, tab_manage = st.tabs(
    [
        "Catat Pemasukan",
        "Transfer Antar Akun",
        "Cocokkan Saldo",
        "Kelola Akun",
    ]
)

acc_options = {
    f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)} | {format_rupiah(a.current_balance)})": int(
        a.id
    )
    for a in active_accounts
    if a.id is not None
}
acc_labels = list(acc_options.keys())

# --- TAB 1: CATAT PEMASUKAN ---
with tab_income:
    if not acc_labels:
        st.markdown(note_html("Buat minimal 1 akun aktif dulu di tab Kelola Akun.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("record_income_form", clear_on_submit=True, border=True):
            c1, c2 = st.columns(2)
            with c1:
                inc_date = st.date_input("Tanggal", value=default_dt)
                inc_account = st.selectbox("Masuk ke Akun", options=acc_labels)
            with c2:
                inc_amount = st.text_input(
                    "Nominal Pemasukan (Rp)",
                    placeholder="Contoh: 8500000",
                    help="Menambah saldo akun tanpa mengubah target budget bulanan.",
                )
                inc_source = st.selectbox("Sumber Pemasukan", options=list(DEFAULT_INCOME_SOURCES))
            inc_notes = st.text_input(
                "Catatan (opsional)",
                max_chars=VALIDATION_LIMITS.max_description_length,
                placeholder="Contoh: Gaji bulanan",
            )
            if st.form_submit_button("Simpan Pemasukan", type="primary"):
                try:
                    saved_inc = service.record_income(
                        account_id=acc_options[inc_account],
                        entry_date=inc_date if isinstance(inc_date, date) else default_dt,
                        amount=inc_amount,  # type: ignore[arg-type]
                        source=inc_source,
                        notes=inc_notes,
                    )
                    queue_toast(
                        f"Pemasukan {format_rupiah(saved_inc.amount)} ke {saved_inc.account_name or 'akun'} tersimpan."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan pemasukan: {exc}")

    st.markdown(
        f'<div class="pfa-section-title">Riwayat Pemasukan ({format_month_year(year, month)})</div>',
        unsafe_allow_html=True,
    )
    if month_incomes:
        inc_df = pd.DataFrame(
            [
                {
                    "ID": inc.id,
                    "Tanggal": inc.entry_date.isoformat(),
                    "Akun": inc.account_name or f"Akun #{inc.account_id}",
                    "Sumber": inc.source,
                    "Nominal": format_rupiah(inc.amount),
                    "Catatan": inc.notes or "-",
                }
                for inc in reversed(month_incomes)
            ]
        )
        st.dataframe(inc_df, width="stretch", hide_index=True)

        inc_del_map = {
            f"#{inc.id} | {format_indonesian_date(inc.entry_date)} | {format_rupiah(inc.amount)} | {inc.source}": int(
                inc.id
            )
            for inc in reversed(month_incomes)
            if inc.id is not None
        }
        d1, d2 = st.columns([3, 1], vertical_alignment="bottom")
        with d1:
            sel_inc_del = st.selectbox("Pilih pemasukan untuk dihapus", options=list(inc_del_map.keys()))
        with d2:
            if st.button("Hapus Pemasukan", type="secondary", width="stretch"):
                try:
                    service.soft_delete_income(inc_del_map[sel_inc_del])
                    queue_toast("Pemasukan dihapus dan saldo akun diperbarui.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
    else:
        st.caption(f"Belum ada pemasukan di bulan {format_month_year(year, month)}.")

# --- TAB 2: TRANSFER ANTAR AKUN ---
with tab_transfer:
    if len(acc_labels) < 2:
        st.markdown(note_html("Perlu minimal 2 akun aktif untuk melakukan transfer.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("record_transfer_form", clear_on_submit=True, border=True):
            t1, t2 = st.columns(2)
            with t1:
                tr_from = st.selectbox("Dari Akun", options=acc_labels, index=0)
                tr_date = st.date_input("Tanggal Transfer", value=default_dt)
            with t2:
                tr_to = st.selectbox("Ke Akun", options=acc_labels, index=min(1, len(acc_labels) - 1))
                tr_amount = st.text_input(
                    "Nominal Transfer (Rp)",
                    placeholder="Contoh: 200000",
                    help="Pindah saldo tidak dihitung sebagai pengeluaran budget.",
                )
            t3, t4 = st.columns(2)
            with t3:
                tr_fee = st.text_input(
                    "Biaya Admin (Rp, isi 0 jika gratis)",
                    value="0",
                    help="Hanya biaya admin (> Rp0) yang otomatis dicatat sebagai pengeluaran.",
                )
            with t4:
                tr_notes = st.text_input(
                    "Catatan (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Isi saldo GoPay",
                )
            if st.form_submit_button("Simpan Transfer", type="primary"):
                try:
                    saved_tr = service.record_transfer(
                        from_account_id=acc_options[tr_from],
                        to_account_id=acc_options[tr_to],
                        transfer_date=tr_date if isinstance(tr_date, date) else default_dt,
                        amount=tr_amount,  # type: ignore[arg-type]
                        fee_amount=tr_fee or 0,  # type: ignore[arg-type]
                        notes=tr_notes,
                    )
                    fee_note = f" (+ admin {format_rupiah(saved_tr.fee_amount)})" if saved_tr.fee_amount > 0 else ""
                    queue_toast(
                        f"Transfer {format_rupiah(saved_tr.amount)} dari {saved_tr.from_account_name} "
                        f"ke {saved_tr.to_account_name}{fee_note} tersimpan."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan transfer: {exc}")

    st.markdown('<div class="pfa-section-title">Riwayat Transfer</div>', unsafe_allow_html=True)
    if all_transfers:
        tr_df = pd.DataFrame(
            [
                {
                    "ID": tr.id,
                    "Tanggal": tr.transfer_date.isoformat(),
                    "Dari Akun": tr.from_account_name or f"#{tr.from_account_id}",
                    "Ke Akun": tr.to_account_name or f"#{tr.to_account_id}",
                    "Nominal": format_rupiah(tr.amount),
                    "Biaya Admin": format_rupiah(tr.fee_amount),
                    "Catatan": tr.notes or "-",
                }
                for tr in all_transfers
            ]
        )
        st.dataframe(tr_df, width="stretch", hide_index=True)
    else:
        st.caption("Belum ada riwayat transfer.")

# --- TAB 3: COCOKKAN SALDO (REKONSILIASI) ---
with tab_reconcile:
    if not acc_labels:
        st.markdown(note_html("Buat akun dulu di tab Kelola Akun.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("reconcile_form", clear_on_submit=True, border=True):
            r1, r2 = st.columns(2)
            with r1:
                rec_acc_label = st.selectbox("Pilih Akun", options=acc_labels)
                rec_date = st.date_input("Tanggal Pencocokan", value=ref_date)
            with r2:
                rec_actual = st.text_input(
                    "Saldo Aktual di Rekening/Dompet (Rp)",
                    placeholder="Contoh: 450000",
                    help="Selisih antara saldo aktual dan catatan aplikasi akan otomatis disimpan.",
                )
                rec_notes = st.text_input(
                    "Catatan (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Cek saldo m-banking",
                )
            if st.form_submit_button("Simpan Penyesuaian Saldo", type="primary"):
                try:
                    saved_rec = service.reconcile_account_balance(
                        account_id=acc_options[rec_acc_label],
                        actual_balance=rec_actual,  # type: ignore[arg-type]
                        reconciliation_date=rec_date if isinstance(rec_date, date) else ref_date,
                        notes=rec_notes,
                    )
                    queue_toast(
                        f"Saldo {saved_rec.account_name} dicocokkan "
                        f"(selisih {format_signed_rupiah(saved_rec.discrepancy_amount)})."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal mencocokkan saldo: {exc}")

    st.markdown('<div class="pfa-section-title">Riwayat Pencocokan Saldo</div>', unsafe_allow_html=True)
    if all_reconciliations:
        rec_df = pd.DataFrame(
            [
                {
                    "ID": rec.id,
                    "Tanggal": rec.reconciliation_date.isoformat(),
                    "Akun": rec.account_name or f"#{rec.account_id}",
                    "Saldo Catatan": format_rupiah(rec.system_balance),
                    "Saldo Aktual": format_rupiah(rec.actual_balance),
                    "Selisih": format_signed_rupiah(rec.discrepancy_amount),
                    "Catatan": rec.notes or "-",
                }
                for rec in all_reconciliations
            ]
        )
        st.dataframe(rec_df, width="stretch", hide_index=True)
    else:
        st.caption("Belum ada riwayat pencocokan saldo.")

# --- TAB 4: KELOLA AKUN (TAMBAH, EDIT, & HAPUS PENUH) ---
with tab_manage:
    col_add, col_edit = st.columns(2, gap="large")

    with col_add:
        st.markdown('<div class="pfa-section-title">Tambah Akun Baru</div>', unsafe_allow_html=True)
        with st.form("create_account_form", clear_on_submit=True, border=True):
            new_acc_name = st.text_input(
                "Nama Akun",
                max_chars=VALIDATION_LIMITS.max_account_name_length,
                placeholder="Contoh: Bank Jago, OVO, Dompet Tunai",
            )
            new_acc_type = st.selectbox(
                "Jenis Akun",
                options=list(ALLOWED_ACCOUNT_TYPES),
                format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
            )
            new_acc_balance = st.text_input(
                "Saldo Awal (Rp)",
                value="0",
                help="Masukkan saldo awal dalam rupiah bulat.",
            )
            if st.form_submit_button("Tambah Akun", type="primary", width="stretch"):
                try:
                    created_acc = service.create_account(
                        name=new_acc_name,
                        account_type=new_acc_type,
                        initial_balance=new_acc_balance or 0,  # type: ignore[arg-type]
                    )
                    queue_toast(
                        f"Akun '{created_acc.name}' ditambahkan dengan saldo awal {format_rupiah(created_acc.initial_balance)}."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menambahkan akun: {exc}")

    with col_edit:
        st.markdown('<div class="pfa-section-title">Ubah atau Hapus Akun</div>', unsafe_allow_html=True)
        if not all_accounts:
            st.caption("Belum ada akun untuk diubah.")
        else:
            edit_map = {
                f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})"
                + (" [Nonaktif]" if not a.is_active else ""): a
                for a in all_accounts
                if a.id is not None
            }
            chosen_acc_label = st.selectbox("Pilih Akun", options=list(edit_map.keys()), key="edit_acc_select")
            chosen_acc = edit_map[chosen_acc_label]
            assert chosen_acc.id is not None

            with st.form(f"edit_account_form_{chosen_acc.id}", border=True):
                e_name = st.text_input(
                    "Nama Akun",
                    value=chosen_acc.name,
                    max_chars=VALIDATION_LIMITS.max_account_name_length,
                )
                type_list = list(ALLOWED_ACCOUNT_TYPES)
                e_type = st.selectbox(
                    "Jenis Akun",
                    options=type_list,
                    index=type_list.index(chosen_acc.account_type) if chosen_acc.account_type in type_list else 0,
                    format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
                )
                e_initial = st.text_input(
                    "Saldo Awal (Rp)",
                    value=str(chosen_acc.initial_balance),
                    help="Saldo saat ini otomatis dihitung ulang dari saldo awal + seluruh riwayat akun.",
                )
                e_active = st.checkbox("Akun aktif", value=chosen_acc.is_active)
                if st.form_submit_button("Simpan Perubahan Akun", type="primary", width="stretch"):
                    try:
                        updated = service.update_account(
                            chosen_acc.id,
                            name=e_name,
                            account_type=e_type,
                            initial_balance=e_initial,  # type: ignore[arg-type]
                            is_active=bool(e_active),
                        )
                        queue_toast(
                            f"Akun '{updated.name}' diperbarui (saldo terkini {format_rupiah(updated.current_balance)})."
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Gagal mengubah akun: {exc}")

            if st.button(
                f"Hapus Akun '{chosen_acc.name}'",
                key=f"del_acc_{chosen_acc.id}",
                type="secondary",
                width="stretch",
                help="Hanya bisa dihapus jika akun belum dipakai transaksi, pemasukan, transfer, atau pencocokan saldo.",
            ):
                try:
                    service.delete_account(chosen_acc.id)
                    queue_toast(f"Akun '{chosen_acc.name}' berhasil dihapus.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
