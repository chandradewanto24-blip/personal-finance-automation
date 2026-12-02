"""Entry point aplikasi Streamlit — Personal Auto-Finance (UI/UX Overhaul & Kalender Budget).

Arsitektur:
- `app.py` melakukan bootstrap cold-boot (auto-seed saat database kosong),
  menyuntikkan design system global, merender sidebar ringkas, dan menjalankan
  navigasi 5 workspace fokus di `pages/`.
- Seluruh logika akuntansi & bisnis tetap berada di `services/`, `models/`, dan `repositories/`
  tanpa ketergantungan pada Streamlit.
"""

from __future__ import annotations

import streamlit as st

from components.sidebar import ensure_app_bootstrapped, render_shared_sidebar
from components.styles import inject_global_styles
from config.settings import APP_NAME

st.set_page_config(
    page_title=APP_NAME,
    page_icon="💠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Cold-boot auto-seed: saat SQLite masih kosong, otomatis inisialisasi & seed di balik layar
ensure_app_bootstrapped()
inject_global_styles()
render_shared_sidebar()

navigation = st.navigation(
    [
        st.Page(
            "pages/command_center.py",
            title="Ringkasan & Kalender",
            icon=":material/calendar_month:",
            default=True,
        ),
        st.Page(
            "pages/transactions_hub.py",
            title="Transaksi & Auto-Input",
            icon=":material/receipt_long:",
        ),
        st.Page(
            "pages/wallets_ledger.py",
            title="Dompet & Saldo",
            icon=":material/account_balance_wallet:",
        ),
        st.Page(
            "pages/analytics_reward.py",
            title="Analitik & Reward",
            icon=":material/monitoring:",
        ),
        st.Page(
            "pages/settings_hub.py",
            title="Pengaturan",
            icon=":material/settings:",
        ),
    ]
)

navigation.run()
