"""Entry point aplikasi Streamlit untuk Catatan Keuangan & Kontrol Budget Harian.

Arsitektur:
- `app.py` menyiapkan database (menghormati mode `clean` atau auto-seed data contoh saat awal),
  menyuntikkan tema modern, menampilkan sidebar ringkas, dan menjalankan 5 menu utama di `pages/`.
- Seluruh rumus akuntansi tetap berada di `services/`, `models/`, dan `repositories/`.
"""

from __future__ import annotations

import streamlit as st

from components.sidebar import ensure_app_bootstrapped, render_shared_sidebar
from components.styles import inject_global_styles

st.set_page_config(
    page_title="Catatan Keuangan & Budget Harian",
    page_icon="💠",
    layout="wide",
    initial_sidebar_state="expanded",
)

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
            title="Transaksi",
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
