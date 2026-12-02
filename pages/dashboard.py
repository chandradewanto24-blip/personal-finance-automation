"""Halaman Dashboard Utama — Menampilkan 10 metrik inti + 3 visualisasi utama."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.charts import (
    build_category_breakdown_chart,
    build_daily_spending_trend_chart,
    build_weekly_plan_vs_actual_chart,
)
from components.metrics import (
    render_empty_state,
    render_guardrail_alert,
    render_metric_card,
    render_page_header,
)
from components.sidebar import get_active_context
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_pacing_index,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
)

service, year, month, ref_date = get_active_context()
period_obj, is_saved_period = service.get_or_default_budget_period(year, month)
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)

ms = snapshot.monthly_summary
fc = snapshot.forecast
rw = snapshot.reward_evaluation
focus = snapshot.focus_day

period_status_text = {
    "past": "Bulan Selesai",
    "current": "Bulan Berjalan",
    "future": "Bulan Masa Depan",
}.get(ms.period_status, "Aktif")

render_page_header(
    f"Dashboard Kontrol Budget — {format_month_year(year, month)}",
    f"Status periode: {period_status_text} | Tanggal referensi: {format_indonesian_date(ref_date, include_weekday=True)}",
)

if not is_saved_period:
    st.info(
        f"Periode **{format_month_year(year, month)}** belum memiliki pengaturan budget tersimpan. "
        f"Saat ini menampilkan simulasi default ({format_rupiah(period_obj.monthly_budget)}/bulan, "
        f"{format_rupiah(period_obj.default_daily_budget)}/hari). Buka menu **Pengaturan Budget** untuk menyimpan target khusus."
    )

# Tampilkan guardrail jika effective available budget dibatasi oleh sisa budget bulanan atau kontrol rollover Phase 2
if focus is not None and (focus.is_monthly_cap_applied or focus.rollover_guardrail_applied) and focus.guardrail_message:
    render_guardrail_alert(focus.guardrail_message)

# ------------------------------------------------------------------
# BARIS 1: Fokus Harian — 6 Elemen Rollover UX Terpisah
# ------------------------------------------------------------------
day_context_label = (
    f"Hari Ini ({format_indonesian_date(focus.target_date)})"
    if focus and ms.period_status == "current"
    else f"Hari Referensi ({format_indonesian_date(focus.target_date)})"
    if focus
    else "Hari Fokus"
)
st.subheader(f"Ringkasan Harian — {day_context_label}")

if focus is not None:
    d_r1_c1, d_r1_c2, d_r1_c3 = st.columns(3)
    with d_r1_c1:
        render_metric_card(
            "Budget Dasar Harian",
            format_rupiah(focus.daily_base_budget),
            "Alokasi standar harian sebelum penyesuaian rollover",
        )
    with d_r1_c2:
        open_label = (
            "Buffer Positif"
            if focus.opening_rollover > 0
            else "Defisit Bawaan"
            if focus.opening_rollover < 0
            else "Netral"
        )
        open_tone = (
            "green"
            if focus.opening_rollover > 0
            else "red"
            if focus.opening_rollover < 0
            else "neutral"
        )
        open_sub = (
            f"Rollover dilepas ke hari ini: {format_signed_rupiah(focus.usable_opening_rollover)} (guardrail rollover aktif)"
            if focus.rollover_guardrail_applied
            else "Saldo rollover penutupan yang dibawa dari hari sebelumnya"
        )
        render_metric_card(
            "Rollover Awal",
            format_signed_rupiah(focus.opening_rollover),
            open_sub,
            status_label=open_label,
            status_tone=open_tone,
        )
    with d_r1_c3:
        avail_subtitle = (
            f"Budget Dasar {format_rupiah(focus.daily_base_budget)} "
            f"+ Rollover Dilepas {format_signed_rupiah(focus.usable_opening_rollover)}"
        )
        if focus.is_monthly_cap_applied:
            avail_subtitle += (
                f" (dibatasi sisa bulanan dari {format_rupiah(focus.available_before_monthly_cap)})"
            )
        any_guardrail = focus.is_monthly_cap_applied or focus.rollover_guardrail_applied
        render_metric_card(
            "Kapasitas Efektif Hari Ini",
            format_rupiah(focus.effective_available_today),
            avail_subtitle,
            status_label="Guardrail Aktif" if any_guardrail else "Tersedia",
            status_tone=(
                "yellow"
                if any_guardrail
                else "green"
                if focus.effective_available_today >= 0
                else "red"
            ),
        )

    d_r2_c1, d_r2_c2, d_r2_c3 = st.columns(3)
    with d_r2_c1:
        rem_tone = "red" if ms.remaining_budget < 0 else "green"
        rem_label = "Budget Terlampaui" if ms.remaining_budget < 0 else "Sisa Tersedia"
        render_metric_card(
            "Sisa Budget Bulanan",
            format_rupiah(ms.remaining_budget),
            f"Dari monthly budget {format_rupiah(ms.monthly_budget)} (sebelum hari ini: {format_rupiah(focus.monthly_remaining_before_today)})",
            status_label=rem_label,
            status_tone=rem_tone,
        )
    with d_r2_c2:
        actual_sub = (
            f"Reward hari ini: {format_rupiah(focus.reward_spending_today)} | Total kas keluar: {format_rupiah(focus.total_cash_outflow_today)}"
            if focus.reward_spending_today > 0
            else "Pengeluaran budget utama (core expense) pada tanggal fokus"
        )
        render_metric_card(
            "Pengeluaran Hari Ini",
            format_rupiah(focus.actual_today),
            actual_sub,
            status_label=focus.status_label,
            status_tone=focus.status_tone,
        )
    with d_r2_c3:
        roll_type = (
            "Buffer Positif"
            if focus.closing_rollover > 0
            else "Defisit"
            if focus.closing_rollover < 0
            else "Seimbang"
        )
        roll_tone = (
            "green"
            if focus.closing_rollover > 0
            else "red"
            if focus.closing_rollover < 0
            else "neutral"
        )
        render_metric_card(
            "Buffer atau Defisit Penutupan",
            format_signed_rupiah(focus.closing_rollover),
            "Diteruskan sebagai Rollover Awal hari berikutnya",
            status_label=roll_type,
            status_tone=roll_tone,
        )

    st.info(
        "**Catatan Rollover:** Rollover positif menunjukkan kapasitas berdasarkan sisa budget hari sebelumnya, "
        "bukan rekomendasi untuk menghabiskan seluruh nominal tersebut."
    )

# ------------------------------------------------------------------
# BARIS ARUS KAS BULANAN: Outflow (Core + Reward) & Inflow vs Net Cash Flow
# ------------------------------------------------------------------
st.subheader("Ringkasan Arus Kas Bulanan (Inflow vs Outflow)")
co1, co2, co3 = st.columns(3)
with co1:
    render_metric_card(
        "Pengeluaran Budget Utama",
        format_rupiah(ms.core_budget_expense),
        "Pengeluaran reguler yang dinilai terhadap monthly budget & KPI budgeting",
        status_label=snapshot.kpi_report.budget_utilization.status_label,
        status_tone=snapshot.kpi_report.budget_utilization.status_tone,
    )
with co2:
    render_metric_card(
        "Pengeluaran Reward",
        format_rupiah(ms.reward_expense),
        "Pengeluaran kas nyata menggunakan alokasi reward (tidak menurunkan adherence budget utama)",
        status_label="Terpisah dari Core" if ms.reward_expense > 0 else "Belum Ada",
        status_tone="neutral",
    )
with co3:
    render_metric_card(
        "Total Arus Kas Keluar",
        format_rupiah(ms.total_cash_outflow),
        "Formula: Pengeluaran Budget Utama + Pengeluaran Reward (tanpa double counting)",
        status_label="Total Kas Keluar",
        status_tone="neutral",
    )

cf1, cf2, cf3 = st.columns(3)
with cf1:
    render_metric_card(
        "Total Pemasukan Kas (Inflow)",
        format_rupiah(ms.total_cash_inflow),
        f"{len(snapshot.incomes)} catatan pemasukan periode ini (tidak mengubah target budget)",
        status_label="Cash Inflow",
        status_tone="green" if ms.total_cash_inflow > 0 else "neutral",
    )
with cf2:
    net_tone = "green" if ms.net_cash_flow > 0 else "red" if ms.net_cash_flow < 0 else "neutral"
    net_label = "Surplus Kas" if ms.net_cash_flow > 0 else "Defisit Kas" if ms.net_cash_flow < 0 else "Impas"
    render_metric_card(
        "Arus Kas Bersih (Net Cash Flow)",
        format_signed_rupiah(ms.net_cash_flow),
        "Formula: Total Pemasukan Kas − Total Arus Kas Keluar",
        status_label=net_label,
        status_tone=net_tone,
    )
with cf3:
    ledger = snapshot.ledger_summary
    nw_val = format_rupiah(ledger.total_net_worth) if ledger is not None else format_rupiah(0)
    nw_sub = (
        f"Likuid: {format_rupiah(ledger.liquid_balance)} | Tabungan: {format_rupiah(ledger.savings_balance)}"
        if ledger is not None
        else "Aktifkan akun di menu Akun & Saldo"
    )
    render_metric_card(
        "Total Kekayaan Bersih (Ledger)",
        nw_val,
        nw_sub,
        status_label=f"{ledger.active_account_count} Akun Aktif" if ledger else "Ledger",
        status_tone="green" if ledger and ledger.total_net_worth >= 0 else "neutral",
    )

# ------------------------------------------------------------------
# BARIS 2: Bulanan & Pacing (4. Remaining monthly, 5. Budget utilization, 6. Pacing status, 9. Daily adherence)
# ------------------------------------------------------------------
st.subheader("Kesehatan Budget Bulanan & KPI")
c4, c5, c6, c7 = st.columns(4)

with c4:
    rem_tone = "red" if ms.remaining_budget < 0 else "green"
    rem_label = "Budget Terlampaui" if ms.remaining_budget < 0 else "Sisa Tersedia"
    req_limit_note = (
        f"Batas aman sisa {ms.remaining_days} hari: {format_rupiah(ms.required_daily_spending_limit)}/hari"
        if ms.required_daily_spending_limit is not None
        else "Hari terakhir bulan berjalan"
        if ms.period_status == "current"
        else "Periode bulan sudah selesai"
    )
    render_metric_card(
        "Sisa Budget Bulanan",
        format_rupiah(ms.remaining_budget),
        f"Dari {format_rupiah(ms.monthly_budget)} | {req_limit_note}",
        status_label=rem_label,
        status_tone=rem_tone,
    )

with c5:
    render_metric_card(
        "Budget Utilization",
        format_percentage(ms.budget_utilization_pct),
        f"Core terpakai {format_rupiah(ms.core_budget_expense)} | Waktu berjalan {format_percentage(ms.time_elapsed_pct)}",
        status_label=snapshot.kpi_report.budget_utilization.status_label,
        status_tone=snapshot.kpi_report.budget_utilization.status_tone,
    )

with c6:
    render_metric_card(
        "Pacing Status",
        format_pacing_index(ms.pacing_index, empty_label="Belum Dimulai"),
        "Rasio serapan core budget terhadap porsi waktu berjalan",
        status_label=ms.pacing_status_label,
        status_tone=ms.pacing_status_tone,
    )

with c7:
    adh_sub = (
        f"{ms.adherent_days_count} dari {ms.elapsed_days} hari berjalan patuh core budget"
        if ms.elapsed_days > 0
        else "Belum ada hari berjalan pada periode ini"
    )
    render_metric_card(
        "Daily Adherence",
        format_percentage(ms.daily_adherence_pct, empty_label="Belum Dimulai"),
        adh_sub,
        status_label=ms.daily_adherence_status_label,
        status_tone=ms.daily_adherence_status_tone,
    )

# ------------------------------------------------------------------
# BARIS 3: Forecast & Reward (7. Forecast akhir bulan, 8. Projected surplus/deficit, 10. Reward status)
# ------------------------------------------------------------------
c8, c9, c10 = st.columns(3)

with c8:
    render_metric_card(
        "Forecast Akhir Bulan",
        format_rupiah(fc.projected_end_of_month_spending),
        f"Rata-rata core harian: {format_rupiah(fc.average_daily_spending)}/hari ({fc.elapsed_days}/{fc.total_days_in_month} hari)",
        status_label=fc.status_label,
        status_tone=fc.status_tone,
    )

with c9:
    proj_title = "Proyeksi Defisit Akhir Bulan" if fc.is_projected_deficit else "Proyeksi Surplus Akhir Bulan"
    proj_val = (
        f"-{format_rupiah(abs(fc.projected_surplus_or_deficit))}"
        if fc.is_projected_deficit
        else format_signed_rupiah(fc.projected_surplus_or_deficit)
    )
    render_metric_card(
        proj_title,
        proj_val,
        f"Target monthly budget: {format_rupiah(ms.monthly_budget)}",
        status_label="Defisit Diproyeksikan" if fc.is_projected_deficit else "Surplus Diproyeksikan",
        status_tone="red" if fc.is_projected_deficit else "green",
    )

with c10:
    if rw.is_unlocked:
        rw_val = format_rupiah(rw.reward_allowance)
        rw_sub = (
            f"{rw.savings_label}: {format_rupiah(rw.verified_monthly_savings)} | "
            f"Tabungan: {format_rupiah(rw.savings_allocation)} | Buffer: {format_rupiah(rw.next_month_buffer)}"
        )
    else:
        rw_val = format_rupiah(0)
        first_reason = rw.lock_reasons[0] if rw.lock_reasons else "Syarat kelayakan belum terpenuhi."
        rw_sub = f"Alasan terkunci: {first_reason}"
    render_metric_card(
        "Status Reward Bulanan",
        rw_val,
        rw_sub,
        status_label=rw.status_label,
        status_tone=rw.status_tone,
    )

st.divider()

# ------------------------------------------------------------------
# VISUALISASI UTAMA (11. Daily cash outflow trend, 12. Weekly plan vs core vs cash outflow, 13. Category core breakdown)
# ------------------------------------------------------------------
if ms.active_transaction_count == 0:
    render_empty_state(
        f"Belum Ada Transaksi pada {format_month_year(year, month)}",
        "Mulai catat pengeluaran harian melalui menu Catat Pengeluaran, atau muat dummy data di menu Pengaturan & Dummy Data.",
    )

st.plotly_chart(
    build_daily_spending_trend_chart(snapshot.daily_summaries),
    width="stretch",
)
st.caption(
    "Grafik di atas menampilkan **Total Arus Kas Keluar Harian** (batang bertumpuk: **Pengeluaran Budget Utama** + "
    "**Pengeluaran Reward**), dibandingkan terhadap garis **Kapasitas Efektif Hari Ini** dan **Budget Dasar Harian** untuk budget utama."
)

left_col, right_col = st.columns([1.25, 1.0])

with left_col:
    st.plotly_chart(
        build_weekly_plan_vs_actual_chart(snapshot.weekly_summaries),
        width="stretch",
    )
    st.caption(
        "Grafik mingguan membedakan **Pengeluaran Budget Utama (Core)** dari **Total Arus Kas Keluar (Core + Reward)**."
    )

with right_col:
    if snapshot.category_breakdown:
        st.plotly_chart(
            build_category_breakdown_chart(snapshot.category_breakdown),
            width="stretch",
        )
        st.caption(
            "Distribusi kategori hanya mencakup **Pengeluaran Budget Utama (Core Expense)**. "
            f"Pengeluaran Reward ({format_rupiah(ms.reward_expense)}) ditampilkan terpisah pada Ringkasan Arus Kas Keluar."
        )
    else:
        render_empty_state(
            "Belum Ada Distribusi Kategori",
            "Distribusi kategori akan muncul otomatis setelah ada Pengeluaran Budget Utama tercatat pada periode ini.",
        )

if snapshot.category_breakdown:
    with st.expander("Lihat Tabel Rincian Kategori Bulanan", expanded=False):
        cat_df = pd.DataFrame(
            [
                {
                    "Kategori": item.category_name,
                    "Jumlah Transaksi": item.transaction_count,
                    "Total Pengeluaran": format_rupiah(item.total_amount),
                    "Porsi (%)": format_percentage(item.percentage_of_expenses),
                }
                for item in snapshot.category_breakdown
            ]
        )
        st.dataframe(cat_df, width="stretch", hide_index=True)
