"""Entry point aplikasi Streamlit Phase 1 — Personal Finance Budget Control MVP.

Arsitektur:
- `app.py` hanya bertindak sebagai router navigasi & inisialisasi UI.
- Seluruh halaman berada di `pages/` dengan nama file Bahasa Inggris dan label UI Bahasa Indonesia.
- Seluruh logika bisnis berada di `services/` tanpa ketergantungan pada Streamlit.
"""

from __future__ import annotations

import streamlit as st

from components.sidebar import render_shared_sidebar
from components.styles import inject_global_styles
from config.settings import APP_NAME
from database.migrations import initialize_database

st.set_page_config(
    page_title=APP_NAME,
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Inisialisasi schema database secara aman (idempotent) setiap kali aplikasi dimulai
initialize_database()
inject_global_styles()
render_shared_sidebar()

navigation = st.navigation(
    {
        "Ringkasan Utama": [
            st.Page("pages/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
            st.Page("pages/record_expense.py", title="Catat Pengeluaran", icon=":material/add_circle:"),
            st.Page("pages/transactions.py", title="Riwayat Transaksi", icon=":material/receipt_long:"),
        ],
        "Analisis Budget & KPI": [
            st.Page("pages/daily_summary.py", title="Ringkasan Harian", icon=":material/today:"),
            st.Page("pages/weekly_summary.py", title="Ringkasan Mingguan", icon=":material/date_range:"),
            st.Page("pages/monthly_kpi_forecast.py", title="Ringkasan Bulanan & KPI", icon=":material/monitoring:"),
            st.Page("pages/reward_center.py", title="Evaluasi Reward", icon=":material/workspace_premium:"),
        ],
        "Konfigurasi": [
            st.Page("pages/budget_setup.py", title="Pengaturan Budget", icon=":material/tune:"),
            st.Page("pages/settings.py", title="Pengaturan & Dummy Data", icon=":material/settings:"),
        ],
    }
)

navigation.run()
