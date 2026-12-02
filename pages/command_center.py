"""Halaman 1 — Ringkasan & Kalender (Command Center).

Alur visual yang tenang dan langsung dapat ditindaklanjuti:
1. Inline Quick-Input 1 baris di paling atas (`makan siang 35rb bca`).
2. Hero card *Sisa Jatah Hari Ini* + ringkasan cepat kesehatan budget bulan.
3. Kalender Budget Bulanan Interaktif (Sen–Min) lengkap dengan drill-down per tanggal.
4. Strip ringkasan arus kas & kekayaan bersih ledger.
"""

from __future__ import annotations

import streamlit as st

from components.budget_calendar import render_interactive_budget_calendar
from components.quick_input import (
    KIND_LABELS,
    QUICK_INPUT_SAMPLES,
    flush_toast,
    parse_with_service,
    quick_save_callback,
    set_text_callback,
)
from components.sidebar import get_active_context
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_pacing_index,
    format_rupiah,
    format_signed_rupiah,
)
from utils.ui_theme import appbar_html, badge_html, hero_card_html, note_html, stat_strip_html

QUICK_TEXT_KEY = "cc_quick_text"
QUICK_ERROR_KEY = "cc_quick_error"

flush_toast()
service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
ms = snapshot.monthly_summary
focus = snapshot.focus_day
rw = snapshot.reward_evaluation
categories = service.list_categories(active_only=True)
accounts = service.list_accounts(active_only=True)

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
            "Periode sudah dikonfirmasi; mutasi transaksi dikunci."
            if snapshot.budget_period.period_closed
            else "Periode terbuka untuk pencatatan transaksi."
        ),
    ),
    badge_html(f"{ms.active_transaction_count} transaksi", "neutral", icon=False),
]
st.markdown(
    appbar_html(
        f"Ringkasan & Kalender — {format_month_year(year, month)}",
        f"Acuan: {format_indonesian_date(ref_date, include_weekday=True)}",
        pills=header_pills,
    ),
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# 1. Inline Quick-Input 1 baris
# ------------------------------------------------------------------
in_col, btn_col = st.columns([5.2, 1.0], vertical_alignment="bottom")
with in_col:
    raw_quick = st.text_input(
        "Quick-Input Transaksi",
        key=QUICK_TEXT_KEY,
        placeholder='Ketik cepat: "makan siang 35rb bca" • "kopi 45k reward gopay" • "tf bca ke gopay 200rb admin 2500"',
        label_visibility="collapsed",
        help="Parser otomatis mengenali nominal (rb/k/jt), kategori, akun, reward, pemasukan, dan transfer.",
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
        kind_label = "Pengeluaran ★ Reward"
    if parsed.kind == "transfer":
        target = f"{parsed.from_account_name or '?'} → {parsed.to_account_name or '?'}"
    elif parsed.kind == "income":
        target = f"{parsed.income_source or '-'} → {parsed.account_name or 'akun?'}"
    else:
        target = f"{parsed.category_name or 'kategori?'} • {parsed.account_name or 'tanpa akun'}"

    preview_pills = [
        badge_html(kind_label, "teal", icon=False),
        badge_html(format_rupiah(parsed.amount) if parsed.amount else "Nominal?", "neutral", icon=False),
        badge_html(target, "neutral", icon=False),
        badge_html(format_indonesian_date(parsed.entry_date), "neutral", icon=False),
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
                help=f"Isi contoh cepat: {sample_text}",
            )

quick_error = st.session_state.pop(QUICK_ERROR_KEY, None)
if quick_error:
    st.markdown(note_html(f"Belum tersimpan: {quick_error}", "lock"), unsafe_allow_html=True)

# ------------------------------------------------------------------
# 2. Hero Card Sisa Jatah Hari Ini + Kesehatan Budget Bulan
# ------------------------------------------------------------------
hero_col, side_col = st.columns([1.55, 1.0], gap="medium")
with hero_col:
    if focus is not None:
        remaining_today = focus.effective_available_today - focus.actual_today
        is_today = focus.target_date == ref_date
        hero_label = (
            "Sisa Jatah Hari Ini"
            if is_today
            else f"Sisa Jatah — {format_indonesian_date(focus.target_date)}"
        )
        guardrail_active = focus.is_monthly_cap_applied or focus.rollover_guardrail_applied
        badges = badge_html(focus.status_label, focus.status_tone)
        if guardrail_active:
            badges += " " + badge_html(
                "Guardrail Aktif",
                "yellow",
                title=focus.guardrail_message or "Kapasitas harian dibatasi guardrail bulanan/rollover.",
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
                    f"Jatah efektif {format_rupiah(focus.effective_available_today)} − terpakai "
                    f"{format_rupiah(focus.actual_today)} • "
                    f"{format_indonesian_date(focus.target_date, include_weekday=True)}"
                ),
                badge=f"<span>{badges}</span>",
                breakdown=[
                    ("Budget Dasar", format_rupiah(focus.daily_base_budget)),
                    ("Rollover Dilepas", format_signed_rupiah(focus.usable_opening_rollover)),
                    ("Jatah Efektif", format_rupiah(focus.effective_available_today)),
                    ("Terpakai (Core)", format_rupiah(focus.actual_today)),
                ],
                negative=remaining_today < 0,
            ),
            unsafe_allow_html=True,
        )
        if guardrail_active and focus.guardrail_message:
            st.caption(f"▲ {focus.guardrail_message}")
    else:
        st.markdown(
            note_html("Belum ada hari berjalan pada periode ini.", "info"),
            unsafe_allow_html=True,
        )

