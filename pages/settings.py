"""Halaman Pengaturan Sistem & Pengelolaan Database Dummy Phase 1."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.metrics import render_page_header
from components.sidebar import get_active_context
from config.settings import (
    get_database_backend,
    get_database_path,
    get_database_url,
    is_safe_dummy_db_path,
)
from database.migrations import initialize_database
from database.seed import load_dummy_data, reset_dummy_database
from models.validators import ValidationError

service, _, _, ref_date = get_active_context()
db_backend = get_database_backend()
db_path = get_database_path()
is_safe_dummy = is_safe_dummy_db_path(db_path)

render_page_header(
    "Pengaturan Aplikasi & Manajemen Dummy Data",
    "Kelola nilai default sistem (termasuk rollover guardrails Phase 2), cek kesiapan PostgreSQL/Supabase, serta inisialisasi atau reset database dummy lokal.",
)

# ------------------------------------------------------------------
# Bagian 1: Pengaturan Default Sistem
# ------------------------------------------------------------------
st.subheader("Konfigurasi Default Sistem (application_settings)")
settings_map = {s.key: s.value for s in service.list_settings()}

with st.form("system_settings_form"):
    c1, c2 = st.columns(2)
    with c1:
        def_monthly = st.number_input(
            "Default Monthly Budget (Rp)",
            min_value=1,
            value=int(settings_map.get("default_monthly_budget", "3000000")),
            step=100_000,
            format="%d",
        )
        def_savings = st.number_input(
            "Default Tabungan (%)",
            min_value=0,
            max_value=100,
            value=int(settings_map.get("default_savings_percentage", "80")),
            step=5,
            format="%d",
        )
        def_buffer = st.number_input(
            "Default Next-Month Buffer (%)",
            min_value=0,
            max_value=100,
            value=int(settings_map.get("default_next_month_buffer_percentage", "10")),
            step=5,
            format="%d",
        )
    with c2:
        def_daily = st.number_input(
            "Default Daily Base Budget (Rp)",
            min_value=1,
            value=int(settings_map.get("default_daily_budget", "100000")),
            step=10_000,
            format="%d",
        )
        def_reward = st.number_input(
            "Default Reward Allowance (%)",
            min_value=0,
            max_value=100,
            value=int(settings_map.get("default_reward_percentage", "10")),
            step=5,
            format="%d",
        )
        def_max_reward = st.number_input(
            "Default Maksimum Reward Bulanan (Rp)",
            min_value=0,
            value=int(settings_map.get("default_maximum_reward", "100000")),
            step=10_000,
            format="%d",
        )

    min_adh = st.number_input(
        "Minimal Daily Adherence untuk Unlock Reward (%)",
        min_value=0.0,
        max_value=100.0,
        value=float(settings_map.get("reward_min_adherence_pct", "80.0")),
        step=5.0,
    )

    st.markdown("**Default Rollover Guardrails (Phase 2)**")
    rg1, rg2, rg3 = st.columns(3)
    with rg1:
        def_rollover_pct = st.number_input(
            "Default Pelepasan Rollover Positif (%)",
            min_value=0,
            max_value=100,
            value=int(settings_map.get("default_rollover_release_percentage", "100")),
            step=10,
            format="%d",
        )
    with rg2:
        def_rollover_cap = st.number_input(
            "Default Maksimum Rollover Harian (Rp, 0 = Tanpa Batas)",
            min_value=0,
            value=int(settings_map.get("default_max_daily_rollover_cap", "0")),
            step=25_000,
            format="%d",
        )
    with rg3:
        def_protected_buf = st.number_input(
            "Default Protected Savings Buffer (Rp)",
            min_value=0,
            value=int(settings_map.get("default_protected_savings_buffer", "0")),
            step=50_000,
            format="%d",
        )

    if st.form_submit_button("Simpan Konfigurasi Default", type="primary"):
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
            st.success("Konfigurasi default aplikasi berhasil disimpan.")
            st.rerun()
        except ValidationError as exc:
            st.error(f"Validasi gagal: {exc}")

st.divider()

# ------------------------------------------------------------------
# Bagian 2: Status Backend Database & Kesiapan Cloud / Supabase
# ------------------------------------------------------------------
st.subheader("Status Backend Database & Kesiapan Cloud (PostgreSQL / Supabase)")
if db_backend == "postgres":
    st.success(
        "Backend aktif: **PostgreSQL / Supabase (`DATABASE_URL` terkonfigurasi)** melalui "
        "`repositories/postgres_repositories.py`. Kredensial tidak pernah ditampilkan di antarmuka."
    )
else:
    st.info(
        "Backend aktif: **SQLite Lokal (Default Development)**. "
        "Untuk bermigrasi ke PostgreSQL / Supabase, jalankan skema DDL + Row Level Security (RLS) di "
        "`database/postgres_schema.sql`, instal `psycopg[binary]`, dan atur environment variable `DATABASE_URL`."
    )
    if get_database_url() is not None:
        st.warning(
            "Environment variable `DATABASE_URL` terdeteksi tetapi tidak diawali `postgresql://` atau `postgres://`, "
            "sehingga aplikasi kembali menggunakan SQLite lokal."
        )

st.divider()

# ------------------------------------------------------------------
# Bagian 3: Manajemen Database Dummy Development
# ------------------------------------------------------------------
st.subheader("Manajemen Database Dummy (SQLite Lokal)")
st.caption(
    f"Lokasi database aktif: `{db_path}` | "
    f"Status pengaman dummy DB: **{'Aman (Database Dummy/Dev)' if is_safe_dummy else 'Bukan Database Dummy — Reset Dinonaktifkan'}**"
)

b1, b2, b3 = st.columns(3)
with b1:
    if st.button("1. Inisialisasi Database (Idempotent)", width="stretch"):
        initialize_database(db_path, seed_defaults=True)
        st.success("Schema database berhasil diverifikasi/diinisialisasi tanpa menghapus data.")

with b2:
    if st.button("2. Muat Dummy Data (Jika Kosong)", width="stretch"):
        result = load_dummy_data(db_path, reference_date=ref_date, replace_existing=False)
        if result["transactions_created"] > 0:
            st.success(
                f"Dummy data dimuat: {result['periods_created']} periode, "
                f"{result['accounts_created']} akun, {result['transactions_created']} transaksi sintetis."
            )
            st.rerun()
        else:
            st.info(
                f"Database sudah berisi {result['existing_transactions']} transaksi. "
                "Gunakan tombol Reset Dummy Database jika ingin memulai ulang dari awal."
            )

with b3:
    confirm_reset = st.checkbox(
        "Konfirmasi reset database dummy development",
        value=False,
        disabled=not is_safe_dummy,
    )
    if st.button(
        "3. Reset & Muat Ulang Dummy Data",
        type="secondary",
        width="stretch",
        disabled=(not is_safe_dummy or not confirm_reset),
    ):
        try:
            res = reset_dummy_database(db_path, reload_seed=True, reference_date=ref_date)
            st.success(
                f"Database dummy di-reset: {res['periods_created']} periode, "
                f"{res['accounts_created']} akun, dan {res['transactions_created']} transaksi sintetis dimuat ulang."
            )
            st.rerun()
        except PermissionError as exc:
            st.error(str(exc))

st.divider()
st.subheader("Seluruh Konfigurasi Aktif di Database")
all_settings = service.list_settings()
st.dataframe(
    pd.DataFrame(
        [
            {
                "Key": s.key,
                "Value": s.value,
                "Deskripsi": s.description,
            }
            for s in all_settings
        ]
    ),
    width="stretch",
    hide_index=True,
)
