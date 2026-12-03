"""Halaman 1: Ringkasan & Kalender.

Tata letak 2 kolom bergaya aplikasi bank digital modern:
- Kolom kiri (sekitar 65%): Catat Cepat 1 baris, kartu utama Sisa Jatah Hari Ini,
  Kalender Budget Bulanan, dan ringkasan arus kas bulan ini.
- Kolom kanan (sekitar 35%): Panel Detail Tanggal yang otomatis terbuka di tanggal hari ini,
  berisi pemilih tanggal ringkas, ringkasan hari itu, daftar transaksi, dan form tambah cepat.
- Saat database masih kosong (mode Mulai dari 0), tampil panduan 3 langkah sederhana di atas.
"""

from __future__ import annotations

import importlib

import streamlit as st

import components.budget_calendar as _budget_calendar

if not hasattr(_budget_calendar, "render_budget_calendar_panel") or not hasattr(
    _budget_calendar, "render_date_detail_panel"
):
    _budget_calendar = importlib.reload(_budget_calendar)

render_budget_calendar_panel = _budget_calendar.render_budget_calendar_panel
render_date_detail_panel = _budget_calendar.render_date_detail_panel

from components.quick_input import (
    KIND_LABELS,
    QUICK_INPUT_SAMPLES,
    flush_toast,
    parse_with_service,
    quick_save_callback,
    set_text_callback,
)
from components.sidebar import get_active_context, request_period_switch
from config.settings import get_database_backend, get_database_path
from database.bootstrap import load_demo_sandbox
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
)
from utils.period_selection import resolve_default_active_period
from utils.ui_theme import (
    appbar_html,
    badge_html,
    hero_card_html,
    note_html,
    onboarding_step_html,
    stat_strip_html,
)

QUICK_TEXT_KEY = "cc_quick_text"
QUICK_ERROR_KEY = "cc_quick_error"

flush_toast()
service, year, month, ref_date = get_active_context()
periods = service.list_budget_periods()
categories = service.list_categories(active_only=True)
accounts = service.list_accounts(active_only=True)
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
ms = snapshot.monthly_summary
focus = snapshot.focus_day
rw = snapshot.reward_evaluation

period_status_text = {
    "past": "Bulan Selesai",
    "current": "Bulan Berjalan",
    "future": "Bulan Mendatang",
}.get(ms.period_status, "Aktif")

