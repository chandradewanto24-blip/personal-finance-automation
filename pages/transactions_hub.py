"""Halaman 2: Transaksi & Catat Cepat.

Menyatukan 3 aktivitas transaksi sehari-hari:
1. Catat Cepat & Manual (ketik 1 baris atau isi form ringkas)
2. Impor Mutasi CSV (3 langkah: unggah, pratinjau, simpan)
3. Riwayat Transaksi (filter, ubah, hapus, dan pulihkan)
"""

from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_empty_state
from components.quick_input import (
    KIND_LABELS,
    QUICK_INPUT_SAMPLES,
    default_entry_date,
    flush_toast,
    queue_toast,
    set_text_callback,
)
from components.section_nav import render_section_nav
from components.sidebar import get_active_context
from config.settings import ACCOUNT_TYPE_LABELS, DEFAULT_INCOME_SOURCES, VALIDATION_LIMITS
from models.validators import ValidationError
from services.smart_parser import parse_quick_input
from services.statement_importer import (
    CsvColumnMapping,
    commit_csv_import,
    generate_sample_statement_csv,
    preview_csv_import,
)
from utils.date_utils import get_month_date_range
from utils.formatting import format_indonesian_date, format_month_year, format_rupiah
from utils.ui_theme import appbar_html, badge_html, note_html, stat_strip_html, steps_html

SECTION_STATE_KEY = "tx_active_section"
EDIT_TX_STATE_KEY = "tx_editing_id"
SECTIONS: tuple[str, ...] = (
    "Catat Cepat & Manual",
    "Impor Mutasi CSV",
    "Riwayat Transaksi",
)

flush_toast()
service, year, month, ref_date = get_active_context()
month_start, month_end = get_month_date_range(year, month)
default_tx_date = default_entry_date(ref_date, month_start, month_end)
active_period, _ = service.get_or_default_budget_period(year, month)
period_closed = bool(active_period.period_closed)

categories = service.list_categories(active_only=True)
all_categories = service.list_categories(active_only=False)
accounts = service.list_accounts(active_only=True)
all_accounts = service.list_accounts(active_only=False)

cat_name_to_id = {c.name: int(c.id) for c in categories if c.id is not None}
cat_names = list(cat_name_to_id.keys())
acc_name_to_id = {a.name: int(a.id) for a in accounts if a.id is not None}
acc_names = list(acc_name_to_id.keys())

pills = [
    badge_html(
        "Periode Tertutup" if period_closed else "Periode Terbuka",
        "neutral" if period_closed else "green",
        title=(
            "Bulan ini sudah ditutup. Buka lagi di Analitik & Reward kalau mau ubah transaksi."
            if period_closed
            else "Bulan ini masih aktif dan bisa diisi transaksi."
        ),
    )
]
st.markdown(
    appbar_html(
        f"Transaksi ({format_month_year(year, month)})",
        "Catat transaksi cepat, impor mutasi CSV, atau ubah dan hapus riwayat bulan ini.",
        pills=pills,
    ),
    unsafe_allow_html=True,
)

active_section = render_section_nav(SECTIONS, state_key=SECTION_STATE_KEY)

