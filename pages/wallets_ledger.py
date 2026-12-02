"""Halaman 3 — Dompet & Saldo (Multi-Account Personal Ledger).

Menampilkan grid kartu akun modern (Bank, E-Wallet, Cash, Savings, Reward Wallet)
serta tab operasi Catat Pemasukan, Transfer Antar-Akun, Rekonsiliasi, dan Tambah Akun.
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
        f"Dompet & Saldo — {format_month_year(year, month)}",
        "Pantau saldo real-time seluruh akun, catat pemasukan, transfer antar-akun, dan rekonsiliasi.",
        pills=[
            badge_html(f"{ledger.active_account_count} Akun Aktif", "teal", icon=False),
            badge_html(f"Net Worth {format_rupiah(ledger.total_net_worth)}", "green" if ledger.total_net_worth >= 0 else "red", icon=False),
        ],
    ),
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# Ringkasan 4 angka utama ledger
# ------------------------------------------------------------------
st.markdown(
    stat_strip_html(
        [
            ("Total Kekayaan Bersih", format_rupiah(ledger.total_net_worth), f"{ledger.active_account_count} akun aktif", "teal"),
            ("Saldo Likuid", format_rupiah(ledger.liquid_balance), "Bank + E-Wallet + Tunai", ""),
            ("Saldo Tabungan", format_rupiah(ledger.savings_balance), "Akun bertipe savings", "green" if ledger.savings_balance > 0 else ""),
            ("Dompet Reward ★", format_rupiah(ledger.reward_wallet_balance), "Siap dibelanjakan sebagai reward", "amber" if ledger.reward_wallet_balance > 0 else ""),
        ]
    ),
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# Grid Kartu Akun Modern
# ------------------------------------------------------------------
st.markdown('<div class="pfa-section-title">Kartu Akun &amp; Saldo Terkini</div>', unsafe_allow_html=True)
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
        "Buat akun pertama Anda melalui tab Tambah Akun di bawah.",
    )

# ------------------------------------------------------------------
# Tab Operasi Ledger
# ------------------------------------------------------------------
tab_income, tab_transfer, tab_reconcile, tab_add = st.tabs(
    [
        "Catat Pemasukan",
        "Transfer Antar-Akun",
        "Rekonsiliasi",
        "Tambah Akun",
    ]
)

acc_options = {
    f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)} • {format_rupiah(a.current_balance)})": int(
        a.id
    )
    for a in active_accounts
    if a.id is not None
}
acc_labels = list(acc_options.keys())

# --- TAB 1: CATAT PEMASUKAN ---
with tab_income:
    if not acc_labels:
        st.markdown(note_html("Buat minimal satu akun aktif pada tab Tambah Akun.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("record_income_form", clear_on_submit=True, border=True):
            c1, c2 = st.columns(2)
            with c1:
                inc_date = st.date_input("Tanggal Pemasukan", value=default_dt)
                inc_account = st.selectbox("Akun Tujuan", options=acc_labels)
            with c2:
                inc_amount = st.text_input(
                    "Nominal Pemasukan (Rp)",
                    placeholder="Contoh: 8500000",
                    help="Menambah saldo akun & Cash Inflow tanpa mengubah target monthly_budget secara otomatis.",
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
                        f"Pemasukan #{saved_inc.id} sebesar {format_rupiah(saved_inc.amount)} "
                        f"ke {saved_inc.account_name or 'akun tujuan'} tersimpan."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan pemasukan: {exc}")

    st.markdown(
        f'<div class="pfa-section-title">Riwayat Pemasukan — {format_month_year(year, month)}</div>',
        unsafe_allow_html=True,
    )
    if month_incomes:
        inc_df = pd.DataFrame(
            [
                {
                    "ID": inc.id,
                    "Tanggal": inc.entry_date.isoformat(),
                    "Akun Tujuan": inc.account_name or f"Akun #{inc.account_id}",
                    "Sumber": inc.source,
                    "Nominal": format_rupiah(inc.amount),
                    "Catatan": inc.notes or "-",
                }
                for inc in reversed(month_incomes)
            ]
        )
        st.dataframe(inc_df, width="stretch", hide_index=True)

        inc_del_map = {
            f"#{inc.id} • {format_indonesian_date(inc.entry_date)} • {format_rupiah(inc.amount)} • {inc.source}": int(
                inc.id
            )
            for inc in reversed(month_incomes)
            if inc.id is not None
        }
        d1, d2 = st.columns([3, 1], vertical_alignment="bottom")
        with d1:
            sel_inc_del = st.selectbox("Pilih Pemasukan untuk Dihapus Lembut", options=list(inc_del_map.keys()))
        with d2:
            if st.button("Hapus Pemasukan", type="secondary", width="stretch"):
                try:
                    service.soft_delete_income(inc_del_map[sel_inc_del])
                    queue_toast("Catatan pemasukan dihapus lembut dan saldo akun dihitung ulang.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
    else:
        st.caption(f"Belum ada pemasukan tercatat pada periode {format_month_year(year, month)}.")

# --- TAB 2: TRANSFER ANTAR-AKUN ---
with tab_transfer:
    if len(acc_labels) < 2:
        st.markdown(note_html("Diperlukan minimal 2 akun aktif untuk transfer antar-akun.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("record_transfer_form", clear_on_submit=True, border=True):
            t1, t2 = st.columns(2)
            with t1:
                tr_from = st.selectbox("Akun Asal", options=acc_labels, index=0)
                tr_date = st.date_input("Tanggal Transfer", value=default_dt)
            with t2:
                tr_to = st.selectbox("Akun Tujuan", options=acc_labels, index=min(1, len(acc_labels) - 1))
                tr_amount = st.text_input(
                    "Nominal Pokok Transfer (Rp)",
                    placeholder="Contoh: 200000",
                    help="Pokok transfer memindahkan saldo antar-akun tanpa dihitung sebagai pengeluaran budget.",
                )
            t3, t4 = st.columns(2)
            with t3:
                tr_fee = st.text_input(
                    "Biaya Admin (Rp, 0 jika gratis)",
                    value="0",
                    help="Bila > Rp0, hanya biaya admin yang otomatis dicatat sebagai pengeluaran kas nyata.",
                )
            with t4:
                tr_notes = st.text_input(
                    "Catatan (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Top-up GoPay",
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
                        f"Transfer #{saved_tr.id} {format_rupiah(saved_tr.amount)} "
                        f"{saved_tr.from_account_name} → {saved_tr.to_account_name}{fee_note} tersimpan."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan transfer: {exc}")

    st.markdown('<div class="pfa-section-title">Riwayat Transfer Antar-Akun</div>', unsafe_allow_html=True)
    if all_transfers:
        tr_df = pd.DataFrame(
            [
                {
                    "ID": tr.id,
                    "Tanggal": tr.transfer_date.isoformat(),
                    "Dari Akun": tr.from_account_name or f"#{tr.from_account_id}",
                    "Ke Akun": tr.to_account_name or f"#{tr.to_account_id}",
                    "Pokok Transfer": format_rupiah(tr.amount),
                    "Biaya Admin": format_rupiah(tr.fee_amount),
                    "Catatan": tr.notes or "-",
                }
                for tr in all_transfers
            ]
        )
        st.dataframe(tr_df, width="stretch", hide_index=True)
    else:
        st.caption("Belum ada riwayat transfer antar-akun.")

# --- TAB 3: REKONSILIASI SALDO ---
with tab_reconcile:
    if not acc_labels:
        st.markdown(note_html("Belum ada akun aktif untuk direkonsiliasi.", "warn"), unsafe_allow_html=True)
    else:
        with st.form("reconcile_form", clear_on_submit=True, border=True):
            r1, r2 = st.columns(2)
            with r1:
                rec_acc_label = st.selectbox("Pilih Akun", options=acc_labels)
                rec_date = st.date_input("Tanggal Rekonsiliasi", value=ref_date)
            with r2:
                rec_actual = st.text_input(
                    "Saldo Aktual Sebenarnya (Rp)",
                    placeholder="Contoh: 450000",
                    help="Selisih (saldo aktual − saldo sistem) dicatat sebagai audit di `balance_reconciliations`.",
                )
                rec_notes = st.text_input(
                    "Catatan Rekonsiliasi (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Cek saldo m-banking",
                )
            if st.form_submit_button("Simpan Rekonsiliasi", type="primary"):
                try:
                    saved_rec = service.reconcile_account_balance(
                        account_id=acc_options[rec_acc_label],
                        actual_balance=rec_actual,  # type: ignore[arg-type]
                        reconciliation_date=rec_date if isinstance(rec_date, date) else ref_date,
                        notes=rec_notes,
                    )
                    queue_toast(
                        f"Rekonsiliasi {saved_rec.account_name} selesai "
                        f"(selisih {format_signed_rupiah(saved_rec.discrepancy_amount)})."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan rekonsiliasi: {exc}")

    st.markdown('<div class="pfa-section-title">Riwayat Audit Rekonsiliasi</div>', unsafe_allow_html=True)
    if all_reconciliations:
        rec_df = pd.DataFrame(
            [
                {
                    "ID": rec.id,
                    "Tanggal": rec.reconciliation_date.isoformat(),
                    "Akun": rec.account_name or f"#{rec.account_id}",
                    "Saldo Sistem": format_rupiah(rec.system_balance),
                    "Saldo Aktual": format_rupiah(rec.actual_balance),
                    "Selisih": format_signed_rupiah(rec.discrepancy_amount),
                    "Catatan": rec.notes or "-",
                }
                for rec in all_reconciliations
            ]
        )
        st.dataframe(rec_df, width="stretch", hide_index=True)
    else:
        st.caption("Belum ada riwayat rekonsiliasi saldo.")

# --- TAB 4: TAMBAH AKUN ---
with tab_add:
    with st.form("create_account_form", clear_on_submit=True, border=True):
        a1, a2, a3 = st.columns(3)
        with a1:
            new_acc_name = st.text_input(
                "Nama Akun",
                max_chars=VALIDATION_LIMITS.max_account_name_length,
                placeholder="Contoh: Bank Jago / OVO",
            )
        with a2:
            new_acc_type = st.selectbox(
                "Tipe Akun",
                options=list(ALLOWED_ACCOUNT_TYPES),
                format_func=lambda t: f"{ACCOUNT_TYPE_LABELS.get(t, t)} ({t})",
            )
        with a3:
            new_acc_balance = st.text_input(
                "Saldo Awal (Rp)",
                value="0",
                help="Bilangan bulat rupiah tanpa desimal.",
            )
        if st.form_submit_button("Tambah Akun", type="primary"):
            try:
                created_acc = service.create_account(
                    name=new_acc_name,
                    account_type=new_acc_type,
                    initial_balance=new_acc_balance or 0,  # type: ignore[arg-type]
                )
                queue_toast(
                    f"Akun '{created_acc.name}' dibuat dengan saldo awal {format_rupiah(created_acc.initial_balance)}."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Gagal membuat akun: {exc}")
