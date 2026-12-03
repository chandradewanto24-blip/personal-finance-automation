"""Sidebar ringkas: auto-seed sesuai mode sandbox, satu dropdown periode, dan simulasi tanggal."""

from __future__ import annotations

from datetime import date

import streamlit as st

from config.settings import get_database_backend, get_database_path, is_safe_dummy_db_path
from database.bootstrap import ensure_database_ready, load_demo_sandbox, reset_to_clean_zero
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
CONFIRM_RESET_KEY = "_sidebar_confirm_reset_zero"

_TRANSIENT_EDIT_KEYS = (
    "wallets_editing_account_id",
    "tx_editing_id",
    "settings_editing_cat_id",
    "cc_quick_panel",
    "settings_confirm_reset_zero",
)


def request_period_switch(year: int, month: int) -> None:
    """Menjadwalkan perpindahan periode agar diterapkan aman sebelum widget sidebar dibuat."""
    st.session_state["active_year"] = int(year)
    st.session_state["active_month"] = int(month)
    st.session_state[PENDING_PERIOD_KEY] = (int(year), int(month))


def _clear_transient_edit_states() -> None:
    for key in _TRANSIENT_EDIT_KEYS:
        st.session_state.pop(key, None)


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
    """Menampilkan pemilih periode (1 dropdown), simulasi tanggal, dan tombol Reset ke 0 di sidebar."""
    ensure_app_bootstrapped()
    today = date.today()
    service = get_service()
    periods = service.list_budget_periods()

    # Terapkan permintaan pindah periode (mis. setelah Reset ke 0 / Isi Data Contoh) sebelum widget dibuat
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
            st.caption("Semua data mulai dari 0 (Mode Trial). Tetap 0 saat halaman di-refresh.")
        else:
            st.caption("Ini masih pakai data contoh, jangan isi data rekening asli dulu.")

        # Tombol cepat Reset ke 0 (Mode Trial) & Isi Data Contoh langsung di sidebar
        db_backend = get_database_backend()
        db_path = get_database_path()
        if db_backend == "sqlite" and is_safe_dummy_db_path(db_path):
            if st.session_state.get(CONFIRM_RESET_KEY):
                st.warning("Hapus semua akun, saldo, transaksi, dan target budget jadi 0?")
                c_yes, c_no = st.columns(2, gap="small")
                with c_yes:
                    if st.button(
                        "Ya, Reset ke 0",
                        key="sidebar_confirm_reset_yes",
                        type="primary",
                        width="stretch",
                    ):
                        reset_to_clean_zero(db_path)
                        st.session_state.pop(CONFIRM_RESET_KEY, None)
                        _clear_transient_edit_states()
                        request_period_switch(today.year, today.month)
                        st.session_state["pfa_toast"] = (
                            "Semua angka sudah di-reset ke 0 (Mode Trial). Data tetap 0 saat refresh."
                        )
                        st.rerun()
                with c_no:
                    if st.button(
                        "Batal",
                        key="sidebar_confirm_reset_no",
                        type="secondary",
                        width="stretch",
                    ):
                        st.session_state.pop(CONFIRM_RESET_KEY, None)
                        st.rerun()
            else:
                if st.button(
                    "Reset ke 0 (Mode Trial)",
                    key="sidebar_reset_zero_btn",
                    type="secondary",
                    width="stretch",
                    help="Kosongkan semua angka dan data contoh menjadi 0 agar siap dicoba dengan data sendiri.",
                ):
                    st.session_state[CONFIRM_RESET_KEY] = True
                    st.rerun()

            if st.button(
                "Isi Data Contoh",
                key="sidebar_load_demo_btn",
                type="tertiary",
                width="stretch",
                help="Muat ulang data contoh untuk mencoba simulasi lagi.",
            ):
                ref_dt = st.session_state.get("reference_date", today)
                load_demo_sandbox(db_path, reference_date=ref_dt if isinstance(ref_dt, date) else today)
                st.session_state.pop(CONFIRM_RESET_KEY, None)
                _clear_transient_edit_states()
                new_periods = service.list_budget_periods()
                ny, nm = resolve_default_active_period(new_periods, ref_dt if isinstance(ref_dt, date) else today)
                request_period_switch(ny, nm)
                st.session_state["pfa_toast"] = "Data contoh berhasil dimuat lagi."
                st.rerun()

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
