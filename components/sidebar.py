"""Sidebar ringkas: auto-seed cold-boot, satu dropdown periode aktif, dan simulasi tanggal tersembunyi."""

from __future__ import annotations

from datetime import date

import streamlit as st

from config.settings import get_database_backend, get_database_path
from database.bootstrap import ensure_database_ready
from services.budget_service import BudgetControlService
from utils.formatting import format_indonesian_date
from utils.period_selection import (
    build_period_options,
    format_period_option,
    resolve_default_active_period,
)

PERIOD_SELECT_KEY = "sidebar_period_select"
REF_DATE_KEY = "sidebar_ref_date"


def ensure_app_bootstrapped() -> None:
    """Inisialisasi schema & auto-seed diam-diam pada cold-boot saat backend SQLite masih kosong."""
    if get_database_backend() == "sqlite":
        ensure_database_ready(get_database_path())


def get_service() -> BudgetControlService:
    """Mengembalikan instance `BudgetControlService` (PostgreSQL jika DATABASE_URL aktif, selain itu SQLite lokal)."""
    return BudgetControlService.from_env()


def get_backend_label() -> str:
    """Label singkat backend aktif untuk pill status."""
    return "PostgreSQL Cloud" if get_database_backend() == "postgres" else "SQLite Sandbox"


def render_shared_sidebar() -> tuple[int, int, date]:
    """Menampilkan kontrol periode aktif (1 dropdown) dan simulasi tanggal di sidebar."""
    ensure_app_bootstrapped()
    today = date.today()
    service = get_service()
    periods = service.list_budget_periods()

    # Default otomatis ke periode open terbaru (tidak pernah jatuh ke tahun lama/kosong)
    if "active_year" not in st.session_state or "active_month" not in st.session_state:
        default_year, default_month = resolve_default_active_period(periods, today)
        st.session_state["active_year"] = default_year
        st.session_state["active_month"] = default_month
    if "reference_date" not in st.session_state:
        st.session_state["reference_date"] = today

    current_ym = (int(st.session_state["active_year"]), int(st.session_state["active_month"]))
    options = build_period_options(periods, today, extra=[current_ym])
    if st.session_state.get(PERIOD_SELECT_KEY) not in options:
        st.session_state[PERIOD_SELECT_KEY] = current_ym

    with st.sidebar:
        st.markdown(
            '<div class="pfa-brand">💠 Personal Auto-Finance</div>'
            '<div class="pfa-brand-sub">Kontrol budget harian &amp; ledger pribadi</div>',
            unsafe_allow_html=True,
        )
        selected = st.selectbox(
            "Periode Budget",
            options=options,
            format_func=lambda ym: format_period_option(ym, periods, today),
            key=PERIOD_SELECT_KEY,
            help="Otomatis memilih periode terbuka (open) terbaru.",
        )
        if isinstance(selected, tuple):
            st.session_state["active_year"], st.session_state["active_month"] = (
                int(selected[0]),
                int(selected[1]),
            )

        with st.expander("Simulasi Tanggal", expanded=False):
            ref_date = st.date_input(
                "As-of Date",
                value=st.session_state["reference_date"],
                key=REF_DATE_KEY,
                help=(
                    "Tanggal acuan untuk kalender, KPI, dan forecast. Default adalah hari ini; "
                    "bulan yang sudah berakhir otomatis dinilai penuh."
                ),
            )
            if isinstance(ref_date, date):
                st.session_state["reference_date"] = ref_date
            st.caption(
                f"Acuan: {format_indonesian_date(st.session_state['reference_date'], include_weekday=True)}"
            )

        st.markdown(
            f'<div class="pfa-env-pill">● {get_backend_label()}</div>',
            unsafe_allow_html=True,
        )
        st.caption("Data demo bersifat sintetis (dummy). Jangan masukkan data finansial nyata.")

    return (
        int(st.session_state["active_year"]),
        int(st.session_state["active_month"]),
        st.session_state["reference_date"],
    )


def get_active_context() -> tuple[BudgetControlService, int, int, date]:
    """Helper singkat bagi setiap halaman untuk mengambil service dan konteks periode aktif."""
    ensure_app_bootstrapped()
    today = date.today()
    service = get_service()
    if "active_year" not in st.session_state or "active_month" not in st.session_state:
        periods = service.list_budget_periods()
        default_year, default_month = resolve_default_active_period(periods, today)
        st.session_state["active_year"] = default_year
        st.session_state["active_month"] = default_month
    if "reference_date" not in st.session_state:
        st.session_state["reference_date"] = today
    year = int(st.session_state["active_year"])
    month = int(st.session_state["active_month"])
    ref_date = st.session_state["reference_date"]
    return service, year, month, ref_date
