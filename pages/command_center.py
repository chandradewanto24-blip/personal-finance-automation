"""Halaman 1: Ringkasan & Kalender.

Tata letak 2 kolom bergaya aplikasi bank digital modern:
- Tombol cepat Ubah Target Budget & Ubah Saldo Awal Akun langsung di halaman utama.
- Kolom kiri (sekitar 65%): Catat Cepat 1 baris, kartu utama Sisa Jatah Hari Ini,
  Kalender Budget Bulanan, dan ringkasan arus kas bulan ini.
- Kolom kanan (sekitar 35%): Panel Detail Tanggal yang otomatis terbuka di tanggal hari ini,
  berisi pemilih tanggal ringkas, ringkasan 2x2, daftar transaksi, dan form tambah cepat.
- Saat database masih kosong (Mode Trial / Reset ke 0), tampil panduan 3 langkah sederhana di atas.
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
    queue_toast,
    quick_save_callback,
    set_text_callback,
)
from components.sidebar import get_active_context, request_period_switch
from config.settings import (
    ACCOUNT_TYPE_LABELS,
    ALLOWED_ACCOUNT_TYPES,
    VALIDATION_LIMITS,
    get_database_backend,
    get_database_path,
)
from database.bootstrap import load_demo_sandbox
from models.validators import ValidationError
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
QUICK_PANEL_KEY = "cc_quick_panel"

flush_toast()
service, year, month, ref_date = get_active_context()
periods = service.list_budget_periods()
categories = service.list_categories(active_only=True)
accounts = service.list_accounts(active_only=True)
all_accounts = service.list_accounts(active_only=False)
active_period, is_period_saved = service.get_or_default_budget_period(year, month)
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
ms = snapshot.monthly_summary
focus = snapshot.focus_day
sandbox_mode = service.get_sandbox_mode()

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
# Tombol cepat ubah Target Budget & Saldo Awal Akun langsung di halaman utama
# ------------------------------------------------------------------
active_quick_panel = st.session_state.get(QUICK_PANEL_KEY)
qa1, qa2, qa_spacer = st.columns([1.25, 1.35, 2.4], gap="small")
with qa1:
    if st.button(
        "Ubah Target Budget",
        key="cc_toggle_quick_budget",
        type="primary" if active_quick_panel == "budget" else "secondary",
        width="stretch",
    ):
        st.session_state[QUICK_PANEL_KEY] = None if active_quick_panel == "budget" else "budget"
        st.rerun()
with qa2:
    acc_btn_label = "Ubah Saldo Awal Akun" if all_accounts else "+ Tambah Akun & Saldo Awal"
    if st.button(
        acc_btn_label,
        key="cc_toggle_quick_account",
        type="primary" if active_quick_panel == "account" else "secondary",
        width="stretch",
    ):
        st.session_state[QUICK_PANEL_KEY] = None if active_quick_panel == "account" else "account"
        st.rerun()

if active_quick_panel == "budget":
    with st.container(border=True):
        bh1, bh2 = st.columns([4.2, 0.8], vertical_alignment="center")
        with bh1:
            st.markdown(f"**Ubah Cepat Target Budget ({format_month_year(year, month)})**")
        with bh2:
            if st.button("Tutup", key="cc_close_quick_budget", type="secondary", width="stretch"):
                st.session_state.pop(QUICK_PANEL_KEY, None)
                st.rerun()
        if active_period.period_closed:
            st.markdown(
                note_html(
                    "Bulan ini sudah ditutup. Buka lagi di Analitik & Reward kalau mau ubah target.",
                    "lock",
                ),
                unsafe_allow_html=True,
            )
        else:
            with st.form(f"cc_quick_budget_form_{year}_{month:02d}", border=False):
                qb1, qb2, qb3 = st.columns([1.4, 1.4, 1.0], vertical_alignment="bottom")
                with qb1:
                    qb_monthly = st.number_input(
                        "Target Budget Bulanan (Rp)",
                        min_value=1,
                        value=int(active_period.monthly_budget),
                        step=100_000,
                        format="%d",
                    )
                with qb2:
                    qb_daily = st.number_input(
                        "Budget Dasar Harian (Rp)",
                        min_value=1,
                        value=int(active_period.default_daily_budget),
                        step=10_000,
                        format="%d",
                    )
                with qb3:
                    qb_save = st.form_submit_button("Simpan Target", type="primary", width="stretch")
                if qb_save:
                    try:
                        saved_p = service.save_budget_period(
                            year=year,
                            month=month,
                            monthly_budget=int(qb_monthly),
                            default_daily_budget=int(qb_daily),
                            savings_percentage=int(active_period.savings_percentage),
                            reward_percentage=int(active_period.reward_percentage),
                            next_month_buffer_percentage=int(active_period.next_month_buffer_percentage),
                            maximum_reward=int(active_period.maximum_reward),
                            rollover_release_percentage=int(active_period.rollover_release_percentage),
                            max_daily_rollover_cap=active_period.max_daily_rollover_cap,
                            protected_savings_buffer=int(active_period.protected_savings_buffer),
                        )
                        st.session_state.pop(QUICK_PANEL_KEY, None)
                        request_period_switch(saved_p.year, saved_p.month)
                        queue_toast(
                            f"Target {format_month_year(saved_p.year, saved_p.month)} diperbarui jadi "
                            f"{format_rupiah(saved_p.monthly_budget)}/bulan."
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Belum bisa disimpan: {exc}")

elif active_quick_panel == "account":
    with st.container(border=True):
        ah1, ah2 = st.columns([4.2, 0.8], vertical_alignment="center")
        with ah1:
            st.markdown(
                "**Ubah Cepat Saldo Awal Akun**" if all_accounts else "**Tambah Akun & Saldo Awal**"
            )
        with ah2:
            if st.button("Tutup", key="cc_close_quick_account", type="secondary", width="stretch"):
                st.session_state.pop(QUICK_PANEL_KEY, None)
                st.rerun()
        if all_accounts:
            acc_pick_map = {
                f"{a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)} | saldo {format_rupiah(a.current_balance)})": a
                for a in all_accounts
                if a.id is not None
            }
            # Pemilih akun berada di luar form agar input form langsung berganti saat pilih akun lain
            chosen_label = st.selectbox(
                "Pilih Akun",
                options=list(acc_pick_map.keys()),
                key="cc_quick_acc_select",
            )
            chosen_acc = acc_pick_map[chosen_label]
            assert chosen_acc.id is not None
            with st.form(f"cc_quick_acc_form_{chosen_acc.id}", border=False):
                qa_c1, qa_c2, qa_c3, qa_c4 = st.columns([1.3, 1.1, 1.2, 0.9], vertical_alignment="bottom")
                with qa_c1:
                    qa_name = st.text_input(
                        "Nama Akun",
                        value=chosen_acc.name,
                        max_chars=VALIDATION_LIMITS.max_account_name_length,
                    )
                with qa_c2:
                    t_opts = list(ALLOWED_ACCOUNT_TYPES)
                    qa_type = st.selectbox(
                        "Jenis Akun",
                        options=t_opts,
                        index=t_opts.index(chosen_acc.account_type) if chosen_acc.account_type in t_opts else 0,
                        format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
                    )
                with qa_c3:
                    qa_initial = st.text_input("Saldo Awal (Rp)", value=str(chosen_acc.initial_balance))
                with qa_c4:
                    qa_save = st.form_submit_button("Simpan Saldo", type="primary", width="stretch")
                if qa_save:
                    try:
                        updated_a = service.update_account(
                            chosen_acc.id,
                            name=qa_name,
                            account_type=qa_type,
                            initial_balance=qa_initial,  # type: ignore[arg-type]
                            is_active=chosen_acc.is_active,
                        )
                        st.session_state.pop(QUICK_PANEL_KEY, None)
                        queue_toast(
                            f"Saldo awal '{updated_a.name}' diubah (saldo sekarang {format_rupiah(updated_a.current_balance)})."
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Belum bisa disimpan: {exc}")
        else:
            with st.form("cc_quick_add_first_acc_form", border=False):
                na1, na2, na3, na4 = st.columns([1.3, 1.1, 1.2, 0.9], vertical_alignment="bottom")
                with na1:
                    na_name = st.text_input(
                        "Nama Akun",
                        placeholder="Contoh: Bank BCA",
                        max_chars=VALIDATION_LIMITS.max_account_name_length,
                    )
                with na2:
                    na_type = st.selectbox(
                        "Jenis Akun",
                        options=list(ALLOWED_ACCOUNT_TYPES),
                        format_func=lambda t: ACCOUNT_TYPE_LABELS.get(t, t),
                    )
                with na3:
                    na_bal = st.text_input("Saldo Awal (Rp)", value="0")
                with na4:
                    na_save = st.form_submit_button("Tambah Akun", type="primary", width="stretch")
                if na_save:
                    try:
                        created_a = service.create_account(
                            name=na_name,
                            account_type=na_type,
                            initial_balance=na_bal or 0,  # type: ignore[arg-type]
                        )
                        st.session_state.pop(QUICK_PANEL_KEY, None)
                        queue_toast(
                            f"Akun '{created_a.name}' ditambahkan dengan saldo {format_rupiah(created_a.initial_balance)}."
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"Belum bisa disimpan: {exc}")

# ------------------------------------------------------------------
# Panduan Awal 3 Langkah saat data masih kosong (Mode Trial / Mulai dari 0)
# ------------------------------------------------------------------
has_accounts = len(accounts) > 0
has_periods = len(periods) > 0
has_categories = len(categories) > 0
is_clean_onboarding = (not has_accounts) or (not has_periods)
is_trial_zero = sandbox_mode == "clean" and not is_period_saved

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
                queue_toast("Data contoh berhasil dimuat.")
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
    if is_trial_zero:
        st.markdown(
            hero_card_html(
                label="Sisa Jatah Hari Ini",
                amount_text=format_rupiah(0),
                subtitle="Target budget bulan ini masih Rp0. Klik 'Ubah Target Budget' di atas untuk mulai.",
                badge=badge_html("Belum Diatur", "yellow"),
                breakdown=[
                    ("Budget Dasar", format_rupiah(0)),
                    ("Tambahan Kemarin", format_rupiah(0)),
                    ("Jatah Hari Ini", format_rupiah(0)),
                    ("Terpakai", format_rupiah(ms.core_budget_expense)),
                ],
                negative=False,
            ),
            unsafe_allow_html=True,
        )
    elif focus is not None:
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
    target_caption = (
        "Target belum diatur"
        if is_trial_zero
        else f"Dari target {format_rupiah(ms.monthly_budget)}"
    )
    req_limit = (
        "Belum diatur"
        if is_trial_zero
        else format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "Bulan selesai"
    )
    st.markdown(
        stat_strip_html(
            [
                ("Terpakai dari Budget", format_rupiah(ms.core_budget_expense), target_caption, "teal"),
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
        is_trial_zero=is_trial_zero,
    )

with calendar_slot:
    render_budget_calendar_panel(
        snapshot,
        year=year,
        month=month,
        reference_date=ref_date,
        selected_date=selected_date,
        is_trial_zero=is_trial_zero,
    )
