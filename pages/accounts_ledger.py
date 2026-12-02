"""Halaman Akun & Saldo — Multi-Account Personal Ledger, Pemasukan, Transfer, dan Rekonsiliasi."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_empty_state, render_metric_card, render_page_header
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

service, year, month, ref_date = get_active_context()
month_start, month_end = get_month_date_range(year, month)
default_entry_date = ref_date if month_start <= ref_date <= month_end else month_end

ledger = service.get_ledger_summary()
all_accounts = service.list_accounts(active_only=False)
active_accounts = [a for a in all_accounts if a.is_active and a.id is not None]
month_incomes = service.list_month_incomes(year, month, include_deleted=False)
all_transfers = service.list_transfers()
all_reconciliations = service.list_reconciliations()

render_page_header(
    f"Akun & Saldo Personal Ledger — {format_month_year(year, month)}",
    "Pantau saldo real-time antar-akun, catat pemasukan tanpa mengubah target budget, lakukan transfer beserta biaya admin, dan rekonsiliasi saldo aktual.",
)

if "ledger_feedback" in st.session_state:
    kind, msg = st.session_state.pop("ledger_feedback")
    if kind == "success":
        st.success(msg)
    else:
        st.info(msg)

# ------------------------------------------------------------------
# Ringkasan Saldo Utama (Net Worth, Likuid, Tabungan, Dompet Reward)
# ------------------------------------------------------------------
k1, k2, k3, k4 = st.columns(4)
with k1:
    render_metric_card(
        "Total Kekayaan Bersih (Net Worth)",
        format_rupiah(ledger.total_net_worth),
        f"Total saldo dari {ledger.active_account_count} akun aktif",
        status_label="Ledger Aktif",
        status_tone="green" if ledger.total_net_worth >= 0 else "red",
    )
with k2:
    render_metric_card(
        "Saldo Likuid Operasional",
        format_rupiah(ledger.liquid_balance),
        "Gabungan Rekening Bank, E-Wallet, dan Kas/Tunai",
    )
with k3:
    render_metric_card(
        "Saldo Tabungan",
        format_rupiah(ledger.savings_balance),
        "Akun khusus tipe Tabungan (savings)",
        status_label="Tabungan",
        status_tone="green" if ledger.savings_balance > 0 else "neutral",
    )
with k4:
    render_metric_card(
        "Saldo Dompet Reward",
        format_rupiah(ledger.reward_wallet_balance),
        "Dana alokasi reward terkonfirmasi yang siap dibelanjakan",
        status_label="Reward Wallet",
        status_tone="neutral",
    )

st.divider()

# ------------------------------------------------------------------
# Daftar Akun & Saldo Saat Ini
# ------------------------------------------------------------------
st.subheader("Daftar Akun & Saldo Terkini")
if all_accounts:
    acc_rows = [
        {
            "ID": acc.id,
            "Nama Akun": acc.name,
            "Tipe Akun": ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type),
            "Saldo Awal": format_rupiah(acc.initial_balance),
            "Saldo Saat Ini": format_rupiah(acc.current_balance),
            "Status": "Aktif" if acc.is_active else "Nonaktif",
        }
        for acc in all_accounts
    ]
    st.dataframe(pd.DataFrame(acc_rows), width="stretch", hide_index=True)
else:
    render_empty_state(
        "Belum Ada Akun Terdaftar",
        "Buat akun pertama Anda melalui tab Tambah / Kelola Akun di bawah, atau muat dummy data di menu Pengaturan & Dummy Data.",
    )

st.divider()

# ------------------------------------------------------------------
# Tab Operasi Personal Ledger
# ------------------------------------------------------------------
tab_income, tab_transfer, tab_reconcile, tab_accounts = st.tabs(
    [
        "Catat Pemasukan",
        "Transfer Antar-Akun",
        "Rekonsiliasi Saldo",
        "Tambah / Kelola Akun",
    ]
)

acc_options = {
    f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)} — {format_rupiah(a.current_balance)})": int(
        a.id
    )
    for a in active_accounts
    if a.id is not None
}
acc_labels = list(acc_options.keys())

# --- TAB 1: CATAT PEMASUKAN ---
with tab_income:
    st.subheader(f"Catat Pemasukan — {format_month_year(year, month)}")
    st.info(
        "**Aturan Produk:** Pemasukan menambah saldo akun dan `total_cash_inflow` serta `net_cash_flow`, "
        "namun **tidak pernah mengubah target `monthly_budget` secara otomatis**."
    )

    if not acc_labels:
        st.warning("Buat minimal satu akun aktif terlebih dahulu pada tab **Tambah / Kelola Akun**.")
    else:
        with st.form("record_income_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                inc_date = st.date_input("Tanggal Pemasukan", value=default_entry_date)
                inc_account = st.selectbox("Akun Tujuan Pemasukan", options=acc_labels)
            with c2:
                inc_amount = st.text_input(
                    "Nominal Pemasukan (Rp, bilangan bulat)",
                    placeholder="Contoh: 8500000",
                )
                inc_source = st.selectbox(
                    "Sumber / Kategori Pemasukan",
                    options=list(DEFAULT_INCOME_SOURCES),
                )
            inc_notes = st.text_input(
                "Catatan Pemasukan (opsional)",
                max_chars=VALIDATION_LIMITS.max_description_length,
                placeholder="Contoh: Gaji bulanan sintetis (dummy)",
            )
            submit_inc = st.form_submit_button("Simpan Pemasukan", type="primary")
            if submit_inc:
                try:
                    saved_inc = service.record_income(
                        account_id=acc_options[inc_account],
                        entry_date=inc_date if isinstance(inc_date, date) else default_entry_date,
                        amount=inc_amount,  # type: ignore[arg-type]
                        source=inc_source,
                        notes=inc_notes,
                    )
                    st.session_state["ledger_feedback"] = (
                        "success",
                        f"Pemasukan #{saved_inc.id} sebesar {format_rupiah(saved_inc.amount)} "
                        f"berhasil dicatat ke {saved_inc.account_name or 'akun tujuan'}.",
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan pemasukan: {exc}")

    st.subheader(f"Riwayat Pemasukan — {format_month_year(year, month)}")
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
            f"#{inc.id} | {format_indonesian_date(inc.entry_date)} | {format_rupiah(inc.amount)} | {inc.source}": int(
                inc.id
            )
            for inc in reversed(month_incomes)
            if inc.id is not None
        }
        del_col1, del_col2 = st.columns([3, 1])
        with del_col1:
            sel_inc_del = st.selectbox("Pilih Pemasukan untuk Dihapus Lembut", options=list(inc_del_map.keys()))
        with del_col2:
            st.write("")
            st.write("")
            if st.button("Hapus Pemasukan", type="secondary", width="stretch"):
                try:
                    service.soft_delete_income(inc_del_map[sel_inc_del])
                    st.session_state["ledger_feedback"] = (
                        "info",
                        "Catatan pemasukan berhasil dihapus lembut dan saldo akun telah dihitung ulang.",
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))
    else:
        st.caption(f"Belum ada pemasukan tercatat pada periode {format_month_year(year, month)}.")

# --- TAB 2: TRANSFER ANTAR-AKUN ---
with tab_transfer:
    st.subheader("Transfer Antar-Akun")
    st.caption(
        "Pokok transfer memindahkan saldo antar-akun tanpa dihitung sebagai pengeluaran budget (tidak terjadi double counting). "
        "Apabila ada **Biaya Admin (> Rp0)**, hanya biaya admin tersebut yang otomatis dicatat sebagai pengeluaran kas nyata."
    )

    if len(acc_labels) < 2:
        st.warning("Minimal diperlukan 2 akun aktif untuk melakukan transfer antar-akun.")
    else:
        with st.form("record_transfer_form", clear_on_submit=True):
            t1, t2 = st.columns(2)
            with t1:
                tr_from = st.selectbox("Akun Asal", options=acc_labels, index=0)
                tr_date = st.date_input("Tanggal Transfer", value=default_entry_date)
            with t2:
                tr_to = st.selectbox("Akun Tujuan", options=acc_labels, index=min(1, len(acc_labels) - 1))
                tr_amount = st.text_input(
                    "Nominal Pokok Transfer (Rp, bilangan bulat)",
                    placeholder="Contoh: 200000",
                )
            t3, t4 = st.columns(2)
            with t3:
                tr_fee = st.text_input(
                    "Biaya Admin Transfer (Rp, 0 jika gratis)",
                    value="0",
                    placeholder="Contoh: 2500",
                )
            with t4:
                tr_notes = st.text_input(
                    "Catatan Transfer (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Top-up GoPay bulanan",
                )

            submit_tr = st.form_submit_button("Simpan Transfer", type="primary")
            if submit_tr:
                try:
                    saved_tr = service.record_transfer(
                        from_account_id=acc_options[tr_from],
                        to_account_id=acc_options[tr_to],
                        transfer_date=tr_date if isinstance(tr_date, date) else default_entry_date,
                        amount=tr_amount,  # type: ignore[arg-type]
                        fee_amount=tr_fee or 0,  # type: ignore[arg-type]
                        notes=tr_notes,
                    )
                    fee_note = (
                        f" + biaya admin {format_rupiah(saved_tr.fee_amount)} dicatat sebagai pengeluaran."
                        if saved_tr.fee_amount > 0
                        else " (tanpa biaya admin)."
                    )
                    st.session_state["ledger_feedback"] = (
                        "success",
                        f"Transfer #{saved_tr.id} sebesar {format_rupiah(saved_tr.amount)} "
                        f"dari {saved_tr.from_account_name} ke {saved_tr.to_account_name} berhasil disimpan{fee_note}",
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan transfer: {exc}")

    st.subheader("Riwayat Transfer Antar-Akun")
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
    st.subheader("Rekonsiliasi Saldo Akun")
    st.caption(
        "Cocokkan saldo tercatat sistem dengan saldo fisik / mutasi m-banking aktual. "
        "Selisih (`actual_balance - system_balance`) tercatat rapi pada tabel audit `balance_reconciliations`."
    )

    if not acc_labels:
        st.warning("Belum ada akun aktif untuk direkonsiliasi.")
    else:
        with st.form("reconcile_form", clear_on_submit=True):
            r1, r2 = st.columns(2)
            with r1:
                rec_acc_label = st.selectbox("Pilih Akun", options=acc_labels)
                rec_date = st.date_input("Tanggal Rekonsiliasi", value=ref_date)
            with r2:
                rec_actual = st.text_input(
                    "Saldo Aktual Sebenarnya (Rp, bilangan bulat)",
                    placeholder="Contoh: 450000",
                )
                rec_notes = st.text_input(
                    "Catatan Rekonsiliasi (opsional)",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Cek saldo m-banking akhir pekan",
                )
            submit_rec = st.form_submit_button("Simpan Rekonsiliasi Saldo", type="primary")
            if submit_rec:
                try:
                    saved_rec = service.reconcile_account_balance(
                        account_id=acc_options[rec_acc_label],
                        actual_balance=rec_actual,  # type: ignore[arg-type]
                        reconciliation_date=rec_date if isinstance(rec_date, date) else ref_date,
                        notes=rec_notes,
                    )
                    st.session_state["ledger_feedback"] = (
                        "success",
                        f"Rekonsiliasi #{saved_rec.id} untuk {saved_rec.account_name} selesai: "
                        f"Saldo sistem {format_rupiah(saved_rec.system_balance)} → "
                        f"Aktual {format_rupiah(saved_rec.actual_balance)} "
                        f"(selisih {format_signed_rupiah(saved_rec.discrepancy_amount)}).",
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan rekonsiliasi: {exc}")

    st.subheader("Riwayat Audit Rekonsiliasi Saldo")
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

# --- TAB 4: TAMBAH / KELOLA AKUN ---
with tab_accounts:
    st.subheader("Tambah Akun Keuangan Baru")
    with st.form("create_account_form", clear_on_submit=True):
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
                "Saldo Awal (Rp, bilangan bulat)",
                value="0",
                placeholder="Contoh: 1000000",
            )
        submit_acc = st.form_submit_button("Tambah Akun", type="primary")
        if submit_acc:
            try:
                created_acc = service.create_account(
                    name=new_acc_name,
                    account_type=new_acc_type,
                    initial_balance=new_acc_balance or 0,  # type: ignore[arg-type]
                )
                st.session_state["ledger_feedback"] = (
                    "success",
                    f"Akun '{created_acc.name}' ({ACCOUNT_TYPE_LABELS.get(created_acc.account_type, created_acc.account_type)}) "
                    f"berhasil dibuat dengan saldo awal {format_rupiah(created_acc.initial_balance)}.",
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Gagal membuat akun: {exc}")
