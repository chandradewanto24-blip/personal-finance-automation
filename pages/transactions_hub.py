"""Halaman 2 — Transaksi & Auto-Input.

Menggabungkan 3 alur kerja pencatatan & pengelolaan transaksi dalam satu workspace bersih:
1. Quick-Input & Catat Manual (parser 1 baris editable + form manual ringkas)
2. Import Mutasi CSV (3 langkah visual: unggah -> dry-run preview -> commit aman tanpa duplikat)
3. Riwayat Transaksi (filter, edit, soft delete, dan pemulihan)
"""

from __future__ import annotations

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
            "Periode sudah dikonfirmasi. Buka kembali di Analitik & Reward untuk mengubah transaksi."
            if period_closed
            else "Siap menerima transaksi baru."
        ),
    )
]
st.markdown(
    appbar_html(
        f"Transaksi & Auto-Input — {format_month_year(year, month)}",
        "Catat cepat 1 baris, formulir manual, impor batch CSV mutasi, dan kelola riwayat transaksi.",
        pills=pills,
    ),
    unsafe_allow_html=True,
)

tab_input, tab_csv, tab_history = st.tabs(
    [
        "Quick-Input & Catat Manual",
        "Import Mutasi CSV",
        "Riwayat Transaksi",
    ]
)

