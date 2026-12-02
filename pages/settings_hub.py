"""Halaman 5 — Pengaturan.

Menggabungkan 3 tab konfigurasi utama dalam satu workspace rapi:
1. Target Budget & Rollover Guardrails (target periode + default sistem)
2. Kategori (kelola daftar kategori pengeluaran)
3. Reset Sandbox (kesiapan PostgreSQL/Supabase + init/seed/reset dummy DB aman)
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
from database.migrations import initialize_database
from database.seed import load_dummy_data, reset_dummy_database
from models.validators import ValidationError
from utils.date_utils import INDONESIAN_MONTHS, get_days_in_month
from utils.formatting import format_month_year, format_rupiah
from utils.ui_theme import appbar_html, badge_html, note_html

flush_toast()
service, year, month, ref_date = get_active_context()
period, is_saved = service.get_or_default_budget_period(year, month)
days_in_month = get_days_in_month(year, month)
db_backend = get_database_backend()
db_path = get_database_path()
is_safe_dummy = is_safe_dummy_db_path(db_path)

st.markdown(
    appbar_html(
        f"Pengaturan — {format_month_year(year, month)}",
        "Atur target budget, Rollover Guardrails, kategori pengeluaran, dan sandbox dummy database.",
        pills=[
            badge_html(get_backend_label(), "teal" if db_backend == "postgres" else "neutral", icon=False),
            badge_html(
                "Periode Tertutup" if period.period_closed else "Tersimpan" if is_saved else "Draft Default",
                "neutral" if period.period_closed else "green" if is_saved else "yellow",
            ),
        ],
    ),
    unsafe_allow_html=True,
)

tab_budget, tab_categories, tab_sandbox = st.tabs(
    [
        "Target Budget & Rollover Guardrails",
        "Kategori",
        "Reset Sandbox",
    ]
)

# ==================================================================
# TAB 1: TARGET BUDGET & ROLLOVER GUARDRAILS
# ==================================================================
with tab_budget:
    if period.period_closed:
        st.markdown(
            note_html(
                f"Periode {format_month_year(year, month)} sudah Ditutup & Dikonfirmasi. "
                "Perubahan target ditolak hingga periode dibuka kembali di Analitik & Reward.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    with st.form("budget_period_form", border=True):
        st.markdown(f"**Target Periode {format_month_year(year, month)}**")
        c1, c2 = st.columns(2)
        with c1:
            monthly_budget = st.number_input(
                "Monthly Budget (Rp)",
                min_value=0,
                value=int(period.monthly_budget),
                step=100_000,
                format="%d",
                help="Total batas pengeluaran core bulanan dalam bilangan bulat rupiah.",
            )
        with c2:
            default_daily_budget = st.number_input(
                "Default Daily Base Budget (Rp)",
                min_value=0,
                value=int(period.default_daily_budget),
                step=10_000,
                format="%d",
                help=f"Alokasi standar harian sebelum rollover ({days_in_month} hari pada bulan ini).",
            )

        implied_monthly = int(default_daily_budget) * days_in_month
        cap_note = (
            f" • Guardrail bulanan otomatis membatasi sisa harian bila total harian ({format_rupiah(implied_monthly)}) melebihi monthly budget."
            if implied_monthly > int(monthly_budget) > 0
            else ""
        )
        st.caption(
            f"Estimasi {days_in_month} hari × daily base = {format_rupiah(implied_monthly)}{cap_note}"
        )

        st.markdown("**Alokasi Penghematan Terkonfirmasi & Reward (Total Wajib 100%)**")
        p1, p2, p3, p4 = st.columns(4)
        with p1:
            savings_pct = st.number_input("Tabungan (%)", min_value=0, max_value=100, value=int(period.savings_percentage), step=5, format="%d")
        with p2:
            reward_pct = st.number_input("Reward (%)", min_value=0, max_value=100, value=int(period.reward_percentage), step=5, format="%d")
        with p3:
            buffer_pct = st.number_input("Buffer Bulan Depan (%)", min_value=0, max_value=100, value=int(period.next_month_buffer_percentage), step=5, format="%d")
        with p4:
            maximum_reward = st.number_input(
                "Maksimum Reward (Rp)",
                min_value=0,
                value=int(period.maximum_reward),
                step=10_000,
                format="%d",
                help="Batas atas nominal reward per bulan; kelebihan otomatis masuk ke Tabungan.",
            )

        st.markdown("**Kontrol Rollover Lanjutan (Rollover Guardrails)**")
        g1, g2, g3 = st.columns(3)
        with g1:
            rollover_release_pct = st.number_input(
                "Pelepasan Rollover Positif (%)",
                min_value=0,
                max_value=100,
                value=int(period.rollover_release_percentage),
                step=10,
                format="%d",
                help="Hanya membatasi rollover positif (defisit tetap diterapkan 100%). Default 100%.",
            )
        with g2:
            max_rollover_cap = st.number_input(
                "Cap Rollover Harian (Rp, 0 = Tanpa Batas)",
                min_value=0,
                value=int(period.max_daily_rollover_cap or 0),
                step=25_000,
                format="%d",
                help="Batas maksimal rollover positif yang boleh dilepas dalam satu hari.",
            )
        with g3:
            protected_savings_buf = st.number_input(
                "Protected Savings Buffer (Rp)",
                min_value=0,
                value=int(period.protected_savings_buffer),
                step=50_000,
                format="%d",
                help="Nominal penghematan yang dikunci dari kapasitas belanja harian.",
            )

        if st.form_submit_button("Simpan Target Periode", type="primary"):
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
                queue_toast(
                    f"Target {format_month_year(saved.year, saved.month)} tersimpan "
                    f"(Monthly {format_rupiah(saved.monthly_budget)} • Rollover {saved.rollover_release_percentage}%)."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Validasi gagal: {exc}")

    # Buka / buat periode bulan lain tanpa memenuhi sidebar
    with st.expander("Buat atau Buka Periode Bulan Lain", expanded=False):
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
            if st.button("Buka Periode Ini", width="stretch"):
                st.session_state["active_year"] = int(target_year)
                st.session_state["active_month"] = int(target_month)
                st.session_state[PERIOD_SELECT_KEY] = (int(target_year), int(target_month))
                st.rerun()

    st.markdown('<div class="pfa-section-title">Periode Budget Tersimpan</div>', unsafe_allow_html=True)
    all_periods = service.list_budget_periods()
    if all_periods:
        df_periods = pd.DataFrame(
            [
                {
                    "Periode": format_month_year(p.year, p.month),
                    "Status": "Tertutup" if p.period_closed else "Terbuka",
                    "Monthly Budget": format_rupiah(p.monthly_budget),
                    "Daily Base": format_rupiah(p.default_daily_budget),
                    "Rollover Release": f"{p.rollover_release_percentage}%",
                    "Cap Rollover": format_rupiah(p.max_daily_rollover_cap) if p.max_daily_rollover_cap else "Tanpa Batas",
                    "Protected Buffer": format_rupiah(p.protected_savings_buffer),
                    "Split": f"{p.savings_percentage}/{p.reward_percentage}/{p.next_month_buffer_percentage}%",
                    "Maks Reward": format_rupiah(p.maximum_reward),
                }
                for p in all_periods
            ]
        )
        st.dataframe(df_periods, width="stretch", hide_index=True)

    # Default sistem terlipat rapi
    with st.expander("Konfigurasi Default Sistem (application_settings)", expanded=False):
        settings_map = {s.key: s.value for s in service.list_settings()}
        with st.form("system_settings_form"):
            sc1, sc2 = st.columns(2)
            with sc1:
                def_monthly = st.number_input("Default Monthly Budget (Rp)", min_value=1, value=int(settings_map.get("default_monthly_budget", "3000000")), step=100_000, format="%d")
                def_savings = st.number_input("Default Tabungan (%)", min_value=0, max_value=100, value=int(settings_map.get("default_savings_percentage", "80")), step=5, format="%d")
                def_buffer = st.number_input("Default Buffer (%)", min_value=0, max_value=100, value=int(settings_map.get("default_next_month_buffer_percentage", "10")), step=5, format="%d")
            with sc2:
                def_daily = st.number_input("Default Daily Base (Rp)", min_value=1, value=int(settings_map.get("default_daily_budget", "100000")), step=10_000, format="%d")
                def_reward = st.number_input("Default Reward (%)", min_value=0, max_value=100, value=int(settings_map.get("default_reward_percentage", "10")), step=5, format="%d")
                def_max_reward = st.number_input("Default Maks Reward (Rp)", min_value=0, value=int(settings_map.get("default_maximum_reward", "100000")), step=10_000, format="%d")

            min_adh = st.number_input("Minimal Daily Adherence Unlock Reward (%)", min_value=0.0, max_value=100.0, value=float(settings_map.get("reward_min_adherence_pct", "80.0")), step=5.0)
            rg1, rg2, rg3 = st.columns(3)
            with rg1:
                def_rollover_pct = st.number_input("Default Rollover Release (%)", min_value=0, max_value=100, value=int(settings_map.get("default_rollover_release_percentage", "100")), step=10, format="%d")
            with rg2:
                def_rollover_cap = st.number_input("Default Cap Rollover (Rp)", min_value=0, value=int(settings_map.get("default_max_daily_rollover_cap", "0")), step=25_000, format="%d")
            with rg3:
                def_protected_buf = st.number_input("Default Protected Buffer (Rp)", min_value=0, value=int(settings_map.get("default_protected_savings_buffer", "0")), step=50_000, format="%d")

            if st.form_submit_button("Simpan Default Sistem", type="primary"):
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
                    queue_toast("Konfigurasi default sistem berhasil diperbarui.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Validasi gagal: {exc}")

# ==================================================================
# TAB 2: KATEGORI
# ==================================================================
with tab_categories:
    all_categories = service.list_categories(active_only=False)
    col_list, col_add = st.columns([1.5, 1.0], gap="medium")

    with col_list:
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

    with col_add:
        st.markdown('<div class="pfa-section-title">Tambah Kategori Baru</div>', unsafe_allow_html=True)
        with st.form("add_category_form", clear_on_submit=True, border=True):
            new_cat_name = st.text_input(
                "Nama Kategori",
                max_chars=VALIDATION_LIMITS.max_category_name_length,
                placeholder="Contoh: Olahraga & Kebugaran",
            )
            if st.form_submit_button("Simpan Kategori", type="primary", width="stretch"):
                try:
                    created = service.create_category(new_cat_name)
                    queue_toast(f"Kategori '{created.name}' ditambahkan.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))

# ==================================================================
# TAB 3: RESET SANDBOX & STATUS CLOUD
# ==================================================================
with tab_sandbox:
    st.markdown('<div class="pfa-section-title">Backend Database &amp; Kesiapan Cloud</div>', unsafe_allow_html=True)
    if db_backend == "postgres":
        st.markdown(
            note_html(
                "Backend aktif: PostgreSQL / Supabase (DATABASE_URL terkonfigurasi). Kredensial tidak ditampilkan di UI.",
                "ok",
            ),
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            note_html(
                f"Backend aktif: SQLite Lokal ({db_path.name}). Untuk PostgreSQL/Supabase, jalankan database/postgres_schema.sql dan atur DATABASE_URL.",
                "info",
            ),
            unsafe_allow_html=True,
        )
        if get_database_url() is not None:
            st.markdown(
                note_html(
                    "DATABASE_URL terdeteksi tetapi tidak diawali postgresql:// atau postgres://, sehingga memakai SQLite lokal.",
                    "warn",
                ),
                unsafe_allow_html=True,
            )

    st.markdown('<div class="pfa-section-title">Manajemen Sandbox Dummy Database</div>', unsafe_allow_html=True)
    st.caption(
        f"Path: `{db_path}` • Pengaman: **{'Aktif (Database Dummy/Dev)' if is_safe_dummy else 'Reset Dinonaktifkan'}**"
    )

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("1. Verifikasi Schema (Idempotent)", width="stretch"):
            initialize_database(db_path, seed_defaults=True)
            queue_toast("Schema database diverifikasi tanpa menghapus data.")
            st.rerun()
    with b2:
        if st.button("2. Muat Dummy Data (Jika Kosong)", width="stretch"):
            result = load_dummy_data(db_path, reference_date=ref_date, replace_existing=False)
            if result["transactions_created"] > 0:
                queue_toast(
                    f"Dummy data dimuat: {result['periods_created']} periode, {result['transactions_created']} transaksi."
                )
            else:
                queue_toast(f"Database sudah berisi {result['existing_transactions']} transaksi.")
            st.rerun()
    with b3:
        confirm_reset = st.checkbox(
            "Konfirmasi reset sandbox dummy",
            value=False,
            disabled=not is_safe_dummy,
        )
        if st.button(
            "3. Reset & Seed Ulang Sandbox",
            type="secondary",
            width="stretch",
            disabled=(not is_safe_dummy or not confirm_reset),
        ):
            try:
                res = reset_dummy_database(db_path, reload_seed=True, reference_date=ref_date)
                queue_toast(
                    f"Sandbox di-reset: {res['periods_created']} periode, {res['accounts_created']} akun, "
                    f"{res['transactions_created']} transaksi dimuat ulang."
                )
                st.rerun()
            except PermissionError as exc:
                st.error(str(exc))

    with st.expander("Seluruh Konfigurasi Aktif di Database", expanded=False):
        all_settings = service.list_settings()
        st.dataframe(
            pd.DataFrame(
                [{"Key": s.key, "Value": s.value, "Deskripsi": s.description} for s in all_settings]
            ),
            width="stretch",
            hide_index=True,
        )
