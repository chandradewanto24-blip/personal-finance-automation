"""Sidebar bersama untuk pemilihan bulan aktif, tanggal referensi, dan akses cepat dummy data."""

from __future__ import annotations

from datetime import date

import streamlit as st

from config.settings import APP_ENV_LABEL, get_database_path
from database.seed import load_dummy_data
from services.budget_service import BudgetControlService
from utils.date_utils import INDONESIAN_MONTHS, shift_year_month
from utils.formatting import format_indonesian_date, format_month_year


def get_service() -> BudgetControlService:
    """Mengembalikan instance `BudgetControlService` (PostgreSQL jika DATABASE_URL aktif, selain itu SQLite lokal)."""
    return BudgetControlService.from_env()


def render_shared_sidebar() -> tuple[int, int, date]:
    """Menampilkan kontrol periode aktif dan tanggal referensi di sidebar."""
    today = date.today()
    service = get_service()
    periods = service.list_budget_periods()

    if "active_year" not in st.session_state:
        st.session_state["active_year"] = today.year
    if "active_month" not in st.session_state:
        st.session_state["active_month"] = today.month
    if "reference_date" not in st.session_state:
        st.session_state["reference_date"] = today

    with st.sidebar:
        st.markdown(
            f'<div class="pfa-env-pill">{APP_ENV_LABEL}</div>',
            unsafe_allow_html=True,
        )

        st.subheader("Periode Aktif")

        # Daftar pilihan cepat periode yang sudah ada + bulan saat ini & sekitarnya
        candidate_ym: set[tuple[int, int]] = {
            (today.year, today.month),
            shift_year_month(today.year, today.month, -1),
            shift_year_month(today.year, today.month, -2),
            shift_year_month(today.year, today.month, 1),
        }
        for p in periods:
            candidate_ym.add((p.year, p.month))

        years = sorted({y for y, _ in candidate_ym} | {today.year - 1, today.year, today.year + 1})
        default_year = int(st.session_state["active_year"])
        if default_year not in years:
            years = sorted(set(years) | {default_year})

        selected_year = st.selectbox(
            "Tahun",
            options=years,
            index=years.index(default_year),
            key="sidebar_year_select",
        )
        selected_month = st.selectbox(
            "Bulan",
            options=list(range(1, 13)),
            index=int(st.session_state["active_month"]) - 1,
            format_func=lambda m: INDONESIAN_MONTHS[m],
            key="sidebar_month_select",
        )
        st.session_state["active_year"] = int(selected_year)
        st.session_state["active_month"] = int(selected_month)

        st.divider()
        st.subheader("Tanggal Referensi")
        ref_date = st.date_input(
            "As-of Date (untuk simulasi KPI & Forecast)",
            value=st.session_state["reference_date"],
            help=(
                "Default adalah tanggal hari ini. Untuk bulan yang sudah selesai, "
                "sistem otomatis menilai seluruh hari dalam bulan."
            ),
            key="sidebar_ref_date",
        )
        if isinstance(ref_date, date):
            st.session_state["reference_date"] = ref_date

        st.caption(
            f"Periode: **{format_month_year(selected_year, selected_month)}**  \n"
            f"Referensi: **{format_indonesian_date(st.session_state['reference_date'])}**"
        )

        # Quick helper jika database belum memiliki transaksi dummy
        if not periods:
            st.warning("Belum ada periode budget tersimpan.")
            if st.button("Muat Dummy Data Sekarang", type="primary", width="stretch"):
                load_dummy_data(get_database_path(), replace_existing=False)
                st.success("Dummy data berhasil dimuat.")
                st.rerun()

        st.divider()
        st.caption(
            "Data di aplikasi ini adalah **dummy data sintetis** untuk demonstrasi Phase 2 Personal Auto-Finance. "
            "Jangan masukkan data finansial pribadi nyata ke lingkungan demo."
        )

    return (
        int(st.session_state["active_year"]),
        int(st.session_state["active_month"]),
        st.session_state["reference_date"],
    )


def get_active_context() -> tuple[BudgetControlService, int, int, date]:
    """Helper singkat bagi setiap halaman untuk mengambil service dan konteks periode aktif."""
    today = date.today()
    service = get_service()
    year = int(st.session_state.get("active_year", today.year))
    month = int(st.session_state.get("active_month", today.month))
    ref_date = st.session_state.get("reference_date", today)
    return service, year, month, ref_date
