"""Halaman 3: Dompet & Saldo.

Menampilkan ringkasan saldo, kartu tiap akun dengan tombol Edit & Hapus langsung di tempatnya,
panel edit akun inline, serta navigasi bagian berbasis session_state (Catat Pemasukan,
Transfer Antar Akun, Cocokkan Saldo, dan Tambah Akun Baru) tanpa loncat balik ke tab awal.
"""

from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_empty_state
from components.quick_input import default_entry_date, flush_toast, queue_toast
from components.section_nav import render_section_nav, set_section_nav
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
    ACCOUNT_TYPE_ICONS,
    appbar_html,
    badge_html,
    note_html,
    stat_strip_html,
)

SECTION_STATE_KEY = "wallets_active_section"
EDIT_ACC_STATE_KEY = "wallets_editing_account_id"
SECTIONS: tuple[str, ...] = (
    "Catat Pemasukan",
    "Transfer Antar Akun",
    "Cocokkan Saldo",
    "Tambah Akun Baru",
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
        "Cek saldo tiap rekening, ubah atau hapus akun langsung dari kartunya, dan catat arus kas.",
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

# 4 kartu ringkasan saldo utama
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

# Header daftar akun + tombol cepat tambah akun
hdr_left, hdr_right = st.columns([3.4, 1.0], vertical_alignment="center")
with hdr_left:
    st.markdown('<div class="pfa-section-title">Daftar Akun</div>', unsafe_allow_html=True)
with hdr_right:
    if st.button("+ Tambah Akun", key="wallets_jump_add_acc", type="secondary", width="stretch"):
        set_section_nav(SECTION_STATE_KEY, "Tambah Akun Baru")
        st.session_state.pop(EDIT_ACC_STATE_KEY, None)
        st.rerun()

# Grid 3 kolom native Streamlit dengan tombol Edit & Hapus langsung di setiap kartu akun
action_error = st.session_state.pop("wallets_action_error", None)
if action_error:
    st.error(action_error)

if all_accounts:
    for row_start in range(0, len(all_accounts), 3):
        row_accs = all_accounts[row_start : row_start + 3]
        cols = st.columns(3, gap="medium")
        for col, acc in zip(cols, row_accs):
            assert acc.id is not None
            delta = acc.current_balance - acc.initial_balance
            delta_text = f"Saldo awal {format_rupiah(acc.initial_balance)} ({format_signed_rupiah(delta)})"
            icon = ACCOUNT_TYPE_ICONS.get(acc.account_type, "💼")
            type_label = ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type)
            status_badge = (
                badge_html(type_label, "teal", icon=False)
                if acc.is_active
                else badge_html("Nonaktif", "neutral")
            )
            accent_cls = f"pfa-acc-accent pfa-acc-accent-{html.escape(acc.account_type)}"
            with col:
                with st.container(border=True):
                    st.markdown(
                        f'<div class="{accent_cls}"></div>'
                        f'<div class="pfa-acc-name"><span class="pfa-acc-icon">{icon}</span> {html.escape(acc.name)}</div>'
                        f'<div class="pfa-acc-balance pfa-num">{html.escape(format_rupiah(acc.current_balance))}</div>'
                        f"<div>{status_badge}</div>"
                        f'<div class="pfa-acc-sub">{html.escape(delta_text)}</div>',
                        unsafe_allow_html=True,
                    )
                    b_edit, b_del = st.columns(2, gap="small")
                    with b_edit:
                        is_editing = st.session_state.get(EDIT_ACC_STATE_KEY) == acc.id
                        if st.button(
                            "Sedang Diedit" if is_editing else "Edit",
                            key=f"wallet_card_edit_{acc.id}",
                            type="primary" if is_editing else "secondary",
                            width="stretch",
                        ):
                            st.session_state[EDIT_ACC_STATE_KEY] = int(acc.id)
                            st.rerun()
                    with b_del:
                        if st.button(
                            "Hapus",
                            key=f"wallet_card_del_{acc.id}",
                            type="secondary",
                            width="stretch",
                            help="Hapus akun permanen jika belum punya riwayat transaksi.",
                        ):
                            try:
                                service.delete_account(acc.id)
                                if st.session_state.get(EDIT_ACC_STATE_KEY) == acc.id:
                                    st.session_state.pop(EDIT_ACC_STATE_KEY, None)
                                queue_toast(f"Akun '{acc.name}' berhasil dihapus.")
                                st.rerun()
                            except ValidationError as exc:
                                st.session_state["wallets_action_error"] = str(exc)
                                st.rerun()
else:
    render_empty_state(
        "Belum Ada Akun",
        "Tambah rekening bank, e-wallet, atau uang tunai pertamamu di bagian Tambah Akun Baru di bawah.",
    )

