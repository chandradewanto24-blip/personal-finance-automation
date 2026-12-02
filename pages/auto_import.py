"""Halaman Auto-Input & Import — Smart Quick-Input Bahasa Alami & Batch Auto-Import CSV."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from components.metrics import render_metric_card, render_page_header
from components.sidebar import get_active_context
from config.settings import ACCOUNT_TYPE_LABELS, DEFAULT_INCOME_SOURCES, VALIDATION_LIMITS
from models.validators import ValidationError
from services.smart_parser import parse_quick_input
from services.statement_importer import (
    CsvColumnMapping,
    commit_csv_import,
    detect_csv_columns,
    generate_sample_statement_csv,
    preview_csv_import,
)
from utils.formatting import format_indonesian_date, format_month_year, format_rupiah

service, year, month, ref_date = get_active_context()
categories = service.list_categories(active_only=True)
accounts = service.list_accounts(active_only=True)

render_page_header(
    f"Auto-Input & Batch Import — {format_month_year(year, month)}",
    "Catat transaksi dalam 1 baris kalimat singkat atau impor batch mutasi CSV bank/e-wallet lengkap dengan auto-kategorisasi, deteksi duplikat, dan dry-run preview.",
)

if "auto_import_feedback" in st.session_state:
    kind, message = st.session_state.pop("auto_import_feedback")
    if kind == "success":
        st.success(message)
    else:
        st.warning(message)

tab_quick, tab_csv = st.tabs(
    [
        "Smart Quick-Input (1 Baris)",
        "Batch Auto-Import CSV Mutasi",
    ]
)

cat_name_to_id = {c.name: int(c.id) for c in categories if c.id is not None}
cat_names = list(cat_name_to_id.keys())
acc_name_to_id = {a.name: int(a.id) for a in accounts if a.id is not None}
acc_names = list(acc_name_to_id.keys())

# ==================================================================
# TAB 1: SMART QUICK-INPUT
# ==================================================================
with tab_quick:
    st.subheader("Smart Quick-Input (Parser Bahasa Alami Indonesia)")
    st.caption(
        "Ketik transaksi singkat seperti: `makan siang 35rb bca`, `kopi 45k reward gopay`, "
        "`gaji bulanan 8.5jt mandiri`, atau `tf bca ke gopay 200rb admin 2500`. "
        "Anda selalu dapat meninjau dan mengedit hasil parsing sebelum menekan Simpan."
    )

    ex_cols = st.columns(4)
    sample_prompts = [
        ("Contoh Pengeluaran", "makan siang 35rb bca"),
        ("Contoh Reward", "kopi 45k reward gopay"),
        ("Contoh Pemasukan", "gaji bulanan 8.5jt mandiri"),
        ("Contoh Transfer + Admin", "tf bca ke gopay 200rb admin 2500"),
    ]
    for col, (btn_label, sample_text) in zip(ex_cols, sample_prompts):
        with col:
            if st.button(btn_label, width="stretch"):
                st.session_state["quick_input_text"] = sample_text

    raw_text = st.text_input(
        "Ketik Catatan Transaksi Singkat",
        key="quick_input_text",
        placeholder="Contoh: makan siang 35rb bca",
    )

    if raw_text.strip():
        parsed = parse_quick_input(
            raw_text,
            categories=categories,
            accounts=accounts,
            reference_date=ref_date,
        )

        kind_labels = {
            "expense": "Pengeluaran Reward" if parsed.is_reward else "Pengeluaran Reguler",
            "income": "Pemasukan (Income)",
            "transfer": "Transfer Antar-Akun",
        }
        p1, p2, p3 = st.columns(3)
        with p1:
            render_metric_card(
                "Jenis Terdeteksi",
                kind_labels.get(parsed.kind, parsed.kind),
                f"Tanggal: {format_indonesian_date(parsed.entry_date)}",
                status_label=f"Keyakinan: {parsed.confidence.title()}",
                status_tone="green" if parsed.confidence == "tinggi" else "yellow",
            )
        with p2:
            render_metric_card(
                "Nominal Terdeteksi",
                format_rupiah(parsed.amount) if parsed.amount else "Belum Terdeteksi",
                (
                    f"Biaya admin: {format_rupiah(parsed.fee_amount)}"
                    if parsed.kind == "transfer" and parsed.fee_amount > 0
                    else "Integer rupiah eksak"
                ),
            )
        with p3:
            target_info = (
                f"{parsed.from_account_name or '?'} → {parsed.to_account_name or '?'}"
                if parsed.kind == "transfer"
                else f"Akun: {parsed.account_name or 'Belum dipilih'}"
            )
            sub_info = (
                f"Sumber: {parsed.income_source}"
                if parsed.kind == "income"
                else f"Kategori: {parsed.category_name or '-'}"
                if parsed.kind == "expense"
                else "Pokok transfer tidak dihitung sebagai core expense"
            )
            render_metric_card("Akun & Klasifikasi", target_info, sub_info)

        for warn in parsed.warnings:
            st.warning(warn)

        st.markdown("#### Pratinjau & Edit Sebelum Simpan (1-Klik)")
        with st.form("quick_input_confirm_form"):
            q_kind = st.selectbox(
                "Jenis Pencatatan",
                options=["expense", "income", "transfer"],
                index=["expense", "income", "transfer"].index(parsed.kind),
                format_func=lambda k: {
                    "expense": "Pengeluaran",
                    "income": "Pemasukan (Income)",
                    "transfer": "Transfer Antar-Akun",
                }[k],
            )
            f1, f2 = st.columns(2)
            with f1:
                q_date = st.date_input("Tanggal", value=parsed.entry_date)
            with f2:
                q_amount = st.text_input(
                    "Nominal (Rp, bilangan bulat)",
                    value=str(parsed.amount or ""),
                )

            if q_kind == "expense":
                e1, e2 = st.columns(2)
                with e1:
                    default_cat_idx = (
                        cat_names.index(parsed.category_name)
                        if parsed.category_name in cat_names
                        else 0
                    )
                    q_cat = st.selectbox("Kategori Pengeluaran", options=cat_names, index=default_cat_idx)
                with e2:
                    acc_choices = ["(Tanpa Akun)"] + acc_names
                    default_acc_idx = (
                        acc_choices.index(parsed.account_name)
                        if parsed.account_name in acc_choices
                        else 0
                    )
                    q_acc = st.selectbox("Akun Sumber Dana", options=acc_choices, index=default_acc_idx)
                q_desc = st.text_input(
                    "Deskripsi",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
                q_is_reward = st.checkbox("Pengeluaran Reward (is_reward)", value=parsed.is_reward)
            elif q_kind == "income":
                i1, i2 = st.columns(2)
                with i1:
                    src_options = list(DEFAULT_INCOME_SOURCES)
                    default_src_idx = (
                        src_options.index(parsed.income_source)
                        if parsed.income_source in src_options
                        else 0
                    )
                    q_source = st.selectbox("Sumber Pemasukan", options=src_options, index=default_src_idx)
                with i2:
                    if not acc_names:
                        st.error("Belum ada akun aktif. Buat akun terlebih dahulu di menu Akun & Saldo.")
                        q_acc = None
                    else:
                        default_acc_idx = (
                            acc_names.index(parsed.account_name)
                            if parsed.account_name in acc_names
                            else 0
                        )
                        q_acc = st.selectbox("Akun Tujuan Pemasukan", options=acc_names, index=default_acc_idx)
                q_desc = st.text_input(
                    "Catatan Pemasukan",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )
            else:
                tr1, tr2, tr3 = st.columns(3)
                if len(acc_names) < 2:
                    st.error("Diperlukan minimal 2 akun aktif untuk transfer.")
                    q_from = None
                    q_to = None
                    q_fee = "0"
                else:
                    with tr1:
                        from_idx = (
                            acc_names.index(parsed.from_account_name)
                            if parsed.from_account_name in acc_names
                            else 0
                        )
                        q_from = st.selectbox("Akun Asal", options=acc_names, index=from_idx)
                    with tr2:
                        to_idx = (
                            acc_names.index(parsed.to_account_name)
                            if parsed.to_account_name in acc_names
                            else min(1, len(acc_names) - 1)
                        )
                        q_to = st.selectbox("Akun Tujuan", options=acc_names, index=to_idx)
                    with tr3:
                        q_fee = st.text_input("Biaya Admin (Rp)", value=str(parsed.fee_amount))
                q_desc = st.text_input(
                    "Catatan Transfer",
                    value=parsed.description,
                    max_chars=VALIDATION_LIMITS.max_description_length,
                )

            save_quick = st.form_submit_button("Konfirmasi & Simpan Transaksi", type="primary")
            if save_quick:
                try:
                    tx_dt = q_date if isinstance(q_date, date) else ref_date
                    if q_kind == "expense":
                        acc_id_val = (
                            None if q_acc == "(Tanpa Akun)" else acc_name_to_id.get(q_acc)
                        )
                        saved = service.record_expense(
                            transaction_date=tx_dt,
                            amount=q_amount,  # type: ignore[arg-type]
                            category_id=cat_name_to_id[q_cat],
                            description=q_desc,
                            is_reward=bool(q_is_reward),
                            is_complete=True,
                            account_id=acc_id_val,
                        )
                        st.session_state["auto_import_feedback"] = (
                            "success",
                            f"Pengeluaran #{saved.id} sebesar {format_rupiah(saved.amount)} "
                            f"({saved.category_name}) berhasil disimpan.",
                        )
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
                        st.session_state["auto_import_feedback"] = (
                            "success",
                            f"Pemasukan #{saved_inc.id} sebesar {format_rupiah(saved_inc.amount)} "
                            f"ke {saved_inc.account_name} berhasil disimpan.",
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
                        st.session_state["auto_import_feedback"] = (
                            "success",
                            f"Transfer #{saved_tr.id} sebesar {format_rupiah(saved_tr.amount)} "
                            f"({saved_tr.from_account_name} → {saved_tr.to_account_name}, "
                            f"biaya admin {format_rupiah(saved_tr.fee_amount)}) berhasil disimpan.",
                        )
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Gagal menyimpan: {exc}")

# ==================================================================
# TAB 2: BATCH AUTO-IMPORT CSV MUTASI
# ==================================================================
with tab_csv:
    st.subheader("Batch Auto-Import Mutasi Bank / E-Wallet (CSV)")
    st.caption(
        "Unggah file CSV mutasi (mendukung kolom fleksibel: Amount + Tipe atau Debit & Kredit terpisah). "
        "Sistem menjalankan **Dry-Run Preview** dengan auto-kategorisasi dan deteksi duplikat (`idempotency_hash`) "
        "sebelum ada data yang ditulis ke database."
    )

    sample_csv = generate_sample_statement_csv(ref_date)
    st.download_button(
        label="Unduh Contoh CSV Mutasi Sintetis (Dummy)",
        data=sample_csv.encode("utf-8"),
        file_name="contoh_mutasi_dummy.csv",
        mime="text/csv",
    )

    uploaded_file = st.file_uploader(
        "Pilih File CSV Mutasi Bank / E-Wallet",
        type=["csv"],
        help="File diproses di memori lokal dan tidak pernah di-commit ke repository.",
    )

    use_sample = st.checkbox(
        "Atau uji langsung menggunakan contoh CSV sintetis (tanpa unggah file)",
        value=False,
    )

    csv_payload: str | bytes | None = None
    if uploaded_file is not None:
        csv_payload = uploaded_file.getvalue()
    elif use_sample:
        csv_payload = sample_csv

    if csv_payload is not None:
        # Pilih akun target impor
        acc_select_options = ["(Tanpa Akun — hanya untuk pengeluaran)"] + [
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})"
            for a in accounts
        ]
        acc_label_to_id = {
            f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})": int(a.id)
            for a in accounts
            if a.id is not None
        }
        default_acc_idx = 1 if len(acc_select_options) > 1 else 0
        selected_import_acc = st.selectbox(
            "Akun Target Impor (untuk menghubungkan saldo & deduplikasi per akun)",
            options=acc_select_options,
            index=default_acc_idx,
        )
        target_account_id = acc_label_to_id.get(selected_import_acc)

        # Deteksi awal header & pemetaan kolom otomatis
        initial_preview = preview_csv_import(
            csv_payload,
            service=service,
            account_id=target_account_id,
        )

        if not initial_preview.headers:
            st.error("File CSV kosong atau tidak memiliki baris header yang valid.")
        else:
            with st.expander("Pemetaan Kolom CSV (Otomatis — dapat disesuaikan)", expanded=False):
                col_opts = ["(Tidak Dipetakan)"] + initial_preview.headers

                def _idx(col_name: str | None) -> int:
                    return col_opts.index(col_name) if col_name in col_opts else 0

                m1, m2, m3 = st.columns(3)
                with m1:
                    map_date = st.selectbox("Kolom Tanggal", options=col_opts, index=_idx(initial_preview.mapping.date_col))
                    map_desc = st.selectbox("Kolom Deskripsi", options=col_opts, index=_idx(initial_preview.mapping.description_col))
                with m2:
                    map_amount = st.selectbox("Kolom Nominal Tunggal (opsional)", options=col_opts, index=_idx(initial_preview.mapping.amount_col))
                    map_type = st.selectbox("Kolom Tipe DB/CR (opsional)", options=col_opts, index=_idx(initial_preview.mapping.type_col))
                with m3:
                    map_debit = st.selectbox("Kolom Debit / Keluar (opsional)", options=col_opts, index=_idx(initial_preview.mapping.debit_col))
                    map_credit = st.selectbox("Kolom Kredit / Masuk (opsional)", options=col_opts, index=_idx(initial_preview.mapping.credit_col))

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

            s1, s2, s3, s4 = st.columns(4)
            with s1:
                render_metric_card(
                    "Siap Diimpor",
                    str(preview.ready_count),
                    f"Keluar {format_rupiah(preview.total_ready_expense)} | Masuk {format_rupiah(preview.total_ready_income)}",
                    status_label="Dry-Run Siap" if preview.ready_count > 0 else "Tidak Ada Baru",
                    status_tone="green" if preview.ready_count > 0 else "neutral",
                )
            with s2:
                render_metric_card(
                    "Duplikat Dilewati",
                    str(preview.duplicate_count),
                    "Terdeteksi via idempotency_hash",
                    status_label="Aman dari Duplikasi",
                    status_tone="yellow" if preview.duplicate_count > 0 else "neutral",
                )
            with s3:
                render_metric_card(
                    "Periode Tertutup",
                    str(preview.closed_period_count),
                    "Ditolak karena periode sudah dikonfirmasi",
                    status_tone="red" if preview.closed_period_count > 0 else "neutral",
                )
            with s4:
                render_metric_card(
                    "Baris Error / Invalid",
                    str(preview.error_count),
                    "Tanggal atau nominal tidak valid",
                    status_tone="red" if preview.error_count > 0 else "neutral",
                )

            st.subheader("Tabel Dry-Run Preview (Belum Disimpan ke Database)")
            status_display = {
                "ready": "Siap Impor",
                "duplicate": "Duplikat (Lewati)",
                "closed_period": "Periode Tertutup (Ditolak)",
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
                            else "Pengeluaran Reward"
                            if r.is_reward
                            else "Pengeluaran Core"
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
                if st.button(
                    f"Commit Impor ({preview.ready_count} Baris Siap Impor)",
                    type="primary",
                ):
                    commit_res = commit_csv_import(preview, service=service)
                    st.session_state["auto_import_feedback"] = (
                        "success",
                        f"Impor batch selesai: {commit_res.imported_expenses} pengeluaran dan "
                        f"{commit_res.imported_incomes} pemasukan berhasil disimpan "
                        f"(dilewati: {commit_res.skipped_duplicates} duplikat, "
                        f"{commit_res.skipped_closed_period} periode tertutup, {commit_res.skipped_errors} error).",
                    )
                    st.rerun()
            else:
                st.info(
                    "Tidak ada baris baru berstatus **Siap Impor**. "
                    "Jika file ini pernah diimpor sebelumnya, sistem otomatis mencegah duplikasi."
                )
