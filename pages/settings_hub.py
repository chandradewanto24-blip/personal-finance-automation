"""Halaman 5: Pengaturan.

Berisi 3 tab konfigurasi utama:
1. Target Budget (atur, ubah, dan hapus target bulanan serta batas tambahan harian).
2. Kategori (tambah, ubah nama/status, dan hapus kategori pengeluaran).
3. Data & Reset (tombol "Mulai dari 0" permanen dan tombol "Isi Data Contoh").
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from components.quick_input import flush_toast, queue_toast
from components.sidebar import PERIOD_SELECT_KEY, get_active_context, get_backend_label
from config.settings import (
    VALIDATION_LIMITS,
    get_database_backend,
    get_database_path,
    get_database_url,
    is_safe_dummy_db_path,
)
from database.bootstrap import load_demo_sandbox, reset_to_clean_zero
from models.validators import ValidationError
from utils.date_utils import INDONESIAN_MONTHS, get_days_in_month
from utils.formatting import format_month_year, format_rupiah
from utils.period_selection import resolve_default_active_period
from utils.ui_theme import appbar_html, badge_html, note_html

flush_toast()
service, year, month, ref_date = get_active_context()
period, is_saved = service.get_or_default_budget_period(year, month)
days_in_month = get_days_in_month(year, month)
db_backend = get_database_backend()
db_path = get_database_path()
is_safe_dummy = is_safe_dummy_db_path(db_path)
sandbox_mode = service.get_sandbox_mode()

st.markdown(
    appbar_html(
        f"Pengaturan ({format_month_year(year, month)})",
        "Atur target budget bulanan, kelola kategori, atau mulai ulang data dari 0.",
        pills=[
            badge_html(get_backend_label(), "teal" if db_backend == "postgres" else "neutral", icon=False),
            badge_html(
                "Periode Tertutup" if period.period_closed else "Tersimpan" if is_saved else "Belum Diatur",
                "neutral" if period.period_closed else "green" if is_saved else "yellow",
            ),
        ],
    ),
    unsafe_allow_html=True,
)

tab_budget, tab_categories, tab_data = st.tabs(
    [
        "Target Budget",
        "Kategori",
        "Data & Reset",
    ]
)

# ==================================================================
# TAB 1: TARGET BUDGET (EDIT & HAPUS PENUH)
# ==================================================================
with tab_budget:
    if period.period_closed:
        st.markdown(
            note_html(
                f"Bulan {format_month_year(year, month)} sudah ditutup. "
                "Buka lagi periodenya di Analitik & Reward jika ingin mengubah atau menghapus target.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    with st.form("budget_period_form", border=True):
        st.markdown(f"**Target Budget {format_month_year(year, month)}**")
        c1, c2 = st.columns(2)
        with c1:
            monthly_budget = st.number_input(
                "Target Budget Bulanan (Rp)",
                min_value=0,
                value=int(period.monthly_budget),
                step=100_000,
                format="%d",
                help="Total batas pengeluaran bulanan dalam rupiah bulat.",
            )
        with c2:
            default_daily_budget = st.number_input(
                "Budget Dasar Harian (Rp)",
                min_value=0,
                value=int(period.default_daily_budget),
                step=10_000,
                format="%d",
                help=f"Jatah standar tiap hari sebelum sisa kemarin ({days_in_month} hari di bulan ini).",
            )

        implied_monthly = int(default_daily_budget) * days_in_month
        cap_note = (
            f" | Batas bulanan otomatis menjaga jatah harian agar total tidak melewati {format_rupiah(int(monthly_budget))}."
            if implied_monthly > int(monthly_budget) > 0
            else ""
        )
        st.caption(f"Hitungan {days_in_month} hari x budget harian = {format_rupiah(implied_monthly)}{cap_note}")

        st.markdown("**Pembagian Sisa Budget Akhir Bulan (Total Harus 100%)**")
        p1, p2, p3, p4 = st.columns(4)
        with p1:
            savings_pct = st.number_input("Tabungan (%)", min_value=0, max_value=100, value=int(period.savings_percentage), step=5, format="%d")
        with p2:
            reward_pct = st.number_input("Reward (%)", min_value=0, max_value=100, value=int(period.reward_percentage), step=5, format="%d")
        with p3:
            buffer_pct = st.number_input("Cadangan (%)", min_value=0, max_value=100, value=int(period.next_month_buffer_percentage), step=5, format="%d")
        with p4:
            maximum_reward = st.number_input(
                "Batas Maks Reward (Rp)",
                min_value=0,
                value=int(period.maximum_reward),
                step=10_000,
                format="%d",
                help="Batas atas reward per bulan; kelebihannya otomatis masuk Tabungan.",
            )

        st.markdown("**Batas Tambahan Harian (Kontrol Sisa Kemarin)**")
        g1, g2, g3 = st.columns(3)
        with g1:
            rollover_release_pct = st.number_input(
                "Sisa Kemarin yang Dilepas (%)",
                min_value=0,
                max_value=100,
                value=int(period.rollover_release_percentage),
                step=10,
                format="%d",
                help="Membatasi berapa persen sisa hemat kemarin yang boleh dipakai hari ini. Minus tetap penuh 100%.",
            )
        with g2:
            max_rollover_cap = st.number_input(
                "Maks Tambahan Harian (Rp, 0 = Bebas)",
                min_value=0,
                value=int(period.max_daily_rollover_cap or 0),
                step=25_000,
                format="%d",
                help="Batas nominal tambahan dari sisa kemarin dalam satu hari.",
            )
        with g3:
            protected_savings_buf = st.number_input(
                "Tabungan yang Dikunci (Rp)",
                min_value=0,
                value=int(period.protected_savings_buffer),
                step=50_000,
                format="%d",
                help="Nominal tabungan yang disimpan aman dan tidak ikut masuk jatah belanja harian.",
            )

        if st.form_submit_button("Simpan Target Budget", type="primary"):
            try:
                saved = service.save_budget_period(
                    year=year,
                    month=month,
                    monthly_budget=int(monthly_budget),
                    default_daily_budget=int(default_daily_budget),
                    savings_percentage=int(savings_pct),
                    reward_percentage=int(reward_pct),
                    next_month_buffer_percentage=int(buffer_pct),
                    maximum_reward=int(maximum_reward),
                    rollover_release_percentage=int(rollover_release_pct),
                    max_daily_rollover_cap=int(max_rollover_cap) if int(max_rollover_cap) > 0 else None,
                    protected_savings_buffer=int(protected_savings_buf),
                )
                st.session_state[PERIOD_SELECT_KEY] = (saved.year, saved.month)
                queue_toast(
                    f"Target {format_month_year(saved.year, saved.month)} tersimpan "
                    f"({format_rupiah(saved.monthly_budget)}/bulan)."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Belum bisa disimpan: {exc}")

    # Hapus target budget periode aktif (selama belum ditutup)
    if is_saved:
        del_col1, del_col2 = st.columns([2.5, 1.0], vertical_alignment="center")
        with del_col1:
            st.caption(
                f"Target {format_month_year(year, month)} bisa dihapus kapan saja selama periodenya belum ditutup."
            )
        with del_col2:
            if st.button(
                f"Hapus Target {format_month_year(year, month)}",
                key=f"del_period_{year}_{month:02d}",
                type="secondary",
                disabled=period.period_closed,
                width="stretch",
            ):
                try:
                    service.delete_budget_period(year, month)
                    remaining = service.list_budget_periods()
                    ny, nm = resolve_default_active_period(remaining, date.today())
                    st.session_state["active_year"] = ny
                    st.session_state["active_month"] = nm
                    st.session_state[PERIOD_SELECT_KEY] = (ny, nm)
                    queue_toast(f"Target budget {format_month_year(year, month)} berhasil dihapus.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))

    with st.expander("Buat atau Buka Target Bulan Lain", expanded=False):
        today = date.today()
        ny1, ny2, ny3 = st.columns([1.0, 1.3, 1.0], vertical_alignment="bottom")
        with ny1:
            target_year = st.number_input("Tahun", min_value=2020, max_value=2100, value=max(year, today.year), step=1, format="%d")
        with ny2:
            target_month = st.selectbox(
                "Bulan",
                options=list(range(1, 13)),
                index=month - 1,
                format_func=lambda m: INDONESIAN_MONTHS[m],
            )
        with ny3:
            if st.button("Buka Bulan Ini", width="stretch"):
                st.session_state["active_year"] = int(target_year)
                st.session_state["active_month"] = int(target_month)
                st.session_state[PERIOD_SELECT_KEY] = (int(target_year), int(target_month))
                st.rerun()

    st.markdown('<div class="pfa-section-title">Daftar Target Budget Tersimpan</div>', unsafe_allow_html=True)
    all_periods = service.list_budget_periods()
    if all_periods:
        df_periods = pd.DataFrame(
            [
                {
                    "Bulan": format_month_year(p.year, p.month),
                    "Status": "Tertutup" if p.period_closed else "Terbuka",
                    "Target Bulanan": format_rupiah(p.monthly_budget),
                    "Budget Harian": format_rupiah(p.default_daily_budget),
                    "Sisa Dilepas": f"{p.rollover_release_percentage}%",
                    "Maks Tambahan": format_rupiah(p.max_daily_rollover_cap) if p.max_daily_rollover_cap else "Bebas",
                    "Tabungan Dikunci": format_rupiah(p.protected_savings_buffer),
                    "Porsi (Tab/Rew/Cad)": f"{p.savings_percentage}/{p.reward_percentage}/{p.next_month_buffer_percentage}%",
                }
                for p in all_periods
            ]
        )
        st.dataframe(df_periods, width="stretch", hide_index=True)
    else:
        st.caption("Belum ada target budget bulanan yang tersimpan.")

    with st.expander("Pengaturan Bawaan untuk Bulan Baru", expanded=False):
        settings_map = {s.key: s.value for s in service.list_settings()}
        with st.form("system_settings_form"):
            sc1, sc2 = st.columns(2)
            with sc1:
                def_monthly = st.number_input("Target Bulanan Bawaan (Rp)", min_value=1, value=int(settings_map.get("default_monthly_budget", "3000000")), step=100_000, format="%d")
                def_savings = st.number_input("Porsi Tabungan (%)", min_value=0, max_value=100, value=int(settings_map.get("default_savings_percentage", "80")), step=5, format="%d")
                def_buffer = st.number_input("Porsi Cadangan (%)", min_value=0, max_value=100, value=int(settings_map.get("default_next_month_buffer_percentage", "10")), step=5, format="%d")
            with sc2:
                def_daily = st.number_input("Budget Harian Bawaan (Rp)", min_value=1, value=int(settings_map.get("default_daily_budget", "100000")), step=10_000, format="%d")
                def_reward = st.number_input("Porsi Reward (%)", min_value=0, max_value=100, value=int(settings_map.get("default_reward_percentage", "10")), step=5, format="%d")
                def_max_reward = st.number_input("Batas Maks Reward (Rp)", min_value=0, value=int(settings_map.get("default_maximum_reward", "100000")), step=10_000, format="%d")

            min_adh = st.number_input("Minimal Konsistensi Harian untuk Reward (%)", min_value=0.0, max_value=100.0, value=float(settings_map.get("reward_min_adherence_pct", "80.0")), step=5.0)
            rg1, rg2, rg3 = st.columns(3)
            with rg1:
                def_rollover_pct = st.number_input("Sisa Kemarin Dilepas (%)", min_value=0, max_value=100, value=int(settings_map.get("default_rollover_release_percentage", "100")), step=10, format="%d")
            with rg2:
                def_rollover_cap = st.number_input("Maks Tambahan Harian (Rp)", min_value=0, value=int(settings_map.get("default_max_daily_rollover_cap", "0")), step=25_000, format="%d")
            with rg3:
                def_protected_buf = st.number_input("Tabungan Dikunci (Rp)", min_value=0, value=int(settings_map.get("default_protected_savings_buffer", "0")), step=50_000, format="%d")

            if st.form_submit_button("Simpan Pengaturan Bawaan", type="primary"):
                try:
                    service.update_system_defaults(
                        default_monthly_budget=int(def_monthly),
                        default_daily_budget=int(def_daily),
                        default_savings_percentage=int(def_savings),
                        default_reward_percentage=int(def_reward),
                        default_next_month_buffer_percentage=int(def_buffer),
                        default_maximum_reward=int(def_max_reward),
                        reward_min_adherence_pct=float(min_adh),
                        default_rollover_release_percentage=int(def_rollover_pct),
                        default_max_daily_rollover_cap=int(def_rollover_cap),
                        default_protected_savings_buffer=int(def_protected_buf),
                    )
                    queue_toast("Pengaturan bawaan berhasil diperbarui.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Belum bisa disimpan: {exc}")

# ==================================================================
# TAB 2: KATEGORI (TAMBAH, EDIT, & HAPUS PENUH)
# ==================================================================
with tab_categories:
    all_categories = service.list_categories(active_only=False)

    st.markdown('<div class="pfa-section-title">Daftar Kategori Pengeluaran</div>', unsafe_allow_html=True)
    if all_categories:
        cat_df = pd.DataFrame(
            [
                {
                    "ID": c.id,
                    "Nama Kategori": c.name,
                    "Status": "Aktif" if c.is_active else "Nonaktif",
                }
                for c in all_categories
            ]
        )
        st.dataframe(cat_df, width="stretch", hide_index=True)

    col_add, col_edit = st.columns(2, gap="large")
    with col_add:
        st.markdown('<div class="pfa-section-title">Tambah Kategori Baru</div>', unsafe_allow_html=True)
        with st.form("add_category_form", clear_on_submit=True, border=True):
            new_cat_name = st.text_input(
                "Nama Kategori",
                max_chars=VALIDATION_LIMITS.max_category_name_length,
                placeholder="Contoh: Olahraga, Kopi & Jajan",
            )
            if st.form_submit_button("Tambah Kategori", type="primary", width="stretch"):
                try:
                    created = service.create_category(new_cat_name)
                    queue_toast(f"Kategori '{created.name}' ditambahkan.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))

    with col_edit:
        st.markdown('<div class="pfa-section-title">Ubah atau Hapus Kategori</div>', unsafe_allow_html=True)
        if not all_categories:
            st.caption("Belum ada kategori untuk diubah.")
        else:
            cat_edit_map = {
                f"{c.name}" + (" [Nonaktif]" if not c.is_active else ""): c
                for c in all_categories
                if c.id is not None
            }
            chosen_cat_label = st.selectbox("Pilih Kategori", options=list(cat_edit_map.keys()), key="edit_cat_select")
            chosen_cat = cat_edit_map[chosen_cat_label]
            assert chosen_cat.id is not None

            with st.form(f"edit_category_form_{chosen_cat.id}", border=True):
                upd_cat_name = st.text_input(
                    "Nama Kategori",
                    value=chosen_cat.name,
                    max_chars=VALIDATION_LIMITS.max_category_name_length,
                )
                upd_cat_active = st.checkbox("Kategori aktif", value=chosen_cat.is_active)
                if st.form_submit_button("Simpan Perubahan Kategori", type="primary", width="stretch"):
                    try:
                        updated = service.update_category(
                            chosen_cat.id,
                            name=upd_cat_name,
                            is_active=bool(upd_cat_active),
                        )
                        queue_toast(f"Kategori '{updated.name}' diperbarui.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))

            if st.button(
                f"Hapus Kategori '{chosen_cat.name}'",
                key=f"del_cat_{chosen_cat.id}",
                type="secondary",
                width="stretch",
                help="Bisa dihapus permanen jika belum dipakai di transaksi mana pun.",
            ):
                try:
                    service.delete_category(chosen_cat.id)
                    queue_toast(f"Kategori '{chosen_cat.name}' berhasil dihapus.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))

# ==================================================================
# TAB 3: DATA & RESET (MULAI DARI 0 & ISI DATA CONTOH)
# ==================================================================
with tab_data:
    st.markdown('<div class="pfa-section-title">Status Penyimpanan</div>', unsafe_allow_html=True)
    if db_backend == "postgres":
        st.markdown(
            note_html("Terhubung ke Penyimpanan Cloud (PostgreSQL / Supabase).", "ok"),
            unsafe_allow_html=True,
        )
    else:
        mode_desc = "Mode Mulai dari 0 (tidak otomatis mengisi data contoh)" if sandbox_mode == "clean" else "Mode Data Contoh aktif"
        st.markdown(
            note_html(f"Menggunakan Penyimpanan Lokal ({db_path.name}). {mode_desc}.", "info"),
            unsafe_allow_html=True,
        )
        if get_database_url() is not None:
            st.markdown(
                note_html("Format DATABASE_URL belum sesuai (harus diawali postgresql://), jadi tetap memakai Penyimpanan Lokal.", "warn"),
                unsafe_allow_html=True,
            )

    st.markdown('<div class="pfa-section-title">Atur Ulang Data</div>', unsafe_allow_html=True)
    col_zero, col_demo = st.columns(2, gap="large")

    with col_zero:
        with st.container(border=True):
            st.markdown("**Mulai dari 0 (Kosong Bersih)**")
            st.caption(
                "Hapus semua data contoh (periode, transaksi, pemasukan, transfer, dan akun) agar kamu bisa mengisi keuanganmu sendiri dari awal. "
                "Data contoh tidak akan terisi ulang saat halaman di-refresh."
            )
            confirm_clean = st.checkbox(
                "Saya yakin ingin mengosongkan semua data menjadi 0",
                value=False,
                key="confirm_clean_zero",
                disabled=(db_backend != "sqlite" or not is_safe_dummy),
            )
            if st.button(
                "Mulai dari 0",
                key="btn_start_from_zero",
                type="primary",
                width="stretch",
                disabled=(db_backend != "sqlite" or not is_safe_dummy or not confirm_clean),
            ):
                try:
                    reset_to_clean_zero(db_path)
                    today = date.today()
                    st.session_state["active_year"] = today.year
                    st.session_state["active_month"] = today.month
                    st.session_state[PERIOD_SELECT_KEY] = (today.year, today.month)
                    queue_toast("Semua data berhasil dikosongkan. Selamat mulai dari 0!")
                    st.rerun()
                except PermissionError as exc:
                    st.error(str(exc))

    with col_demo:
        with st.container(border=True):
            st.markdown("**Isi Data Contoh (Simulasi)**")
            st.caption(
                "Muat ulang data simulasi (4 bulan, 6 akun, transaksi harian, pemasukan, dan transfer) "
                "jika ingin mencoba fitur aplikasi dengan contoh data lengkap."
            )
            if st.button(
                "Isi Data Contoh",
                key="btn_load_demo_data",
                type="secondary",
                width="stretch",
                disabled=(db_backend != "sqlite" or not is_safe_dummy),
            ):
                try:
                    res = load_demo_sandbox(db_path, reference_date=ref_date)
                    new_periods = service.list_budget_periods()
                    ny, nm = resolve_default_active_period(new_periods, ref_date)
                    st.session_state["active_year"] = ny
                    st.session_state["active_month"] = nm
                    st.session_state[PERIOD_SELECT_KEY] = (ny, nm)
                    queue_toast(
                        f"Data contoh dimuat: {res['periods_created']} bulan, {res['accounts_created']} akun, "
                        f"dan {res['transactions_created']} transaksi."
                    )
                    st.rerun()
                except PermissionError as exc:
                    st.error(str(exc))

    with st.expander("Lihat Semua Pengaturan Tersimpan", expanded=False):
        all_settings = service.list_settings()
        st.dataframe(
            pd.DataFrame(
                [{"Kunci": s.key, "Nilai": s.value, "Keterangan": s.description} for s in all_settings]
            ),
            width="stretch",
            hide_index=True,
        )