header_pills = [
    badge_html(period_status_text, "teal" if ms.period_status == "current" else "neutral", icon=False),
    badge_html(
        "Periode Tertutup" if snapshot.budget_period.period_closed else "Periode Terbuka",
        "neutral" if snapshot.budget_period.period_closed else "green",
        title=(
            "Bulan ini sudah ditutup, jadi catatannya dikunci dulu."
            if snapshot.budget_period.period_closed
            else "Bulan ini masih aktif dan bisa diisi transaksi."
        ),
    ),
    badge_html(f"{ms.active_transaction_count} transaksi", "neutral", icon=False),
]
st.markdown(
    appbar_html(
        f"Ringkasan & Kalender ({format_month_year(year, month)})",
        f"Hari ini: {format_indonesian_date(ref_date, include_weekday=True)}",
        pills=header_pills,
    ),
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# Panduan Awal 3 Langkah saat data masih kosong (Mulai dari 0)
# ------------------------------------------------------------------
has_accounts = len(accounts) > 0
has_periods = len(periods) > 0
has_categories = len(categories) > 0
is_clean_onboarding = (not has_accounts) or (not has_periods)

if is_clean_onboarding and ms.active_transaction_count == 0:
    st.markdown(
        '<div class="pfa-onboard">'
        '<div class="pfa-onboard-title">Selamat datang! Yuk mulai atur keuangan dari 0</div>'
        '<p class="pfa-onboard-sub">Ikuti 3 langkah singkat ini biar saldo akun dan target budget langsung siap dipakai.</p>'
        "</div>",
        unsafe_allow_html=True,
    )
    ob1, ob2, ob3 = st.columns(3, gap="medium")
    with ob1:
        st.markdown(
            onboarding_step_html(
                1,
                "Tambah Akun & Saldo Awal",
                "Masukkan rekening bank, dompet digital, atau uang tunai yang kamu pakai sehari-hari.",
                done=has_accounts,
            ),
            unsafe_allow_html=True,
        )
        if st.button("Buka Dompet & Saldo", key="ob_go_wallets", type="primary" if not has_accounts else "secondary", width="stretch"):
            st.switch_page("pages/wallets_ledger.py")
    with ob2:
        st.markdown(
            onboarding_step_html(
                2,
                "Atur Target Budget Bulanan",
                "Tentukan batas belanja bulanan dan jatah harian sesuai kebutuhanmu.",
                done=has_periods,
            ),
            unsafe_allow_html=True,
        )
        if st.button("Atur Target Budget", key="ob_go_budget", type="primary" if (has_accounts and not has_periods) else "secondary", width="stretch"):
            st.switch_page("pages/settings_hub.py")
    with ob3:
        st.markdown(
            onboarding_step_html(
                3,
                "Sesuaikan Kategori",
                f"Sudah ada {len(categories)} kategori bawaan. Kamu bisa ubah, tambah, atau hapus kapan saja.",
                done=has_accounts and has_periods and has_categories,
            ),
            unsafe_allow_html=True,
        )
        if st.button("Kelola Kategori", key="ob_go_cat", type="secondary", width="stretch"):
            st.switch_page("pages/settings_hub.py")

    if get_database_backend() == "sqlite":
        _, demo_col = st.columns([3.2, 1.0])
        with demo_col:
            if st.button("Atau Isi Data Contoh", key="ob_load_demo", type="tertiary", width="stretch"):
                load_demo_sandbox(get_database_path(), reference_date=ref_date)
                new_periods = service.list_budget_periods()
                ny, nm = resolve_default_active_period(new_periods, ref_date)
                request_period_switch(ny, nm)
                st.session_state["pfa_toast"] = "Data contoh berhasil dimuat."
                st.rerun()

    st.divider()

# ------------------------------------------------------------------
# Tata Letak 2 Kolom: Kiri ~65% (Catat Cepat + Hero + Kalender) | Kanan ~35% (Detail Tanggal)
# ------------------------------------------------------------------
left_col, right_col = st.columns([2.05, 1.0], gap="medium")

with left_col:
    # 1. Catat Cepat 1 baris
    in_col, btn_col = st.columns([4.6, 1.1], vertical_alignment="bottom")
    with in_col:
        raw_quick = st.text_input(
            "Catat Cepat",
            key=QUICK_TEXT_KEY,
            placeholder='Ketik cepat: "makan siang 35rb bca" atau "kopi 45k reward gopay"',
            label_visibility="collapsed",
            help="Tulis nominal (rb/k/jt), catatan, dan nama akun dalam 1 baris.",
        )
    with btn_col:
        st.button(
            "Simpan",
            key="cc_quick_save",
            type="primary",
            width="stretch",
            on_click=quick_save_callback,
            args=(QUICK_TEXT_KEY, QUICK_ERROR_KEY, ref_date),
            disabled=not str(raw_quick).strip(),
        )

    if str(raw_quick).strip():
        parsed = parse_with_service(raw_quick, ref_date)
        kind_label = KIND_LABELS.get(parsed.kind, parsed.kind)
        if parsed.kind == "expense" and parsed.is_reward:
            kind_label = "Pengeluaran Reward"
        if parsed.kind == "transfer":
            target = f"{parsed.from_account_name or '?'} -> {parsed.to_account_name or '?'}"
        elif parsed.kind == "income":
            target = f"{parsed.income_source or '-'} -> {parsed.account_name or 'Pilih akun'}"
        else:
            target = f"{parsed.category_name or 'Pilih kategori'} | {parsed.account_name or 'Tanpa akun'}"

        preview_pills = [
            badge_html(kind_label, "teal", icon=False),
            badge_html(format_rupiah(parsed.amount) if parsed.amount else "Nominal?", "neutral", icon=False),
            badge_html(target, "neutral", icon=False),
            badge_html(
                "Siap disimpan" if parsed.is_ready else "Lengkapi di Transaksi",
                "green" if parsed.is_ready else "yellow",
            ),
        ]
        if parsed.kind == "transfer" and parsed.fee_amount:
            preview_pills.insert(2, badge_html(f"Admin {format_rupiah(parsed.fee_amount)}", "amber", icon=False))
        st.markdown(f'<div class="pfa-cal-pills">{" ".join(preview_pills)}</div>', unsafe_allow_html=True)
        for warn in parsed.warnings[:2]:
            st.markdown(note_html(warn, "warn"), unsafe_allow_html=True)
    else:
        sample_cols = st.columns(len(QUICK_INPUT_SAMPLES))
        for col, (chip_label, sample_text) in zip(sample_cols, QUICK_INPUT_SAMPLES):
            with col:
                st.button(
                    chip_label,
                    key=f"cc_sample_{chip_label}",
                    type="tertiary",
                    on_click=set_text_callback,
                    args=(QUICK_TEXT_KEY, sample_text),
                    help=f"Isi contoh: {sample_text}",
                )

    quick_error = st.session_state.pop(QUICK_ERROR_KEY, None)
    if quick_error:
        st.markdown(note_html(f"Belum tersimpan: {quick_error}", "lock"), unsafe_allow_html=True)

    # 2. Hero Card Sisa Jatah Hari Ini
    if focus is not None:
        remaining_today = focus.effective_available_today - focus.actual_today
        is_today = focus.target_date == ref_date
        hero_label = (
            "Sisa Jatah Hari Ini"
            if is_today
            else f"Sisa Jatah ({format_indonesian_date(focus.target_date)})"
        )
        guardrail_active = focus.is_monthly_cap_applied or focus.rollover_guardrail_applied
        guardrail_text = (
            focus.guardrail_message.replace("Guardrail", "Batas aman").replace("kapasitas", "jatah")
            if focus.guardrail_message
            else "Jatah hari ini dibatasi biar sisa budget bulan ini tetap aman."
        )
        badges = badge_html(focus.status_label, focus.status_tone)
        if guardrail_active:
            badges += " " + badge_html(
                "Batas Aman Aktif",
                "yellow",
                title=guardrail_text,
            )
        st.markdown(
            hero_card_html(
                label=hero_label,
                amount_text=(
                    format_rupiah(remaining_today)
                    if remaining_today >= 0
                    else f"-{format_rupiah(abs(remaining_today))}"
                ),
                subtitle=(
                    f"Jatah {format_rupiah(focus.effective_available_today)} dikurangi terpakai "
                    f"{format_rupiah(focus.actual_today)} | Sisa budget bulan ini {format_rupiah(ms.remaining_budget)}"
                ),
                badge=f"<span>{badges}</span>",
                breakdown=[
                    ("Budget Dasar", format_rupiah(focus.daily_base_budget)),
                    ("Tambahan Kemarin", format_signed_rupiah(focus.usable_opening_rollover)),
                    ("Jatah Hari Ini", format_rupiah(focus.effective_available_today)),
                    ("Terpakai", format_rupiah(focus.actual_today)),
                ],
                negative=remaining_today < 0,
            ),
            unsafe_allow_html=True,
        )
        if guardrail_active and focus.guardrail_message:
            st.caption(f"▲ {guardrail_text}")
    else:
        st.markdown(
            note_html("Bulan yang dipilih belum mulai.", "info"),
            unsafe_allow_html=True,
        )

    # Slot kalender (diisi setelah kolom kanan memilih tanggal agar highlight langsung sinkron)
    calendar_slot = st.container()

    # 4. Ringkasan Bulanan (2 baris x 3 kartu lega, tidak pernah terpotong)
    st.markdown('<div class="pfa-section-title">Ringkasan Bulan Ini</div>', unsafe_allow_html=True)
    ledger = snapshot.ledger_summary
    req_limit = (
        format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "Bulan selesai"
    )
    st.markdown(
        stat_strip_html(
            [
                ("Terpakai dari Budget", format_rupiah(ms.core_budget_expense), f"Dari target {format_rupiah(ms.monthly_budget)}", "teal"),
                ("Pengeluaran Reward ★", format_rupiah(ms.reward_expense), "Di luar jatah harian", "amber"),
                ("Total Pengeluaran", format_rupiah(ms.total_cash_outflow), "Budget + Reward", ""),
                ("Total Pemasukan", format_rupiah(ms.total_cash_inflow), f"{len(snapshot.incomes)} catatan masuk", "green"),
                (
                    "Sisa Kas Bersih",
                    format_signed_rupiah(ms.net_cash_flow),
                    f"Batas aman: {req_limit}",
                    "green" if ms.net_cash_flow > 0 else "red" if ms.net_cash_flow < 0 else "",
                ),
                (
                    "Total Saldo Semua Akun",
                    format_rupiah(ledger.total_net_worth) if ledger else format_rupiah(0),
                    f"{ledger.active_account_count} akun aktif" if ledger else "Belum ada akun",
                    "teal",
                ),
            ],
            columns=3,
        ),
        unsafe_allow_html=True,
    )

with right_col:
    selected_date = render_date_detail_panel(
        snapshot,
        service,
        year=year,
        month=month,
        reference_date=ref_date,
        categories=categories,
        accounts=accounts,
    )

with calendar_slot:
    render_budget_calendar_panel(
        snapshot,
        year=year,
        month=month,
        reference_date=ref_date,
        selected_date=selected_date,
    )