with side_col:
    req_limit = (
        format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "—"
    )
    reward_value = format_rupiah(rw.reward_allowance) if rw.is_unlocked else "Terkunci"
    pacing_tone = (
        "green"
        if ms.pacing_status_tone == "green"
        else "red"
        if ms.pacing_status_tone == "red"
        else "amber"
    )
    st.markdown(
        stat_strip_html(
            [
                (
                    "Sisa Budget Bulan",
                    format_rupiah(ms.remaining_budget),
                    f"dari {format_rupiah(ms.monthly_budget)}",
                    "red" if ms.remaining_budget < 0 else "teal",
                ),
                (
                    "Batas Aman / Hari",
                    req_limit,
                    f"{ms.remaining_days} hari tersisa" if ms.remaining_days > 0 else "Periode berakhir",
                    "",
                ),
                (
                    "Pacing Index",
                    format_pacing_index(ms.pacing_index, empty_label="—"),
                    ms.pacing_status_label,
                    pacing_tone,
                ),
                (
                    "Reward Bulan Ini",
                    reward_value,
                    rw.status_label,
                    "amber" if rw.is_unlocked else "",
                ),
            ]
        ),
        unsafe_allow_html=True,
    )
    st.caption(
        "Rollover positif menunjukkan kapasitas tersisa dari hari sebelumnya, bukan target untuk dihabiskan."
    )

# ------------------------------------------------------------------
# 3. Kalender Budget Bulanan Interaktif + Drill-Down Tanggal
# ------------------------------------------------------------------
render_interactive_budget_calendar(
    snapshot,
    service,
    year=year,
    month=month,
    reference_date=ref_date,
    categories=categories,
    accounts=accounts,
)

# ------------------------------------------------------------------
# 4. Ringkasan Arus Kas & Saldo Bulan Ini
# ------------------------------------------------------------------
st.markdown('<div class="pfa-section-title">Ringkasan Arus Kas &amp; Saldo</div>', unsafe_allow_html=True)
ledger = snapshot.ledger_summary
st.markdown(
    stat_strip_html(
        [
            ("Core Budget Expense", format_rupiah(ms.core_budget_expense), "Dinilai vs target budget", "teal"),
            ("Reward Expense ★", format_rupiah(ms.reward_expense), "Terpisah dari core budget", "amber"),
            ("Total Cash Outflow", format_rupiah(ms.total_cash_outflow), "Core + Reward (tanpa double count)", ""),
            ("Cash Inflow", format_rupiah(ms.total_cash_inflow), f"{len(snapshot.incomes)} pemasukan", "green"),
            (
                "Net Cash Flow",
                format_signed_rupiah(ms.net_cash_flow),
                "Cash Inflow − Cash Outflow",
                "green" if ms.net_cash_flow > 0 else "red" if ms.net_cash_flow < 0 else "",
            ),
            (
                "Net Worth (Ledger)",
                format_rupiah(ledger.total_net_worth) if ledger else format_rupiah(0),
                f"{ledger.active_account_count} akun aktif" if ledger else "Belum ada akun",
                "teal",
            ),
        ]
    ),
    unsafe_allow_html=True,
)