# ==================================================================
# TAB 1: QUICK-INPUT & CATAT MANUAL
# ==================================================================
with tab_input:
    st.markdown('<div class="pfa-section-title">Smart Quick-Input (Bahasa Alami)</div>', unsafe_allow_html=True)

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
        "Catat transaksi dalam 1 baris",
        key="quick_input_text",
        placeholder='Contoh: "makan siang 35rb bca" atau "tf bca ke gopay 200rb admin 2500"',
        help="Ketik nominal (rb/k/jt), deskripsi, kategori/kata kunci, akun, kata 'reward', 'gaji', atau 'tf ... ke ...'.",
    )

    if str(raw_text).strip():
        parsed = parse_quick_input(
            raw_text,
            categories=categories,
            accounts=accounts,
            reference_date=ref_date,
        )
        kind_display = (
            "Pengeluaran ★ Reward"
            if parsed.kind == "expense" and parsed.is_reward
            else KIND_LABELS.get(parsed.kind, parsed.kind)
        )
        target_info = (
            f"{parsed.from_account_name or '?'} → {parsed.to_account_name or '?'}"
            if parsed.kind == "transfer"
            else f"{parsed.income_source or '-'} → {parsed.account_name or 'Belum dipilih'}"
            if parsed.kind == "income"
            else f"{parsed.category_name or '-'} • {parsed.account_name or 'Tanpa akun'}"
        )
        st.markdown(
            stat_strip_html(
                [
                    ("Jenis Terdeteksi", kind_display, f"Keyakinan: {parsed.confidence.title()}", "teal"),
                    (
                        "Nominal",
                        format_rupiah(parsed.amount) if parsed.amount else "Belum Terdeteksi",
                        (
                            f"Admin {format_rupiah(parsed.fee_amount)}"
                            if parsed.kind == "transfer" and parsed.fee_amount > 0
                            else "Integer rupiah eksak"
                        ),
                        "",
                    ),
                    ("Akun & Klasifikasi", target_info, format_indonesian_date(parsed.entry_date), ""),
                ]
            ),
            unsafe_allow_html=True,
        )
        for warn in parsed.warnings:
            st.markdown(note_html(warn, "warn"), unsafe_allow_html=True)

        with st.form("quick_input_confirm_form", border=True):
            st.markdown("**Pratinjau Editable (Konfirmasi & Simpan)**")
            q_kind = st.selectbox(
                "Jenis Pencatatan",
                options=["expense", "income", "transfer"],
                index=["expense", "income", "transfer"].index(parsed.kind),
                format_func=lambda k: KIND_LABELS[k],
            )
            f1, f2 = st.columns(2)
            with f1:
                q_date = st.date_input("Tanggal", value=parsed.entry_date)
            with f2:
                q_amount = st.text_input("Nominal (Rp, bilangan bulat)", value=str(parsed.amount or ""))

            if q_kind == "expense":
                e1, e2 = st.columns(2)
                with e1:
                    default_cat_idx = cat_names.index(parsed.category_name) if parsed.category_name in cat_names else 0
                    q_cat = st.selectbox("Kategori", options=cat_names or ["-"], index=default_cat_idx)
                with e2:
                    acc_choices = ["(Tanpa Akun)"] + acc_names
                    default_acc_idx = acc_choices.index(parsed.account_name) if parsed.account_name in acc_choices else 0
                    q_acc = st.selectbox("Akun Sumber Dana", options=acc_choices, index=default_acc_idx)
                q_desc = st.text_input(
                    "Deskripsi",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
                q_is_reward = st.checkbox(
                    "★ Pengeluaran Reward (is_reward)",
                    value=parsed.is_reward,
                    help="Dipisahkan dari core budget agar tidak merusak adherence, tetapi tetap masuk Total Cash Outflow.",
                )
            elif q_kind == "income":
                i1, i2 = st.columns(2)
                with i1:
                    src_options = list(DEFAULT_INCOME_SOURCES)
                    default_src_idx = src_options.index(parsed.income_source) if parsed.income_source in src_options else 0
                    q_source = st.selectbox("Sumber Pemasukan", options=src_options, index=default_src_idx)
                with i2:
                    if not acc_names:
                        st.markdown(note_html("Buat akun terlebih dahulu di menu Dompet & Saldo.", "warn"), unsafe_allow_html=True)
                        q_acc = None
                    else:
                        default_acc_idx = acc_names.index(parsed.account_name) if parsed.account_name in acc_names else 0
                        q_acc = st.selectbox("Akun Tujuan", options=acc_names, index=default_acc_idx)
                q_desc = st.text_input(
                    "Catatan Pemasukan",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
            else:
                tr1, tr2, tr3 = st.columns(3)
                if len(acc_names) < 2:
                    st.markdown(note_html("Minimal diperlukan 2 akun aktif untuk transfer.", "warn"), unsafe_allow_html=True)
                    q_from = None
                    q_to = None
                    q_fee = "0"
                else:
                    with tr1:
                        from_idx = acc_names.index(parsed.from_account_name) if parsed.from_account_name in acc_names else 0
                        q_from = st.selectbox("Akun Asal", options=acc_names, index=from_idx)
                    with tr2:
                        to_idx = (
                            acc_names.index(parsed.to_account_name)
                            if parsed.to_account_name in acc_names
                            else min(1, len(acc_names) - 1)
                        )
                        q_to = st.selectbox("Akun Tujuan", options=acc_names, index=to_idx)
                    with tr3:
                        q_fee = st.text_input(
                            "Biaya Admin (Rp)",
                            value=str(parsed.fee_amount),
                            help="Pokok transfer bukan pengeluaran; hanya biaya admin (> Rp0) yang dicatat sebagai expense.",
                        )
                q_desc = st.text_input(
                    "Catatan Transfer",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )

            if st.form_submit_button("Konfirmasi & Simpan", type="primary"):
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
                        queue_toast(f"Pengeluaran #{saved.id} ({format_rupiah(saved.amount)}) tersimpan.")
                    elif q_kind == "income":
                        if not q_acc:
                            raise ValidationError("Akun tujuan pemasukan wajib dipilih.")
                        saved_inc = service.record_income(
                            account_id=acc_name_to_id[q_acc],
                            entry_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            source=q_source,
                            notes=q_desc,
                        )
                        queue_toast(
                            f"Pemasukan #{saved_inc.id} ({format_rupiah(saved_inc.amount)}) ke {saved_inc.account_name} tersimpan."
                        )
                    else:
                        if not q_from or not q_to:
                            raise ValidationError("Akun asal dan tujuan transfer wajib dipilih.")
                        saved_tr = service.record_transfer(
                            from_account_id=acc_name_to_id[q_from],
                            to_account_id=acc_name_to_id[q_to],
                            transfer_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            fee_amount=q_fee or 0,  # type: ignore[arg-type]
                            notes=q_desc,
                        )
                        queue_toast(
                            f"Transfer #{saved_tr.id} ({format_rupiah(saved_tr.amount)}) {saved_tr.from_account_name} → {saved_tr.to_account_name} tersimpan."
                        )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan: {exc}")

    st.divider()
    st.markdown('<div class="pfa-section-title">Catat Pengeluaran Manual</div>', unsafe_allow_html=True)
    if period_closed:
        st.markdown(
            note_html(
                f"Periode {format_month_year(year, month)} berstatus Tertutup. Pencatatan baru ditolak hingga dibuka kembali di Analitik & Reward.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    if not cat_names:
        st.markdown(note_html("Belum ada kategori aktif. Tambahkan kategori di menu Pengaturan.", "warn"), unsafe_allow_html=True)
    else:
        acc_label_map = {
            f"{a.name} ({format_rupiah(a.current_balance)})": int(a.id)
            for a in accounts
            if a.id is not None
        }
        with st.form("manual_expense_form", clear_on_submit=True, border=True):
            m1, m2, m3 = st.columns([1.0, 1.1, 1.2])
            with m1:
                tx_date = st.date_input("Tanggal", value=default_tx_date)
            with m2:
                amount_text = st.text_input(
                    "Nominal (Rp)",
                    placeholder="Contoh: 45000",
                    help="Bilangan bulat rupiah tanpa desimal (float ditolak).",
                )
            with m3:
                selected_cat = st.selectbox("Kategori", options=["-- Pilih Kategori --"] + cat_names)

            m4, m5 = st.columns([1.1, 1.5])
            with m4:
                selected_acc = st.selectbox(
                    "Akun Sumber Dana",
                    options=["(Tanpa Akun)"] + list(acc_label_map.keys()),
                    help="Jika dipilih, saldo akun langsung berkurang otomatis.",
                )
            with m5:
                description = st.text_input(
                    "Deskripsi",
                    max_chars=VALIDATION_LIMITS.max_description_length,
                    placeholder="Contoh: Makan siang kantin",
                )

            fl1, fl2, fl3 = st.columns([1.2, 1.2, 1.0], vertical_alignment="center")
            with fl1:
                is_reward = st.checkbox(
                    "★ Pengeluaran Reward",
                    value=False,
                    help="Terpisah dari core budget, tetap tercatat di Total Cash Outflow.",
                )
            with fl2:
                is_complete = st.checkbox(
                    "Data transaksi lengkap",
                    value=True,
                    help="Nonaktifkan hanya jika catatan belum final (mengunci reward sampai dilengkapi).",
                )
            with fl3:
                manual_submit = st.form_submit_button("Simpan Pengeluaran", type="primary", width="stretch")

            if manual_submit:
                try:
                    if selected_cat == "-- Pilih Kategori --":
                        raise ValidationError("Kategori pengeluaran wajib dipilih.")
                    if not amount_text.strip():
                        raise ValidationError("Nominal pengeluaran wajib diisi dan lebih besar dari Rp0.")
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
                    queue_toast(
                        f"Pengeluaran #{saved_tx.id} sebesar {format_rupiah(saved_tx.amount)} [{selected_cat}] tersimpan."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan transaksi: {exc}")

# ==================================================================
# TAB 2: IMPORT MUTASI CSV (3 LANGKAH VISUAL)
# ==================================================================
with tab_csv:
    sample_csv = generate_sample_statement_csv(ref_date)

    # Tentukan progres langkah visual saat ini
    u1, u2 = st.columns([2.2, 1.0], vertical_alignment="bottom")
    with u1:
        acc_select_options = ["(Tanpa Akun — pengeluaran saja)"] + [
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})"
            for a in accounts
        ]
        acc_label_to_id = {
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})": int(a.id)
            for a in accounts
            if a.id is not None
        }
        selected_import_acc = st.selectbox(
            "Akun Target Impor",
            options=acc_select_options,
            index=1 if len(acc_select_options) > 1 else 0,
            help="Menghubungkan saldo akun serta kunci deduplikasi `idempotency_hash` per akun.",
        )
    with u2:
        st.download_button(
            label="Unduh Contoh CSV",
            data=sample_csv.encode("utf-8"),
            file_name="contoh_mutasi_dummy.csv",
            mime="text/csv",
            width="stretch",
        )

    up1, up2 = st.columns([2.2, 1.0], vertical_alignment="center")
    with up1:
        uploaded_file = st.file_uploader(
            "Unggah File CSV Mutasi Bank / E-Wallet",
            type=["csv"],
            help="Mendukung format Amount+Tipe maupun Debit/Kredit terpisah. Diproses lokal di memori.",
        )
    with up2:
        use_sample = st.checkbox(
            "Uji dengan CSV sintetis",
            value=False,
            help="Menjalankan alur Dry-Run & Commit langsung dengan file mutasi dummy.",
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
                "Dry-Run Preview & Auto-Kategorisasi",
                "Commit Aman Tanpa Duplikat",
            ],
            active_index=active_step,
        ),
        unsafe_allow_html=True,
    )

    if csv_payload is not None:
        target_account_id = acc_label_to_id.get(selected_import_acc)
        initial_preview = preview_csv_import(csv_payload, service=service, account_id=target_account_id)

        if not initial_preview.headers:
            st.error("File CSV kosong atau tidak memiliki header yang valid.")
        else:
            with st.expander("Sesuaikan Pemetaan Kolom CSV (Otomatis)", expanded=False):
                col_opts = ["(Tidak Dipetakan)"] + initial_preview.headers

                def _col_idx(name: str | None) -> int:
                    return col_opts.index(name) if name in col_opts else 0

                m1, m2, m3 = st.columns(3)
                with m1:
                    map_date = st.selectbox("Kolom Tanggal", options=col_opts, index=_col_idx(initial_preview.mapping.date_col))
                    map_desc = st.selectbox("Kolom Deskripsi", options=col_opts, index=_col_idx(initial_preview.mapping.description_col))
                with m2:
                    map_amount = st.selectbox("Kolom Nominal Tunggal", options=col_opts, index=_col_idx(initial_preview.mapping.amount_col))
                    map_type = st.selectbox("Kolom Tipe DB/CR", options=col_opts, index=_col_idx(initial_preview.mapping.type_col))
                with m3:
                    map_debit = st.selectbox("Kolom Debit / Keluar", options=col_opts, index=_col_idx(initial_preview.mapping.debit_col))
                    map_credit = st.selectbox("Kolom Kredit / Masuk", options=col_opts, index=_col_idx(initial_preview.mapping.credit_col))

                custom_mapping = CsvColumnMapping(
                    date_col=None if map_date == "(Tidak Dipetakan)" else map_date,
                    description_col=None if map_desc == "(Tidak Dipetakan)" else map_desc,
                    amount_col=None if map_amount == "(Tidak Dipetakan)" else map_amount,
                    type_col=None if map_type == "(Tidak Dipetakan)" else map_type,
                    debit_col=None if map_debit == "(Tidak Dipetakan)" else map_debit,
                    credit_col=None if map_credit == "(Tidak Dipetakan)" else map_credit,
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
                            "Dry-Run Preview & Auto-Kategorisasi",
                            "Commit Aman Tanpa Duplikat",
                        ],
                        active_index=2,
                    ),
                    unsafe_allow_html=True,
                )

            st.markdown(
                stat_strip_html(
                    [
                        (
                            "Siap Diimpor",
                            str(preview.ready_count),
                            f"Keluar {format_rupiah(preview.total_ready_expense)} • Masuk {format_rupiah(preview.total_ready_income)}",
                            "green" if preview.ready_count > 0 else "",
                        ),
                        ("Duplikat Dilewati", str(preview.duplicate_count), "Cegah via idempotency_hash", "amber" if preview.duplicate_count else ""),
                        ("Periode Tertutup", str(preview.closed_period_count), "Otomatis ditolak", "red" if preview.closed_period_count else ""),
                        ("Baris Error", str(preview.error_count), "Format tanggal/nominal invalid", "red" if preview.error_count else ""),
                    ]
                ),
                unsafe_allow_html=True,
            )

            status_display = {
                "ready": "Siap Impor",
                "duplicate": "Duplikat (Lewati)",
                "closed_period": "Periode Tertutup",
                "error": "Error Validasi",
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
                            else "Core"
                        ),
                        "Tanggal": r.entry_date.isoformat() if r.entry_date else "-",
                        "Nominal": format_rupiah(r.amount) if r.amount else "-",
                        "Kategori / Sumber": r.income_source if r.kind == "income" else (r.category_name or "-"),
                        "Deskripsi": r.description,
                        "Keterangan": r.message,
                    }
                    for r in preview.rows
                ]
            )
            st.dataframe(preview_df, width="stretch", hide_index=True)

            if preview.ready_count > 0:
                if st.button(f"Commit Impor ({preview.ready_count} Baris)", type="primary"):
                    commit_res = commit_csv_import(preview, service=service)
                    queue_toast(
                        f"Impor selesai: {commit_res.imported_expenses} pengeluaran & "
                        f"{commit_res.imported_incomes} pemasukan disimpan "
                        f"({commit_res.skipped_duplicates} duplikat dilewati)."
                    )
                    st.rerun()
            else:
                st.markdown(
                    note_html("Tidak ada baris baru berstatus Siap Impor (duplikat otomatis dilewati).", "info"),
                    unsafe_allow_html=True,
                )

