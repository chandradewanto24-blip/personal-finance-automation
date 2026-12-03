"""Halaman 5: Pengaturan.

Menggunakan navigasi bagian berbasis session_state agar klik tombol tidak
mental balik ke tab pertama:
1. Target Budget: daftar target dengan tombol Edit & Hapus per baris + form ubah langsung.
2. Kategori: tambah kategori baru + daftar kategori dengan tombol Edit & Hapus per baris.
3. Data & Reset: tombol Reset ke 0 (Mode Trial) dengan konfirmasi 1 klik & tombol Isi Data Contoh.
"""

from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from components.quick_input import flush_toast, queue_toast
from components.section_nav import render_section_nav
from components.sidebar import get_active_context, get_backend_label, request_period_switch
from config.settings import (
    VALIDATION_LIMITS,
    get_database_backend,
    get_database_path,
    get_database_url,
    is_safe_dummy_db_path,
)
from database.bootstrap import load_demo_sandbox, reset_to_clean_zero
from models.validators import ValidationError
from utils.date_utils import INDONESIAN_MONTHS, get_days_in_month
from utils.formatting import format_month_year, format_rupiah
from utils.period_selection import resolve_default_active_period
from utils.ui_theme import appbar_html, badge_html, note_html

SECTION_STATE_KEY = "settings_active_section"
EDIT_CAT_STATE_KEY = "settings_editing_cat_id"
CONFIRM_RESET_KEY = "settings_confirm_reset_zero"
SECTIONS: tuple[str, ...] = (
    "Target Budget",
    "Kategori",
    "Data & Reset",
)

flush_toast()
service, year, month, ref_date = get_active_context()
period, is_saved = service.get_or_default_budget_period(year, month)
days_in_month = get_days_in_month(year, month)
db_backend = get_database_backend()
db_path = get_database_path()
is_safe_dummy = is_safe_dummy_db_path(db_path)
sandbox_mode = service.get_sandbox_mode()

st.markdown(
    appbar_html(
        f"Pengaturan ({format_month_year(year, month)})",
        "Atur target budget bulanan, kelola kategori per baris, atau reset semua data ke 0.",
        pills=[
            badge_html(
                get_backend_label(sandbox_mode),
                "teal" if db_backend == "postgres" else "neutral",
                icon=False,
            ),
            badge_html(
                "Periode Tertutup" if period.period_closed else "Tersimpan" if is_saved else "Belum Diatur",
                "neutral" if period.period_closed else "green" if is_saved else "yellow",
            ),
        ],
    ),
    unsafe_allow_html=True,
)

active_section = render_section_nav(SECTIONS, state_key=SECTION_STATE_KEY)