# ==================================================================
# BAGIAN 1: CATAT CEPAT & MANUAL
# ==================================================================
if active_section == "Catat Cepat & Manual":
    st.markdown('<div class="pfa-section-title">Catat Cepat 1 Baris</div>', unsafe_allow_html=True)

    ex_cols = st.columns(len(QUICK_INPUT_SAMPLES))
    for col, (chip_label, sample_text) in zip(ex_cols, QUICK_INPUT_SAMPLES):
        with col:
            st.button(
                chip_label,
                key=f"tx_sample_{chip_label}",
                type="tertiary",
                on_click=set_text_callback,
                args=("quick_input_text", sample_text),
                help=f"Isi contoh: {sample_text}",
            )

    raw_text = st.text_input(
        "Tulis transaksi dalam 1 baris",
        key="quick_input_text",
        placeholder='Contoh: "makan siang 35rb bca" atau "tf bca ke gopay 200rb admin 2500"',
        help="Otomatis baca nominal (rb/k/jt), kategori, akun, reward, pemasukan, dan transfer.",
    )

    if str(raw_text).strip():
        parsed = parse_quick_input(
            raw_text,
            categories=categories,
            accounts=accounts,
            reference_date=ref_date,
        )
        kind_display = (
            "Pengeluaran Reward"
            if parsed.kind == "expense" and parsed.is_reward
            else KIND_LABELS.get(parsed.kind, parsed.kind)
        )
        target_info = (
            f"{parsed.from_account_name or '?'} -> {parsed.to_account_name or '?'}"
            if parsed.kind == "transfer"
            else f"{parsed.income_source or '-'} -> {parsed.account_name or 'Pilih akun'}"
            if parsed.kind == "income"
            else f"{parsed.category_name or '-'} | {parsed.account_name or 'Tanpa akun'}"
        )
        st.markdown(
            stat_strip_html(
                [
                    ("Jenis Transaksi", kind_display, f"Tingkat cocok: {parsed.confidence}", "teal"),
                    (
                        "Nominal",
                        format_rupiah(parsed.amount) if parsed.amount else "Belum terbaca",
                        (
                            f"Biaya admin {format_rupiah(parsed.fee_amount)}"
                            if parsed.kind == "transfer" and parsed.fee_amount > 0
                            else "Rupiah bulat"
                        ),
                        "",
                    ),
                    ("Akun & Kategori", target_info, format_indonesian_date(parsed.entry_date), ""),
                ],
                columns=3,
            ),
            unsafe_allow_html=True,
        )
        for warn in parsed.warnings:
            st.markdown(note_html(warn, "warn"), unsafe_allow_html=True)

        with st.form("quick_input_confirm_form", border=True):
            st.markdown("**Cek & Sesuaikan Sebelum Simpan**")
            q_kind = st.selectbox(
                "Jenis Catatan",
                options=["expense", "income", "transfer"],
                index=["expense", "income", "transfer"].index(parsed.kind),
                format_func=lambda k: KIND_LABELS[k],
            )
            f1, f2 = st.columns(2)
            with f1:
                q_date = st.date_input("Tanggal", value=parsed.entry_date)
            with f2:
                q_amount = st.text_input("Nominal (Rp)", value=str(parsed.amount or ""))

            if q_kind == "expense":
                e1, e2 = st.columns(2)
                with e1:
                    default_cat_idx = cat_names.index(parsed.category_name) if parsed.category_name in cat_names else 0
                    q_cat = st.selectbox("Kategori", options=cat_names or ["-"], index=default_cat_idx)
                with e2:
                    acc_choices = ["(Tanpa Akun)"] + acc_names
                    default_acc_idx = acc_choices.index(parsed.account_name) if parsed.account_name in acc_choices else 0
                    q_acc = st.selectbox("Sumber Dana", options=acc_choices, index=default_acc_idx)
                q_desc = st.text_input(
                    "Catatan",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
                q_is_reward = st.checkbox(
                    "★ Pakai dana Reward",
                    value=parsed.is_reward,
                    help="Di luar jatah harian, tapi tetap masuk total pengeluaran.",
                )
            elif q_kind == "income":
                i1, i2 = st.columns(2)
                with i1:
                    src_options = list(DEFAULT_INCOME_SOURCES)
                    default_src_idx = src_options.index(parsed.income_source) if parsed.income_source in src_options else 0
                    q_source = st.selectbox("Sumber Pemasukan", options=src_options, index=default_src_idx)
                with i2:
                    if not acc_names:
                        st.markdown(note_html("Buat akun dulu di menu Dompet & Saldo.", "warn"), unsafe_allow_html=True)
                        q_acc = None
                    else:
                        default_acc_idx = acc_names.index(parsed.account_name) if parsed.account_name in acc_names else 0
                        q_acc = st.selectbox("Masuk ke Akun", options=acc_names, index=default_acc_idx)
                q_desc = st.text_input(
                    "Catatan",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
            else:
                tr1, tr2, tr3 = st.columns(3)
                if len(acc_names) < 2:
                    st.markdown(note_html("Perlu minimal 2 akun aktif untuk transfer.", "warn"), unsafe_allow_html=True)
                    q_from = None
                    q_to = None
                    q_fee = "0"
                else:
                    with tr1:
                        from_idx = acc_names.index(parsed.from_account_name) if parsed.from_account_name in acc_names else 0
                        q_from = st.selectbox("Dari Akun", options=acc_names, index=from_idx)
                    with tr2:
                        to_idx = (
                            acc_names.index(parsed.to_account_name)
                            if parsed.to_account_name in acc_names
                            else min(1, len(acc_names) - 1)
                        )
                        q_to = st.selectbox("Ke Akun", options=acc_names, index=to_idx)
                    with tr3:
                        q_fee = st.text_input(
                            "Biaya Admin (Rp)",
                            value=str(parsed.fee_amount),
                            help="Uang yang dipindah tidak mengurangi budget, cuma biaya admin yang dihitung keluar.",
                        )
                q_desc = st.text_input(
                    "Catatan Transfer",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )

            if st.form_submit_button("Simpan Transaksi", type="primary"):
                try:
                    tx_dt = q_date if isinstance(q_date, date) else ref_date
                    if q_kind == "expense":
                        acc_id_val = None if q_acc == "(Tanpa Akun)" else acc_name_to_id.get(q_acc)
                        saved = service.record_expense(
                            transaction_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            category_id=cat_name_to_id[q_cat],
                            description=q_desc,
                            is_reward=bool(q_is_reward),
                            is_complete=True,
                            account_id=acc_id_val,
                        )
                        queue_toast(f"Pengeluaran {format_rupiah(saved.amount)} tersimpan.")
                    elif q_kind == "income":
                        if not q_acc:
                            raise ValidationError("Pilih akun tujuan pemasukan dulu.")
                        saved_inc = service.record_income(
                            account_id=acc_name_to_id[q_acc],
                            entry_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            source=q_source,
                            notes=q_desc,
                        )
                        queue_toast(
                            f"Pemasukan {format_rupiah(saved_inc.amount)} ke {saved_inc.account_name} tersimpan."
                        )
                    else:
                        if not q_from or not q_to:
                            raise ValidationError("Pilih akun asal dan tujuan transfer dulu.")
                        saved_tr = service.record_transfer(
                            from_account_id=acc_name_to_id[q_from],
                            to_account_id=acc_name_to_id[q_to],
                            transfer_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            fee_amount=q_fee or 0,  # type: ignore[arg-type]
                            notes=q_desc,
                        )
                        queue_toast(
                            f"Transfer {format_rupiah(saved_tr.amount)} dari {saved_tr.from_account_name} "
                            f"ke {saved_tr.to_account_name} tersimpan."
                        )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Belum bisa disimpan: {exc}")

    st.divider()
    st.markdown('<div class="pfa-section-title">Catat Pengeluaran Manual</div>', unsafe_allow_html=True)
    if period_closed:
        st.markdown(
            note_html(
                f"Bulan {format_month_year(year, month)} sudah ditutup. Buka lagi di Analitik & Reward kalau mau tambah transaksi.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    if not cat_names:
        st.markdown(note_html("Belum ada kategori aktif. Tambah kategori dulu di Pengaturan.", "warn"), unsafe_allow_html=True)
    else:
        acc_label_map = {
            f"{a.name} ({format_rupiah(a.current_balance)})": int(a.id)
            for a in accounts
            if a.id is not None
        }
        with st.form("manual_expense_form", clear_on_submit=True, border=True):
            m1, m2, m3 = st.columns(3)
            with m1:
                tx_date = st.date_input("Tanggal", value=default_tx_date)
            with m2:
                amount_text = st.text_input(
                    "Nominal (Rp)",
                    placeholder="Contoh: 45000",
                    help="Tulis angka rupiah bulat tanpa koma desimal.",
                )
            with m3:
                selected_cat = st.selectbox("Kategori", options=["Pilih kategori"] + cat_names)

            m4, m5 = st.columns([1.1, 1.5])
            with m4:
                selected_acc = st.selectbox(
                    "Sumber Dana",
                    options=["(Tanpa Akun)"] + list(acc_label_map.keys()),
                    help="Kalau dipilih, saldo akun langsung berkurang otomatis.",
                )
            with m5:
                description = st.text_input(
                    "Catatan",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Makan siang kantin",
                )

            fl1, fl2, fl3 = st.columns([1.2, 1.2, 1.0], vertical_alignment="center")
            with fl1:
                is_reward = st.checkbox(
                    "★ Pakai dana Reward",
                    value=False,
                    help="Di luar budget harian, tetap masuk total pengeluaran.",
                )
            with fl2:
                is_complete = st.checkbox(
                    "Catatan sudah lengkap",
                    value=True,
                    help="Lepas centang kalau catatan masih sementara (reward tetap terkunci sampai lengkap).",
                )
            with fl3:
                manual_submit = st.form_submit_button("Simpan Pengeluaran", type="primary", width="stretch")

            if manual_submit:
                try:
                    if selected_cat == "Pilih kategori":
                        raise ValidationError("Pilih kategori dulu.")
                    if not amount_text.strip():
                        raise ValidationError("Isi nominal pengeluaran lebih dari Rp0.")
                    saved_tx = service.record_expense(
                        transaction_date=tx_date if isinstance(tx_date, date) else default_tx_date,
                        amount=amount_text,  # type: ignore[arg-type]
                        category_id=cat_name_to_id[selected_cat],
                        description=description,
                        is_reward=bool(is_reward),
                        is_complete=bool(is_complete),
                        require_category=True,
                        account_id=acc_label_map.get(selected_acc),
                    )
                    queue_toast(f"Pengeluaran {format_rupiah(saved_tx.amount)} ({selected_cat}) tersimpan.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Belum bisa disimpan: {exc}")

# ==================================================================
# BAGIAN 2: IMPOR MUTASI CSV (3 LANGKAH VISUAL)
# ==================================================================
elif active_section == "Impor Mutasi CSV":
    sample_csv = generate_sample_statement_csv(ref_date)

    u1, u2 = st.columns([2.2, 1.0], vertical_alignment="bottom")
    with u1:
        acc_select_options = ["(Tanpa Akun)"] + [
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})"
            for a in accounts
        ]
        acc_label_to_id = {
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})": int(a.id)
            for a in accounts
            if a.id is not None
        }
        selected_import_acc = st.selectbox(
            "Pilih Akun Tujuan",
            options=acc_select_options,
            index=1 if len(acc_select_options) > 1 else 0,
            help="Biar saldo akun ikut ter-update dan data yang sama tidak masuk dua kali.",
        )
    with u2:
        st.download_button(
            label="Unduh Contoh CSV",
            data=sample_csv.encode("utf-8"),
            file_name="contoh_mutasi.csv",
            mime="text/csv",
            width="stretch",
        )

    up1, up2 = st.columns([2.2, 1.0], vertical_alignment="center")
    with up1:
        uploaded_file = st.file_uploader(
            "Unggah File Mutasi CSV",
            type=["csv"],
            help="Bisa format Debit/Kredit atau Nominal + Tipe. File diproses langsung di sini.",
        )
    with up2:
        use_sample = st.checkbox(
            "Coba pakai CSV contoh",
            value=False,
            help="Coba lihat pratinjau pakai file CSV contoh.",
        )

    csv_payload: str | bytes | None = (
        uploaded_file.getvalue() if uploaded_file is not None else sample_csv if use_sample else None
    )
    active_step = 0 if csv_payload is None else 1

    steps_slot = st.empty()
    steps_slot.markdown(
        steps_html(
            [
                "Pilih Akun & Unggah CSV",
                "Pratinjau & Kategori Otomatis",
                "Simpan Tanpa Data Ganda",
            ],
            active_index=active_step,
        ),
        unsafe_allow_html=True,
    )

    if csv_payload is not None:
        target_account_id = acc_label_to_id.get(selected_import_acc)
        initial_preview = preview_csv_import(csv_payload, service=service, account_id=target_account_id)

        if not initial_preview.headers:
            st.error("File CSV kosong atau tidak punya judul kolom yang valid.")
        else:
            with st.expander("Atur Kolom CSV (Opsional)", expanded=False):
                col_opts = ["(Tidak Dipakai)"] + initial_preview.headers

                def _col_idx(name: str | None) -> int:
                    return col_opts.index(name) if name in col_opts else 0

                m1, m2, m3 = st.columns(3)
                with m1:
                    map_date = st.selectbox("Kolom Tanggal", options=col_opts, index=_col_idx(initial_preview.mapping.date_col))
                    map_desc = st.selectbox("Kolom Catatan", options=col_opts, index=_col_idx(initial_preview.mapping.description_col))
                with m2:
                    map_amount = st.selectbox("Kolom Nominal Tunggal", options=col_opts, index=_col_idx(initial_preview.mapping.amount_col))
                    map_type = st.selectbox("Kolom Tipe DB/CR", options=col_opts, index=_col_idx(initial_preview.mapping.type_col))
                with m3:
                    map_debit = st.selectbox("Kolom Keluar (Debit)", options=col_opts, index=_col_idx(initial_preview.mapping.debit_col))
                    map_credit = st.selectbox("Kolom Masuk (Kredit)", options=col_opts, index=_col_idx(initial_preview.mapping.credit_col))

                custom_mapping = CsvColumnMapping(
                    date_col=None if map_date == "(Tidak Dipakai)" else map_date,
                    description_col=None if map_desc == "(Tidak Dipakai)" else map_desc,
                    amount_col=None if map_amount == "(Tidak Dipakai)" else map_amount,
                    type_col=None if map_type == "(Tidak Dipakai)" else map_type,
                    debit_col=None if map_debit == "(Tidak Dipakai)" else map_debit,
                    credit_col=None if map_credit == "(Tidak Dipakai)" else map_credit,
                    category_col=initial_preview.mapping.category_col,
                    reward_col=initial_preview.mapping.reward_col,
                )

            preview = preview_csv_import(
                csv_payload,
                service=service,
                account_id=target_account_id,
                mapping=custom_mapping,
            )
            if preview.ready_count > 0:
                steps_slot.markdown(
                    steps_html(
                        [
                            "Pilih Akun & Unggah CSV",
                            "Pratinjau & Kategori Otomatis",
                            "Simpan Tanpa Data Ganda",
                        ],
                        active_index=2,
                    ),
                    unsafe_allow_html=True,
                )

            st.markdown(
                stat_strip_html(
                    [
                        (
                            "Siap Disimpan",
                            str(preview.ready_count),
                            f"Keluar {format_rupiah(preview.total_ready_expense)} | Masuk {format_rupiah(preview.total_ready_income)}",
                            "green" if preview.ready_count > 0 else "",
                        ),
                        ("Data Ganda Dilewati", str(preview.duplicate_count), "Otomatis dicegah", "amber" if preview.duplicate_count else ""),
                        ("Bulan Tertutup", str(preview.closed_period_count), "Bulan sudah dikunci", "red" if preview.closed_period_count else ""),
                        ("Perlu Dicek", str(preview.error_count), "Tanggal/nominal tidak valid", "red" if preview.error_count else ""),
                    ],
                    columns=4,
                ),
                unsafe_allow_html=True,
            )

            status_display = {
                "ready": "Siap Simpan",
                "duplicate": "Ganda (Lewati)",
                "closed_period": "Bulan Tertutup",
                "error": "Tidak Valid",
            }
            preview_df = pd.DataFrame(
                [
                    {
                        "Baris": r.row_number,
                        "Status": status_display.get(r.status, r.status),
                        "Jenis": (
                            "Pemasukan"
                            if r.kind == "income"
                            else "★ Reward"
                            if r.is_reward
                            else "Budget"
                        ),
                        "Tanggal": r.entry_date.isoformat() if r.entry_date else "-",
                        "Nominal": format_rupiah(r.amount) if r.amount else "-",
                        "Kategori / Sumber": r.income_source if r.kind == "income" else (r.category_name or "-"),
                        "Catatan": r.description,
                        "Info": r.message,
                    }
                    for r in preview.rows
                ]
            )
            st.dataframe(preview_df, width="stretch", hide_index=True)

            if preview.ready_count > 0:
                if st.button(f"Simpan Hasil Impor ({preview.ready_count} Baris)", type="primary"):
                    commit_res = commit_csv_import(preview, service=service)
                    queue_toast(
                        f"Impor selesai: {commit_res.imported_expenses} pengeluaran dan "
                        f"{commit_res.imported_incomes} pemasukan tersimpan "
                        f"({commit_res.skipped_duplicates} ganda dilewati)."
                    )
                    st.rerun()
            else:
                st.markdown(
                    note_html("Belum ada baris baru yang bisa disimpan. Data yang sudah pernah masuk otomatis dilewati.", "info"),
                    unsafe_allow_html=True,
                )

