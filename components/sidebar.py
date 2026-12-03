"""Sidebar ringkas: auto-seed sesuai mode sandbox, satu dropdown periode, dan simulasi tanggal."""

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
PENDING_PERIOD_KEY = "_pending_period_select"
REF_DATE_KEY = "sidebar_ref_date"


def request_period_switch(year: int, month: int) -> None:
    """Menjadwalkan perpindahan periode agar diterapkan aman sebelum widget sidebar dibuat."""
    st.session_state["active_year"] = int(year)
    st.session_state["active_month"] = int(month)
    st.session_state[PENDING_PERIOD_KEY] = (int(year), int(month))


def ensure_app_bootstrapped() -> None:
    """Menyiapkan database lokal saat aplikasi dibuka (tidak mengisi ulang jika mode clean)."""
    if get_database_backend() == "sqlite":
        ensure_database_ready(get_database_path())


def get_service() -> BudgetControlService:
    """Mengembalikan instance `BudgetControlService` sesuai backend aktif."""
    return BudgetControlService.from_env()


def get_backend_label(sandbox_mode: str | None = None) -> str:
    """Label ramah untuk mode penyimpanan yang sedang dipakai."""
    if get_database_backend() == "postgres":
        return "Mode Cloud"
    if sandbox_mode == "clean":
        return "Mode Pribadi"
    return "Mode Simulasi"


def render_shared_sidebar() -> tuple[int, int, date]:
    """Menampilkan pemilih periode (1 dropdown) dan simulasi tanggal di sidebar."""
    ensure_app_bootstrapped()
    today = date.today()
    service = get_service()
    periods = service.list_budget_periods()

    # Terapkan permintaan pindah periode (mis. setelah Mulai dari 0 / Isi Data Contoh) sebelum widget dibuat
    pending = st.session_state.pop(PENDING_PERIOD_KEY, None)
    if isinstance(pending, tuple) and len(pending) == 2:
        st.session_state["active_year"] = int(pending[0])
        st.session_state["active_month"] = int(pending[1])
        st.session_state[PERIOD_SELECT_KEY] = (int(pending[0]), int(pending[1]))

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
            '<div class="pfa-brand">💠 Catatan Keuangan</div>'
            '<div class="pfa-brand-sub">Atur budget harian &amp; catatan rekening</div>',
            unsafe_allow_html=True,
        )
        selected = st.selectbox(
            "Periode",
            options=options,
            format_func=lambda ym: format_period_option(ym, periods, today),
            key=PERIOD_SELECT_KEY,
            help="Otomatis memilih bulan aktif terbaru.",
        )
        if isinstance(selected, tuple):
            st.session_state["active_year"], st.session_state["active_month"] = (
                int(selected[0]),
                int(selected[1]),
            )

        with st.expander("Simulasi Tanggal", expanded=False):
            ref_date = st.date_input(
                "Tanggal Acuan",
                value=st.session_state["reference_date"],
                key=REF_DATE_KEY,
                help="Ubah tanggal acuan untuk lihat posisi budget di hari lain.",
            )
            if isinstance(ref_date, date):
                st.session_state["reference_date"] = ref_date
            st.caption(
                f"Acuan: {format_indonesian_date(st.session_state['reference_date'], include_weekday=True)}"
            )

        sandbox_mode = service.get_sandbox_mode()
        pill_label = get_backend_label(sandbox_mode)
        st.markdown(
            f'<div class="pfa-env-pill">● {pill_label}</div>',
            unsafe_allow_html=True,
        )
        if get_database_backend() == "postgres":
            st.caption("Data tersimpan aman di database cloud.")
        elif sandbox_mode == "clean":
            st.caption("Data pribadi tersimpan lokal. Bisa diatur ulang kapan saja di Pengaturan.")
        else:
            st.caption("Ini masih pakai data contoh, jangan isi data rekening asli dulu.")

    return (
        int(st.session_state["active_year"]),
        int(st.session_state["active_month"]),
        st.session_state["reference_date"],
    )


def get_active_context() -> tuple[BudgetControlService, int, int, date]:
    """Mengambil service dan konteks periode aktif untuk setiap halaman."""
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