# ==================================================================
# BAGIAN 1: TARGET BUDGET (EDIT & HAPUS PER BARIS)
# ==================================================================
if active_section == "Target Budget":
    if period.period_closed:
        st.markdown(
            note_html(
                f"Bulan {format_month_year(year, month)} sudah ditutup. "
                "Buka lagi di Analitik & Reward kalau mau ubah atau hapus target.",
                "lock",
            ),
            unsafe_allow_html=True,
        )

    # Form ber-key bulan aktif agar input selalu terisi segar saat pindah bulan / klik Edit baris
    with st.form(f"budget_period_form_{year}_{month:02d}", border=True):
        st.markdown(f"**Target Budget {format_month_year(year, month)}**")
        c1, c2 = st.columns(2)
        with c1:
            monthly_budget = st.number_input(
                "Target Budget Bulanan (Rp)",
                min_value=0,
                value=int(period.monthly_budget),
                step=100_000,
                format="%d",
                help="Total batas belanja bulanan pakai angka rupiah bulat.",
                disabled=period.period_closed,
            )
        with c2:
            default_daily_budget = st.number_input(
                "Budget Dasar Harian (Rp)",
                min_value=0,
                value=int(period.default_daily_budget),
                step=10_000,
                format="%d",
                help=f"Jatah standar tiap hari sebelum sisa kemarin ({days_in_month} hari di bulan ini).",
                disabled=period.period_closed,
            )

        implied_monthly = int(default_daily_budget) * days_in_month
        cap_note = (
            f" | Batas bulanan otomatis menahan jatah harian biar totalnya tidak lewat {format_rupiah(int(monthly_budget))}."
            if implied_monthly > int(monthly_budget) > 0
            else ""
        )
        st.caption(f"Hitungan {days_in_month} hari x budget harian = {format_rupiah(implied_monthly)}{cap_note}")

        st.markdown("**Pembagian Sisa Budget Akhir Bulan (Total Harus 100%)**")
        p1, p2, p3, p4 = st.columns(4)
        with p1:
            savings_pct = st.number_input(
                "Tabungan (%)", min_value=0, max_value=100, value=int(period.savings_percentage), step=5, format="%d", disabled=period.period_closed
            )
        with p2:
            reward_pct = st.number_input(
                "Reward (%)", min_value=0, max_value=100, value=int(period.reward_percentage), step=5, format="%d", disabled=period.period_closed
            )
        with p3:
            buffer_pct = st.number_input(
                "Cadangan (%)", min_value=0, max_value=100, value=int(period.next_month_buffer_percentage), step=5, format="%d", disabled=period.period_closed
            )
        with p4:
            maximum_reward = st.number_input(
                "Batas Maks Reward (Rp)",
                min_value=0,
                value=int(period.maximum_reward),
                step=10_000,
                format="%d",
                help="Batas atas reward per bulan. Kalau lebih, sisanya otomatis masuk Tabungan.",
                disabled=period.period_closed,
            )

        st.markdown("**Batas Tambahan Harian (Kontrol Sisa Kemarin)**")
        g1, g2, g3 = st.columns(3)
        with g1:
            rollover_release_pct = st.number_input(
                "Sisa Kemarin yang Dilepas (%)",
                min_value=0,
                max_value=100,
                value=int(period.rollover_release_percentage),
                step=10,
                format="%d",
                help="Atur berapa persen sisa hemat kemarin yang boleh dipakai hari ini. Kalau minus, tetap dihitung penuh 100%.",
                disabled=period.period_closed,
            )
        with g2:
            max_rollover_cap = st.number_input(
                "Maks Tambahan Harian (Rp, 0 = Bebas)",
                min_value=0,
                value=int(period.max_daily_rollover_cap or 0),
                step=25_000,
                format="%d",
                help="Batas maksimal tambahan dari sisa kemarin dalam sehari.",
                disabled=period.period_closed,
            )
        with g3:
            protected_savings_buf = st.number_input(
                "Tabungan yang Dikunci (Rp)",
                min_value=0,
                value=int(period.protected_savings_buffer),
                step=50_000,
                format="%d",
                help="Uang tabungan yang langsung disisihkan biar tidak ikut kepakai di jatah harian.",
                disabled=period.period_closed,
            )

        if st.form_submit_button("Simpan Target Budget", type="primary", disabled=period.period_closed):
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
                request_period_switch(saved.year, saved.month)
                queue_toast(
                    f"Target {format_month_year(saved.year, saved.month)} tersimpan "
                    f"({format_rupiah(saved.monthly_budget)}/bulan)."
                )
                st.rerun()
            except ValidationError as exc:
                st.error(f"Belum bisa disimpan: {exc}")

    with st.expander("Buat atau Buka Target Bulan Lain", expanded=False):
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
            if st.button("Buka Bulan Ini", key="settings_open_other_month", width="stretch"):
                request_period_switch(int(target_year), int(target_month))
                queue_toast(f"Menampilkan target {format_month_year(int(target_year), int(target_month))}.")
                st.rerun()

    st.markdown('<div class="pfa-section-title">Daftar Target Budget Tersimpan</div>', unsafe_allow_html=True)
    period_err = st.session_state.pop("settings_period_error", None)
    if period_err:
        st.error(period_err)

    all_periods = sorted(service.list_budget_periods(), key=lambda p: (p.year, p.month), reverse=True)
    if all_periods:
        for p in all_periods:
            is_current_edit = p.year == year and p.month == month
            status_b = (
                badge_html("Tertutup", "neutral")
                if p.period_closed
                else badge_html("Sedang Diedit", "teal", icon=False)
                if is_current_edit
                else badge_html("Terbuka", "green")
            )
            cap_str = format_rupiah(p.max_daily_rollover_cap) if p.max_daily_rollover_cap else "Bebas"
            with st.container(border=True):
                pc1, pc2, pc3, pc4 = st.columns([2.2, 2.2, 0.85, 0.85], vertical_alignment="center")
                with pc1:
                    st.markdown(
                        f'<div class="pfa-row-title">{html.escape(format_month_year(p.year, p.month))} {status_b}</div>'
                        f'<div class="pfa-row-sub">Porsi {p.savings_percentage}/{p.reward_percentage}/{p.next_month_buffer_percentage}% '
                        f'| Sisa dilepas {p.rollover_release_percentage}% | Maks tambahan {html.escape(cap_str)}</div>',
                        unsafe_allow_html=True,
                    )
                with pc2:
                    st.markdown(
                        f'<div class="pfa-row-amt">{html.escape(format_rupiah(p.monthly_budget))}/bulan</div>'
                        f'<div class="pfa-row-sub">Budget dasar {html.escape(format_rupiah(p.default_daily_budget))}/hari</div>',
                        unsafe_allow_html=True,
                    )
                with pc3:
                    if st.button(
                        "Edit",
                        key=f"edit_period_row_{p.year}_{p.month:02d}",
                        type="primary" if is_current_edit else "secondary",
                        width="stretch",
                    ):
                        request_period_switch(p.year, p.month)
                        queue_toast(f"Target {format_month_year(p.year, p.month)} siap diubah di formulir atas.")
                        st.rerun()
                with pc4:
                    if st.button(
                        "Hapus",
                        key=f"del_period_row_{p.year}_{p.month:02d}",
                        type="secondary",
                        disabled=p.period_closed,
                        width="stretch",
                        help=(
                            "Bulan tertutup tidak bisa dihapus sebelum dibuka lagi."
                            if p.period_closed
                            else "Hapus target budget bulan ini."
                        ),
                    ):
                        try:
                            service.delete_budget_period(p.year, p.month)
                            remaining = service.list_budget_periods()
                            ny, nm = resolve_default_active_period(remaining, date.today())
                            request_period_switch(ny, nm)
                            queue_toast(f"Target budget {format_month_year(p.year, p.month)} berhasil dihapus.")
                            st.rerun()
                        except ValidationError as exc:
                            st.session_state["settings_period_error"] = str(exc)
                            st.rerun()
    else:
        st.caption("Belum ada target budget bulanan yang tersimpan. Isi formulir di atas lalu klik Simpan Target Budget.")

    with st.expander("Pengaturan Bawaan untuk Bulan Baru", expanded=False):
        settings_map = {s.key: s.value for s in service.list_settings()}
        with st.form("system_settings_form"):
            sc1, sc2 = st.columns(2)
            with sc1:
                def_monthly = st.number_input("Target Bulanan Bawaan (Rp)", min_value=1, value=int(settings_map.get("default_monthly_budget", "3000000")), step=100_000, format="%d")
                def_savings = st.number_input("Porsi Tabungan (%)", min_value=0, max_value=100, value=int(settings_map.get("default_savings_percentage", "80")), step=5, format="%d")
                def_buffer = st.number_input("Porsi Cadangan (%)", min_value=0, max_value=100, value=int(settings_map.get("default_next_month_buffer_percentage", "10")), step=5, format="%d")
            with sc2:
                def_daily = st.number_input("Budget Harian Bawaan (Rp)", min_value=1, value=int(settings_map.get("default_daily_budget", "100000")), step=10_000, format="%d")
                def_reward = st.number_input("Porsi Reward (%)", min_value=0, max_value=100, value=int(settings_map.get("default_reward_percentage", "10")), step=5, format="%d")
                def_max_reward = st.number_input("Batas Maks Reward (Rp)", min_value=0, value=int(settings_map.get("default_maximum_reward", "100000")), step=10_000, format="%d")

            min_adh = st.number_input("Minimal Konsistensi Harian untuk Reward (%)", min_value=0.0, max_value=100.0, value=float(settings_map.get("reward_min_adherence_pct", "80.0")), step=5.0)
            rg1, rg2, rg3 = st.columns(3)
            with rg1:
                def_rollover_pct = st.number_input("Sisa Kemarin Dilepas (%)", min_value=0, max_value=100, value=int(settings_map.get("default_rollover_release_percentage", "100")), step=10, format="%d")
            with rg2:
                def_rollover_cap = st.number_input("Maks Tambahan Harian (Rp)", min_value=0, value=int(settings_map.get("default_max_daily_rollover_cap", "0")), step=25_000, format="%d")
            with rg3:
                def_protected_buf = st.number_input("Tabungan Dikunci (Rp)", min_value=0, value=int(settings_map.get("default_protected_savings_buffer", "0")), step=50_000, format="%d")

            if st.form_submit_button("Simpan Pengaturan Bawaan", type="primary"):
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
                    queue_toast("Pengaturan bawaan berhasil diperbarui.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(f"Belum bisa disimpan: {exc}")

# ==================================================================
# BAGIAN 2: KATEGORI (EDIT & HAPUS PER BARIS)
# ==================================================================
elif active_section == "Kategori":
    all_categories = service.list_categories(active_only=False)

    st.markdown('<div class="pfa-section-title">Tambah Kategori Baru</div>', unsafe_allow_html=True)
    with st.form("add_category_form", clear_on_submit=True, border=True):
        ac1, ac2 = st.columns([3.0, 1.0], vertical_alignment="bottom")
        with ac1:
            new_cat_name = st.text_input(
                "Nama Kategori",
                max_chars=VALIDATION_LIMITS.max_category_name_length,
                placeholder="Contoh: Olahraga, Kopi & Jajan",
            )
        with ac2:
            add_cat_submit = st.form_submit_button("Tambah Kategori", type="primary", width="stretch")
        if add_cat_submit:
            try:
                created = service.create_category(new_cat_name)
                queue_toast(f"Kategori '{created.name}' berhasil ditambahkan.")
                st.rerun()
            except ValidationError as exc:
                st.error(str(exc))

    # Panel edit kategori inline saat klik Edit pada baris kategori
    editing_cat_id = st.session_state.get(EDIT_CAT_STATE_KEY)
    editing_cat = next((c for c in all_categories if c.id == editing_cat_id), None)
    if editing_cat is not None and editing_cat.id is not None:
        with st.container(border=True):
            ch1, ch2 = st.columns([4.0, 1.0], vertical_alignment="center")
            with ch1:
                st.markdown(f"**Edit Kategori: {editing_cat.name}**")
            with ch2:
                if st.button("Tutup", key="settings_close_cat_edit", type="secondary", width="stretch"):
                    st.session_state.pop(EDIT_CAT_STATE_KEY, None)
                    st.rerun()
            with st.form(f"edit_category_form_{editing_cat.id}", border=False):
                ec1, ec2, ec3 = st.columns([2.2, 1.0, 1.2], vertical_alignment="bottom")
                with ec1:
                    upd_cat_name = st.text_input(
                        "Nama Kategori",
                        value=editing_cat.name,
                        max_chars=VALIDATION_LIMITS.max_category_name_length,
                    )
                with ec2:
                    upd_cat_active = st.checkbox("Kategori aktif", value=editing_cat.is_active)
                with ec3:
                    save_cat = st.form_submit_button("Simpan Perubahan", type="primary", width="stretch")
                if save_cat:
                    try:
                        updated = service.update_category(
                            editing_cat.id,
                            name=upd_cat_name,
                            is_active=bool(upd_cat_active),
                        )
                        st.session_state.pop(EDIT_CAT_STATE_KEY, None)
                        queue_toast(f"Kategori '{updated.name}' berhasil diperbarui.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))

    st.markdown('<div class="pfa-section-title">Daftar Kategori Pengeluaran</div>', unsafe_allow_html=True)
    cat_err = st.session_state.pop("settings_cat_error", None)
    if cat_err:
        st.error(cat_err)

    if all_categories:
        for cat in all_categories:
            assert cat.id is not None
            is_editing = st.session_state.get(EDIT_CAT_STATE_KEY) == cat.id
            status_b = (
                badge_html("Aktif", "green") if cat.is_active else badge_html("Nonaktif", "neutral")
            )
            with st.container(border=True):
                rc1, rc2, rc3 = st.columns([3.4, 0.85, 0.85], vertical_alignment="center")
                with rc1:
                    st.markdown(
                        f'<div class="pfa-row-title">{html.escape(cat.name)} {status_b}</div>',
                        unsafe_allow_html=True,
                    )
                with rc2:
                    if st.button(
                        "Sedang Diedit" if is_editing else "Edit",
                        key=f"edit_cat_row_{cat.id}",
                        type="primary" if is_editing else "secondary",
                        width="stretch",
                    ):
                        st.session_state[EDIT_CAT_STATE_KEY] = int(cat.id)
                        st.rerun()
                with rc3:
                    if st.button(
                        "Hapus",
                        key=f"del_cat_row_{cat.id}",
                        type="secondary",
                        width="stretch",
                        help="Bisa dihapus permanen jika belum dipakai di transaksi mana pun.",
                    ):
                        try:
                            service.delete_category(cat.id)
                            if st.session_state.get(EDIT_CAT_STATE_KEY) == cat.id:
                                st.session_state.pop(EDIT_CAT_STATE_KEY, None)
                            queue_toast(f"Kategori '{cat.name}' berhasil dihapus.")
                            st.rerun()
                        except ValidationError as exc:
                            st.session_state["settings_cat_error"] = str(exc)
                            st.rerun()
    else:
        st.caption("Belum ada kategori tersimpan.")

# ==================================================================
# BAGIAN 3: DATA & RESET (RESET KE 0 MODE TRIAL & ISI DATA CONTOH)
# ==================================================================
else:
    st.markdown('<div class="pfa-section-title">Status Penyimpanan</div>', unsafe_allow_html=True)
    if db_backend == "postgres":
        st.markdown(
            note_html("Terhubung ke Mode Cloud (PostgreSQL / Supabase).", "ok"),
            unsafe_allow_html=True,
        )
    else:
        if sandbox_mode == "clean":
            mode_desc = "Mode Pribadi aktif (semua data mulai dari 0, tidak otomatis diisi data contoh)."
        else:
            mode_desc = "Mode Simulasi aktif. Ini masih pakai data contoh, jangan isi data rekening asli dulu."
        st.markdown(
            note_html(f"{mode_desc} File lokal: {db_path.name}.", "info"),
            unsafe_allow_html=True,
        )
        if get_database_url() is not None:
            st.markdown(
                note_html("Format DATABASE_URL belum cocok (harus diawali postgresql://), jadi masih pakai data lokal.", "warn"),
                unsafe_allow_html=True,
            )

    st.markdown('<div class="pfa-section-title">Atur Ulang Data</div>', unsafe_allow_html=True)
    col_zero, col_demo = st.columns(2, gap="large")

    with col_zero:
        with st.container(border=True):
            st.markdown("**Reset ke 0 (Mode Trial)**")
            st.caption(
                "Hapus bersih semua data contoh (akun, saldo awal, transaksi, pemasukan, transfer, "
                "rekonsiliasi, dan target budget) jadi 0. Data tetap 0 meskipun halaman di-refresh."
            )
            if st.session_state.get(CONFIRM_RESET_KEY):
                st.warning("Yakin hapus semua angka jadi 0 sekarang?")
                cy, cn = st.columns(2, gap="small")
                with cy:
                    if st.button(
                        "Ya, Reset Semua ke 0",
                        key="btn_confirm_reset_zero_yes",
                        type="primary",
                        width="stretch",
                        disabled=(db_backend != "sqlite" or not is_safe_dummy),
                    ):
                        try:
                            reset_to_clean_zero(db_path)
                            st.session_state.pop(CONFIRM_RESET_KEY, None)
                            st.session_state.pop(EDIT_CAT_STATE_KEY, None)
                            today = date.today()
                            request_period_switch(today.year, today.month)
                            queue_toast(
                                "Semua angka berhasil di-reset ke 0 (Mode Trial). Data tetap 0 saat refresh."
                            )
                            st.rerun()
                        except PermissionError as exc:
                            st.error(str(exc))
                with cn:
                    if st.button("Batal", key="btn_confirm_reset_zero_no", type="secondary", width="stretch"):
                        st.session_state.pop(CONFIRM_RESET_KEY, None)
                        st.rerun()
            else:
                if st.button(
                    "Reset ke 0 (Mode Trial)",
                    key="btn_start_from_zero",
                    type="primary",
                    width="stretch",
                    disabled=(db_backend != "sqlite" or not is_safe_dummy),
                ):
                    st.session_state[CONFIRM_RESET_KEY] = True
                    st.rerun()

    with col_demo:
        with st.container(border=True):
            st.markdown("**Isi Data Contoh (Mode Simulasi)**")
            st.caption(
                "Muat ulang data contoh (4 bulan, 6 akun, transaksi harian, pemasukan, dan transfer) "
                "buat coba-coba semua fitur aplikasi lagi."
            )
            if st.button(
                "Isi Data Contoh",
                key="btn_load_demo_data",
                type="secondary",
                width="stretch",
                disabled=(db_backend != "sqlite" or not is_safe_dummy),
            ):
                try:
                    res = load_demo_sandbox(db_path, reference_date=ref_date)
                    st.session_state.pop(CONFIRM_RESET_KEY, None)
                    new_periods = service.list_budget_periods()
                    ny, nm = resolve_default_active_period(new_periods, ref_date)
                    request_period_switch(ny, nm)
                    queue_toast(
                        f"Data contoh dimuat: {res['periods_created']} bulan, {res['accounts_created']} akun, "
                        f"dan {res['transactions_created']} transaksi."
                    )
                    st.rerun()
                except PermissionError as exc:
                    st.error(str(exc))

    with st.expander("Lihat Semua Pengaturan Tersimpan", expanded=False):
        all_settings = service.list_settings()
        st.dataframe(
            pd.DataFrame(
                [{"Kunci": s.key, "Nilai": s.value, "Keterangan": s.description} for s in all_settings]
            ),
            width="stretch",
            hide_index=True,
        )
