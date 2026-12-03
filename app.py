"""Entry point aplikasi Streamlit untuk Catatan Keuangan & Budget Harian.

Alur utama:
- `app.py` menyiapkan database lokal (ikut mode pribadi kosong atau isi data contoh),
  memasang tampilan modern, menampilkan sidebar ringkas, lalu menjalankan 5 menu di `pages/`.
- Semua rumus hitung tetap berada di `services/`, `models/`, dan `repositories/`.
"""

from __future__ import annotations

import importlib
import sys

import streamlit as st


def _refresh_stale_modules() -> None:
    """Menyegarkan modul lokal jika server cloud masih menyimpan versi lama di memori."""
    checks: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("utils.ui_theme", ("onboarding_step_html", "tx_list_item_html")),
        ("database.bootstrap", ("reset_to_clean_zero", "load_demo_sandbox")),
        ("components.sidebar", ("request_period_switch", "ensure_app_bootstrapped")),
        ("components.section_nav", ("render_section_nav", "set_section_nav")),
        (
            "components.budget_calendar",
            (
                "render_budget_calendar_panel",
                "render_date_detail_panel",
                "render_interactive_budget_calendar",
            ),
        ),
    )
    stale = False
    for mod_name, attrs in checks:
        mod = sys.modules.get(mod_name)
        if mod is not None and any(not hasattr(mod, attr) for attr in attrs):
            stale = True
            break

    svc_mod = sys.modules.get("services.budget_service")
    if svc_mod is not None:
        svc_cls = getattr(svc_mod, "BudgetControlService", None)
        required_methods = (
            "get_sandbox_mode",
            "update_account",
            "delete_account",
            "update_category",
            "delete_category",
            "delete_budget_period",
        )
        if svc_cls is not None and any(not hasattr(svc_cls, m) for m in required_methods):
            stale = True

    if not stale:
        return

    reload_order = (
        "config.settings",
        "utils.date_utils",
        "utils.formatting",
        "utils.period_selection",
        "utils.ui_theme",
        "repositories.interfaces",
        "repositories.sqlite_repositories",
        "repositories.postgres_repositories",
        "services.budget_service",
        "database.bootstrap",
        "components.styles",
        "components.metrics",
        "components.section_nav",
        "components.sidebar",
        "components.quick_input",
        "components.budget_calendar",
        "components",
    )
    for mod_name in reload_order:
        mod = sys.modules.get(mod_name)
        if mod is not None:
            importlib.reload(mod)


_refresh_stale_modules()

from components.sidebar import ensure_app_bootstrapped, render_shared_sidebar
from components.styles import inject_global_styles

st.set_page_config(
    page_title="Catatan Keuangan & Budget Harian",
    page_icon="💠",
    layout="wide",
    initial_sidebar_state="expanded",
)

ensure_app_bootstrapped()

navigation = st.navigation(
    [
        st.Page(
            "pages/command_center.py",
            title="Ringkasan & Kalender",
            icon=":material/calendar_month:",
            url_path="ringkasan",
            default=True,
        ),
        st.Page(
            "pages/transactions_hub.py",
            title="Transaksi",
            icon=":material/receipt_long:",
            url_path="transaksi",
        ),
        st.Page(
            "pages/wallets_ledger.py",
            title="Dompet & Saldo",
            icon=":material/account_balance_wallet:",
            url_path="dompet",
        ),
        st.Page(
            "pages/analytics_reward.py",
            title="Analitik & Reward",
            icon=":material/monitoring:",
            url_path="analitik",
        ),
        st.Page(
            "pages/settings_hub.py",
            title="Pengaturan",
            icon=":material/settings:",
            url_path="pengaturan",
        ),
    ]
)

inject_global_styles()
render_shared_sidebar()
navigation.run()