# ==================================================================
# TAB 3: RIWAYAT TRANSAKSI
# ==================================================================
with tab_history:
    all_cat_map = {c.name: int(c.id) for c in all_categories if c.id is not None}

    f1, f2, f3 = st.columns([1.2, 1.1, 1.0], vertical_alignment="bottom")
    with f1:
        filter_cat = st.selectbox("Filter Kategori", options=["Semua Kategori"] + sorted(all_cat_map.keys()))
    with f2:
        filter_type = st.selectbox("Jenis Pengeluaran", options=["Semua", "Core Budget", "★ Reward"])
    with f3:
        include_deleted = st.checkbox("Tampilkan terhapus (soft-deleted)", value=False)

    all_txs = service.list_month_transactions(year, month, include_deleted=include_deleted)
    filtered_txs = [
        tx
        for tx in all_txs
        if (filter_cat == "Semua Kategori" or (tx.category_name or "Tanpa Kategori") == filter_cat)
        and (filter_type != "Core Budget" or not tx.is_reward)
        and (filter_type != "★ Reward" or tx.is_reward)
    ]

    active_filtered = [tx for tx in filtered_txs if tx.deleted_at is None]
    eligible_total = sum(tx.amount for tx in active_filtered if not tx.is_reward)
    reward_total = sum(tx.amount for tx in active_filtered if tx.is_reward)

    st.markdown(
        stat_strip_html(
            [
                ("Transaksi Aktif", str(len(active_filtered)), "Sesuai filter", ""),
                ("Core Budget Expense", format_rupiah(eligible_total), "Masuk budget & KPI", "teal"),
                ("Reward Expense ★", format_rupiah(reward_total), "Terpisah via is_reward", "amber"),
                ("Total Cash Outflow", format_rupiah(eligible_total + reward_total), "Core + Reward", ""),
            ]
        ),
        unsafe_allow_html=True,
    )

    if not filtered_txs:
        render_empty_state(
            "Tidak Ada Transaksi",
            "Belum ada transaksi yang sesuai filter pada periode ini.",
        )
    else:
        rows = [
            {
                "ID": tx.id,
                "Tanggal": tx.transaction_date.isoformat(),
                "Kategori": tx.category_name or "Tanpa Kategori",
                "Akun": tx.account_name or "-",
                "Nominal": format_rupiah(tx.amount),
                "Deskripsi": tx.description or "-",
                "Jenis": "★ Reward" if tx.is_reward else "Core",
                "Lengkap": "Ya" if tx.is_complete else "Belum",
                "Status": "Terhapus" if tx.deleted_at else "Aktif",
            }
            for tx in reversed(filtered_txs)
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

        st.markdown('<div class="pfa-section-title">Kelola Transaksi (Edit / Soft Delete / Pulihkan)</div>', unsafe_allow_html=True)
        if period_closed:
            st.markdown(
                note_html(
                    f"Periode {format_month_year(year, month)} tertutup — edit, hapus, dan pemulihan dikunci hingga periode dibuka kembali.",
                    "lock",
                ),
                unsafe_allow_html=True,
            )

        tx_map = {
            f"#{tx.id} • {format_indonesian_date(tx.transaction_date)} • {format_rupiah(tx.amount)} • {tx.category_name or 'Tanpa Kategori'} — {tx.description[:36]}"
            + (" [TERHAPUS]" if tx.deleted_at else ""): tx
            for tx in reversed(filtered_txs)
            if tx.id is not None
        }
        selected_label = st.selectbox("Pilih Transaksi", options=list(tx_map.keys()))
        selected_tx = tx_map[selected_label]

        if selected_tx.deleted_at is not None:
            if st.button(f"Pulihkan Transaksi #{selected_tx.id}", type="primary"):
                try:
                    assert selected_tx.id is not None
                    service.restore_transaction(selected_tx.id)
                    queue_toast(f"Transaksi #{selected_tx.id} dipulihkan.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal memulihkan transaksi: {exc}")
        else:
            acc_name_map_all = {a.name: int(a.id) for a in all_accounts if a.id is not None}
            acc_choices_all = ["(Tanpa Akun)"] + list(acc_name_map_all.keys())
            current_cat_idx = cat_names.index(selected_tx.category_name) if selected_tx.category_name in cat_names else 0
            current_acc_idx = (
                acc_choices_all.index(selected_tx.account_name)
                if selected_tx.account_name in acc_choices_all
                else 0
            )
            with st.form("edit_transaction_form", border=True):
                e1, e2, e3 = st.columns([1.0, 1.1, 1.2])
                with e1:
                    edit_date = st.date_input("Tanggal", value=selected_tx.transaction_date)
                with e2:
                    edit_amount = st.text_input("Nominal (Rp)", value=str(selected_tx.amount))
                with e3:
                    edit_cat = st.selectbox("Kategori", options=cat_names, index=current_cat_idx)

                ec1, ec2 = st.columns([1.1, 1.5])
                with ec1:
                    edit_acc = st.selectbox("Akun Sumber Dana", options=acc_choices_all, index=current_acc_idx)
                with ec2:
                    edit_desc = st.text_input(
                        "Deskripsi",
                        value=selected_tx.description,
                        max_chars=VALIDATION_LIMITS.max_description_length,
                    )

                ef1, ef2, ef3 = st.columns([1.2, 1.2, 1.0], vertical_alignment="center")
                with ef1:
                    edit_is_reward = st.checkbox("★ Pengeluaran Reward", value=selected_tx.is_reward)
                with ef2:
                    edit_is_complete = st.checkbox("Transaksi lengkap", value=selected_tx.is_complete)
                with ef3:
                    save_edit = st.form_submit_button("Simpan Perubahan", type="primary", width="stretch")

                if save_edit:
                    try:
                        assert selected_tx.id is not None
                        new_acc_id = None if edit_acc == "(Tanpa Akun)" else acc_name_map_all.get(edit_acc)
                        service.update_expense(
                            selected_tx.id,
                            transaction_date=edit_date if isinstance(edit_date, date) else selected_tx.transaction_date,
                            amount=edit_amount,  # type: ignore[arg-type]
                            category_id=cat_name_to_id[edit_cat],
                            description=edit_desc,
                            is_reward=bool(edit_is_reward),
                            is_complete=bool(edit_is_complete),
                            account_id=new_acc_id,
                        )
                        queue_toast(f"Transaksi #{selected_tx.id} diperbarui dan rollover dihitung ulang.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Gagal memperbarui transaksi: {exc}")

            if st.button(f"Hapus Lembut (Soft Delete) #{selected_tx.id}", type="secondary"):
                try:
                    assert selected_tx.id is not None
                    service.soft_delete_transaction(selected_tx.id)
                    queue_toast(f"Transaksi #{selected_tx.id} dihapus lembut.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menghapus transaksi: {exc}")