# ==================================================================
# BAGIAN 3: RIWAYAT TRANSAKSI (EDIT & HAPUS LANGSUNG PER BARIS)
# ==================================================================
else:
    all_cat_map = {c.name: int(c.id) for c in all_categories if c.id is not None}

    f1, f2, f3 = st.columns([1.2, 1.1, 1.0], vertical_alignment="bottom")
    with f1:
        filter_cat = st.selectbox("Kategori", options=["Semua Kategori"] + sorted(all_cat_map.keys()))
    with f2:
        filter_type = st.selectbox("Jenis", options=["Semua", "Dari Budget", "★ Reward"])
    with f3:
        include_deleted = st.checkbox("Tampilkan yang dihapus", value=False)

    all_txs = service.list_month_transactions(year, month, include_deleted=include_deleted)
    filtered_txs = [
        tx
        for tx in all_txs
        if (filter_cat == "Semua Kategori" or (tx.category_name or "Tanpa Kategori") == filter_cat)
        and (filter_type != "Dari Budget" or not tx.is_reward)
        and (filter_type != "★ Reward" or tx.is_reward)
    ]

    active_filtered = [tx for tx in filtered_txs if tx.deleted_at is None]
    eligible_total = sum(tx.amount for tx in active_filtered if not tx.is_reward)
    reward_total = sum(tx.amount for tx in active_filtered if tx.is_reward)

    st.markdown(
        stat_strip_html(
            [
                ("Jumlah Transaksi", str(len(active_filtered)), "Sesuai filter aktif", ""),
                ("Terpakai dari Budget", format_rupiah(eligible_total), "Masuk hitungan budget", "teal"),
                ("Pengeluaran Reward ★", format_rupiah(reward_total), "Di luar budget harian", "amber"),
                ("Total Pengeluaran", format_rupiah(eligible_total + reward_total), "Budget + Reward", ""),
            ],
            columns=4,
        ),
        unsafe_allow_html=True,
    )

    if period_closed:
        st.markdown(
            note_html(
                f"Bulan {format_month_year(year, month)} sudah ditutup. Buka lagi di Analitik & Reward kalau mau ubah atau hapus transaksi.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    tx_err = st.session_state.pop("tx_row_error", None)
    if tx_err:
        st.error(tx_err)

    if not filtered_txs:
        render_empty_state(
            "Belum Ada Transaksi",
            "Belum ada transaksi yang cocok sama filter ini.",
        )
    else:
        ordered_txs = list(reversed(filtered_txs))
        active_editable_txs = [tx for tx in ordered_txs if tx.id is not None and tx.deleted_at is None]

        # Panel Edit Transaksi (pemilih transaksi di luar form agar isi form langsung berubah saat ganti pilihan)
        editing_tx_id = st.session_state.get(EDIT_TX_STATE_KEY)
        editing_tx = next((tx for tx in active_editable_txs if tx.id == editing_tx_id), None)

        if editing_tx is not None and editing_tx.id is not None:
            with st.container(border=True):
                eh1, eh2 = st.columns([4.0, 1.0], vertical_alignment="center")
                with eh1:
                    st.markdown(f"**Edit Transaksi #{editing_tx.id}**")
                with eh2:
                    if st.button("Tutup", key="tx_close_edit_panel", type="secondary", width="stretch"):
                        st.session_state.pop(EDIT_TX_STATE_KEY, None)
                        st.rerun()

                # Pemilih cepat di luar form agar bisa langsung pindah ke transaksi lain
                pick_ids = [int(tx.id) for tx in active_editable_txs if tx.id is not None]
                pick_labels = {
                    int(tx.id): (
                        f"#{tx.id} | {format_indonesian_date(tx.transaction_date)} | "
                        f"{format_rupiah(tx.amount)} | {tx.category_name or 'Tanpa Kategori'} "
                        f"({(tx.description or '-')[:28]})"
                    )
                    for tx in active_editable_txs
                    if tx.id is not None
                }
                chosen_id = st.selectbox(
                    "Ganti Transaksi yang Diedit",
                    options=pick_ids,
                    index=pick_ids.index(int(editing_tx.id)),
                    format_func=lambda tid: pick_labels[tid],
                    key=f"tx_edit_switcher_{editing_tx.id}",
                )
                if chosen_id != editing_tx.id:
                    st.session_state[EDIT_TX_STATE_KEY] = int(chosen_id)
                    st.rerun()

                acc_name_map_all = {a.name: int(a.id) for a in all_accounts if a.id is not None}
                acc_choices_all = ["(Tanpa Akun)"] + list(acc_name_map_all.keys())
                cat_choices_all = cat_names if cat_names else [editing_tx.category_name or "Lainnya"]
                current_cat_idx = (
                    cat_choices_all.index(editing_tx.category_name)
                    if editing_tx.category_name in cat_choices_all
                    else 0
                )
                current_acc_idx = (
                    acc_choices_all.index(editing_tx.account_name)
                    if editing_tx.account_name in acc_choices_all
                    else 0
                )

                # Form ber-key ID transaksi agar semua nilai langsung terisi ulang saat ganti transaksi
                with st.form(f"edit_transaction_form_{editing_tx.id}", border=False):
                    e1, e2, e3 = st.columns(3)
                    with e1:
                        edit_date = st.date_input("Tanggal", value=editing_tx.transaction_date, disabled=period_closed)
                    with e2:
                        edit_amount = st.text_input("Nominal (Rp)", value=str(editing_tx.amount), disabled=period_closed)
                    with e3:
                        edit_cat = st.selectbox(
                            "Kategori", options=cat_choices_all, index=current_cat_idx, disabled=period_closed
                        )

                    ec1, ec2 = st.columns([1.1, 1.5])
                    with ec1:
                        edit_acc = st.selectbox(
                            "Sumber Dana", options=acc_choices_all, index=current_acc_idx, disabled=period_closed
                        )
                    with ec2:
                        edit_desc = st.text_input(
                            "Catatan",
                            value=editing_tx.description,
                            max_chars=VALIDATION_LIMITS.max_description_length,
                            disabled=period_closed,
                        )

                    ef1, ef2, ef3 = st.columns([1.2, 1.2, 1.0], vertical_alignment="center")
                    with ef1:
                        edit_is_reward = st.checkbox(
                            "★ Pakai dana Reward", value=editing_tx.is_reward, disabled=period_closed
                        )
                    with ef2:
                        edit_is_complete = st.checkbox(
                            "Catatan lengkap", value=editing_tx.is_complete, disabled=period_closed
                        )
                    with ef3:
                        save_edit = st.form_submit_button(
                            "Simpan Perubahan", type="primary", width="stretch", disabled=period_closed
                        )

                    if save_edit:
                        try:
                            new_acc_id = None if edit_acc == "(Tanpa Akun)" else acc_name_map_all.get(edit_acc)
                            cat_id_val = cat_name_to_id.get(edit_cat) or editing_tx.category_id
                            if cat_id_val is None:
                                raise ValidationError("Pilih kategori dulu.")
                            service.update_expense(
                                editing_tx.id,
                                transaction_date=edit_date if isinstance(edit_date, date) else editing_tx.transaction_date,
                                amount=edit_amount,  # type: ignore[arg-type]
                                category_id=cat_id_val,
                                description=edit_desc,
                                is_reward=bool(edit_is_reward),
                                is_complete=bool(edit_is_complete),
                                account_id=new_acc_id,
                            )
                            st.session_state.pop(EDIT_TX_STATE_KEY, None)
                            queue_toast(f"Transaksi #{editing_tx.id} berhasil diperbarui.")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(f"Gagal memperbarui: {exc}")

        st.markdown('<div class="pfa-section-title">Daftar Transaksi</div>', unsafe_allow_html=True)
        for tx in ordered_txs:
            if tx.id is None:
                continue
            is_deleted = tx.deleted_at is not None
            is_editing = st.session_state.get(EDIT_TX_STATE_KEY) == tx.id
            badges = []
            if tx.is_reward:
                badges.append(badge_html("Reward", "amber"))
            if is_deleted:
                badges.append(badge_html("Dihapus", "red", icon=False))
            badge_str = " ".join(badges)
            amt_cls = "pfa-row-amt pfa-row-amt-reward" if tx.is_reward else "pfa-row-amt"
            title_text = tx.description or (tx.category_name or "Pengeluaran")
            sub_text = (
                f"#{tx.id} | {format_indonesian_date(tx.transaction_date)} | "
                f"{tx.category_name or 'Tanpa Kategori'} | {tx.account_name or 'Tanpa Akun'}"
            )
            with st.container(border=True):
                rc1, rc2, rc3, rc4 = st.columns([2.9, 1.25, 0.85, 0.85], vertical_alignment="center")
                with rc1:
                    st.markdown(
                        f'<div class="pfa-row-title">{html.escape(title_text)} {badge_str}</div>'
                        f'<div class="pfa-row-sub">{html.escape(sub_text)}</div>',
                        unsafe_allow_html=True,
                    )
                with rc2:
                    st.markdown(
                        f'<div class="{amt_cls}">{html.escape(format_rupiah(tx.amount))}</div>',
                        unsafe_allow_html=True,
                    )
                if is_deleted:
                    with rc3:
                        st.caption("Dihapus")
                    with rc4:
                        if st.button(
                            "Pulihkan",
                            key=f"restore_tx_row_{tx.id}",
                            type="primary",
                            width="stretch",
                            disabled=period_closed,
                        ):
                            try:
                                service.restore_transaction(tx.id)
                                queue_toast(f"Transaksi #{tx.id} berhasil dipulihkan.")
                                st.rerun()
                            except ValidationError as exc:
                                st.session_state["tx_row_error"] = f"Gagal memulihkan: {exc}"
                                st.rerun()
                else:
                    with rc3:
                        if st.button(
                            "Edit",
                            key=f"edit_tx_row_{tx.id}",
                            type="primary" if is_editing else "secondary",
                            width="stretch",
                            disabled=period_closed,
                        ):
                            st.session_state[EDIT_TX_STATE_KEY] = int(tx.id)
                            st.rerun()
                    with rc4:
                        if st.button(
                            "Hapus",
                            key=f"del_tx_row_{tx.id}",
                            type="secondary",
                            width="stretch",
                            disabled=period_closed,
                            help="Bisa dipulihkan lagi lewat centang 'Tampilkan yang dihapus'.",
                        ):
                            try:
                                service.soft_delete_transaction(tx.id)
                                if st.session_state.get(EDIT_TX_STATE_KEY) == tx.id:
                                    st.session_state.pop(EDIT_TX_STATE_KEY, None)
                                queue_toast(f"Transaksi #{tx.id} berhasil dihapus.")
                                st.rerun()
                            except ValidationError as exc:
                                st.session_state["tx_row_error"] = f"Gagal menghapus: {exc}"
                                st.rerun()