# Panel Edit Akun inline (otomatis terbuka saat tombol Edit pada kartu akun diklik)
editing_acc_id = st.session_state.get(EDIT_ACC_STATE_KEY)
editing_acc = next((a for a in all_accounts if a.id == editing_acc_id), None)
if editing_acc is not None and editing_acc.id is not None:
    with st.container(border=True):
        eh1, eh2 = st.columns([4.0, 1.0], vertical_alignment="center")
        with eh1:
            st.markdown(f"**Edit Akun: {editing_acc.name}**")
        with eh2:
            if st.button("Tutup", key="wallet_close_edit_panel", type="secondary", width="stretch"):
                st.session_state.pop(EDIT_ACC_STATE_KEY, None)
                st.rerun()

        with st.form(f"wallet_inline_edit_form_{editing_acc.id}", border=False):
            ec1, ec2, ec3 = st.columns([1.4, 1.1, 1.2])
            with ec1:
                e_name = st.text_input(
                    "Nama Akun",
                    value=editing_acc.name,
                    max_chars=VALIDATION_LIMITS.max_account_name_length,
                )
            with ec2:
                type_list = list(ALLOWED_ACCOUNT_TYPES)
                e_type = st.selectbox(
                    "Jenis Akun",
                    options=type_list,
                    index=type_list.index(editing_acc.account_type) if editing_acc.account_type in type_list else 0,
                    format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
                )
            with ec3:
                e_initial = st.text_input(
                    "Saldo Awal (Rp)",
                    value=str(editing_acc.initial_balance),
                    help="Saldo sekarang otomatis dihitung ulang dari saldo awal dan semua riwayatnya.",
                )
            ef1, ef2 = st.columns([2.0, 1.0], vertical_alignment="center")
            with ef1:
                e_active = st.checkbox("Akun aktif", value=editing_acc.is_active)
            with ef2:
                save_acc_btn = st.form_submit_button("Simpan Perubahan Akun", type="primary", width="stretch")

            if save_acc_btn:
                try:
                    updated = service.update_account(
                        editing_acc.id,
                        name=e_name,
                        account_type=e_type,
                        initial_balance=e_initial,  # type: ignore[arg-type]
                        is_active=bool(e_active),
                    )
                    st.session_state.pop(EDIT_ACC_STATE_KEY, None)
                    queue_toast(
                        f"Akun '{updated.name}' diperbarui (saldo sekarang {format_rupiah(updated.current_balance)})."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal mengubah akun: {exc}")

st.markdown("")

# Navigasi bagian tersimpan di session_state (tidak pernah loncat balik ke tab pertama)
active_section = render_section_nav(
    SECTIONS,
    state_key=SECTION_STATE_KEY,
    default="Tambah Akun Baru" if not all_accounts else "Catat Pemasukan",
)

acc_options = {
    f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)} | {format_rupiah(a.current_balance)})": int(
        a.id
    )
    for a in active_accounts
    if a.id is not None
}
acc_labels = list(acc_options.keys())

# --- BAGIAN 1: CATAT PEMASUKAN ---
if active_section == "Catat Pemasukan":
    if not acc_labels:
        st.markdown(
            note_html("Buat minimal 1 akun aktif dulu di bagian Tambah Akun Baru.", "warn"),
            unsafe_allow_html=True,
        )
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
                    help="Saldo akun bertambah, target budget bulanan tetap sama.",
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
        for inc in reversed(month_incomes):
            assert inc.id is not None
            with st.container(border=True):
                ic1, ic2, ic3 = st.columns([3.0, 1.3, 0.9], vertical_alignment="center")
                with ic1:
                    st.markdown(
                        f'<div class="pfa-row-title">{html.escape(inc.source)}</div>'
                        f'<div class="pfa-row-sub">{html.escape(format_indonesian_date(inc.entry_date))} | '
                        f'{html.escape(inc.account_name or f"Akun #{inc.account_id}")}'
                        + (f" | {html.escape(inc.notes)}" if inc.notes else "")
                        + "</div>",
                        unsafe_allow_html=True,
                    )
                with ic2:
                    st.markdown(
                        f'<div class="pfa-row-amt">+{html.escape(format_rupiah(inc.amount))}</div>',
                        unsafe_allow_html=True,
                    )
                with ic3:
                    if st.button("Hapus", key=f"del_inc_row_{inc.id}", type="secondary", width="stretch"):
                        try:
                            service.soft_delete_income(inc.id)
                            queue_toast(f"Pemasukan {format_rupiah(inc.amount)} dihapus dan saldo diperbarui.")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(str(exc))
    else:
        st.caption(f"Belum ada pemasukan di bulan {format_month_year(year, month)}.")

# --- BAGIAN 2: TRANSFER ANTAR AKUN ---
elif active_section == "Transfer Antar Akun":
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
                    help="Cuma biaya admin (> Rp0) yang dihitung jadi pengeluaran.",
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

# --- BAGIAN 3: COCOKKAN SALDO ---
elif active_section == "Cocokkan Saldo":
    if not acc_labels:
        st.markdown(note_html("Buat akun dulu di bagian Tambah Akun Baru.", "warn"), unsafe_allow_html=True)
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
                    help="Selisih saldo asli dan catatan aplikasi bakal langsung disesuaikan.",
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

# --- BAGIAN 4: TAMBAH AKUN BARU ---
else:
    st.markdown('<div class="pfa-section-title">Tambah Akun Baru</div>', unsafe_allow_html=True)
    with st.form("create_account_form", clear_on_submit=True, border=True):
        a1, a2, a3 = st.columns([1.4, 1.1, 1.2])
        with a1:
            new_acc_name = st.text_input(
                "Nama Akun",
                max_chars=VALIDATION_LIMITS.max_account_name_length,
                placeholder="Contoh: Bank Jago, OVO, Dompet Tunai",
            )
        with a2:
            new_acc_type = st.selectbox(
                "Jenis Akun",
                options=list(ALLOWED_ACCOUNT_TYPES),
                format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
            )
        with a3:
            new_acc_balance = st.text_input(
                "Saldo Awal (Rp)",
                value="0",
                help="Isi saldo awal pakai angka rupiah bulat.",
            )
        if st.form_submit_button("Tambah Akun", type="primary"):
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
