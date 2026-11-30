"""Halaman Ringkasan Bulanan, Monitoring 8 KPI Utama, dan Forecast Akhir Bulan."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.metrics import render_metric_card, render_page_header
from components.sidebar import get_active_context
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_percentage,
    format_rupiah,
    format_signed_rupiah,
)

service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
ms = snapshot.monthly_summary
fc = snapshot.forecast
kpi_list = snapshot.kpi_report.as_list()
pacing_th = service.get_pacing_thresholds()
adh_th = service.get_adherence_thresholds()

render_page_header(
    f"Ringkasan Bulanan, KPI & Forecast — {format_month_year(year, month)}",
    f"Audit lengkap 8 KPI budgeting, laju pengeluaran, batas belanja harian sisa bulan, dan proyeksi akhir bulan per {format_indonesian_date(ref_date)}.",
)

# ------------------------------------------------------------------
# Ringkasan Arus Kas Keluar Bulanan (Core + Reward = Total Arus Kas Keluar)
# ------------------------------------------------------------------
st.subheader("Ringkasan Arus Kas Keluar Bulanan")
o1, o2, o3 = st.columns(3)
with o1:
    render_metric_card(
        "Pengeluaran Budget Utama",
        format_rupiah(ms.core_budget_expense),
        "Masuk penilaian monthly budget, KPI budgeting, dan forecast",
    )
with o2:
    render_metric_card(
        "Pengeluaran Reward",
        format_rupiah(ms.reward_expense),
        "Pengeluaran kas nyata dari alokasi reward (tidak mengurangi adherence budget utama)",
    )
with o3:
    render_metric_card(
        "Total Arus Kas Keluar",
        format_rupiah(ms.total_cash_outflow),
        "Pengeluaran Budget Utama + Pengeluaran Reward (tanpa double counting)",
    )

# ------------------------------------------------------------------
# Ringkasan Bulanan & Required Daily Spending Limit
# ------------------------------------------------------------------
st.subheader("Ringkasan Bulanan & Batas Harian Sisa Bulan")
r1, r2, r3, r4 = st.columns(4)
with r1:
    render_metric_card("Monthly Budget", format_rupiah(ms.monthly_budget), f"Budget Dasar Harian: {format_rupiah(ms.default_daily_budget)}/hari")
with r2:
    render_metric_card(
        "Pengeluaran Budget Utama (to Date)",
        format_rupiah(ms.core_budget_expense),
        f"Sisa budget bulanan: {format_rupiah(ms.remaining_budget)}",
    )
with r3:
    render_metric_card(
        "Average Daily Spending (Core)",
        format_rupiah(ms.average_daily_spending),
        f"Berdasarkan {ms.elapsed_days} hari berjalan dari {ms.total_days_in_month} hari",
    )
with r4:
    req_display = (
        format_rupiah(ms.required_daily_spending_limit)
        if ms.required_daily_spending_limit is not None
        else "Hari Terakhir"
        if ms.period_status == "current"
        else "Bulan Selesai"
    )
    req_sub = (
        f"Batas maksimal per hari untuk sisa {ms.remaining_days} hari agar tidak melebihi budget"
        if ms.remaining_days > 0
        else "Hari terakhir bulan berjalan (tidak ada hari tersisa setelah hari ini)"
        if ms.period_status == "current"
        else "Seluruh hari pada bulan ini telah selesai"
    )
    render_metric_card(
        "Required Daily Spending Limit",
        req_display,
        req_sub,
        status_label="Ketat" if ms.required_daily_spending_limit is not None and ms.required_daily_spending_limit < ms.default_daily_budget else "Aman" if ms.required_daily_spending_limit is not None else "Selesai",
        status_tone="yellow" if ms.required_daily_spending_limit is not None and ms.required_daily_spending_limit < ms.default_daily_budget else "green" if ms.required_daily_spending_limit is not None else "neutral",
    )

# ------------------------------------------------------------------
# Forecast Akhir Bulan
# ------------------------------------------------------------------
st.divider()
st.subheader("Forecast Pengeluaran Akhir Bulan")

f1, f2, f3 = st.columns(3)
with f1:
    render_metric_card(
        "Actual Hingga Tanggal Referensi",
        format_rupiah(fc.actual_to_date),
        f"{fc.elapsed_days} dari {fc.total_days_in_month} hari ({format_percentage(ms.time_elapsed_pct)})",
    )
with f2:
    render_metric_card(
        "Projected End-of-Month Spending",
        format_rupiah(fc.projected_end_of_month_spending),
        "Formula: rata-rata harian × total hari dalam bulan",
        status_label=fc.status_label,
        status_tone=fc.status_tone,
    )
with f3:
    label_surplus = "Projected Deficit" if fc.is_projected_deficit else "Projected Surplus"
    render_metric_card(
        label_surplus,
        format_signed_rupiah(fc.projected_surplus_or_deficit),
        "Formula: monthly_budget - projected_end_of_month_spending",
        status_label="Defisit" if fc.is_projected_deficit else "Surplus",
        status_tone="red" if fc.is_projected_deficit else "green",
    )

st.info(f"**Interpretasi Forecast:** {fc.explanation}")

# ------------------------------------------------------------------
# Tabel Audit 8 KPI Utama
# ------------------------------------------------------------------
st.divider()
st.subheader("Monitoring 8 KPI Budgeting Utama")

kpi_rows = []
for k in kpi_list:
    kpi_rows.append(
        {
            "KPI": k.label,
            "Nilai": k.formatted_value,
            "Status": k.status_label,
            "Penjelasan": k.explanation,
            "Formula": k.formula,
        }
    )
st.dataframe(pd.DataFrame(kpi_rows), width="stretch", hide_index=True)

# ------------------------------------------------------------------
# Referensi Threshold Terpusat
# ------------------------------------------------------------------
with st.expander("Referensi Threshold KPI Aktif (Sumber Konfigurasi Terpusat)", expanded=False):
    t1, t2 = st.columns(2)
    with t1:
        st.markdown("**Threshold Pacing Index**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Rentang Pacing Index": f"<= {pacing_th.ahead_max}", "Label UI": pacing_th.label_ahead, "Warna": "Hijau"},
                    {"Rentang Pacing Index": f"> {pacing_th.ahead_max} dan <= {pacing_th.on_track_max}", "Label UI": pacing_th.label_on_track, "Warna": "Hijau"},
                    {"Rentang Pacing Index": f"> {pacing_th.on_track_max} dan <= {pacing_th.at_risk_max}", "Label UI": pacing_th.label_at_risk, "Warna": "Kuning"},
                    {"Rentang Pacing Index": f"> {pacing_th.at_risk_max}", "Label UI": pacing_th.label_off_track, "Warna": "Merah"},
                ]
            ),
            width="stretch",
            hide_index=True,
        )
    with t2:
        st.markdown("**Threshold Daily & Weekly Adherence**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Rentang Adherence": f">= {adh_th.excellent_min}%", "Label UI": adh_th.label_excellent, "Warna": "Hijau"},
                    {"Rentang Adherence": f">= {adh_th.good_min}% dan < {adh_th.excellent_min}%", "Label UI": adh_th.label_good, "Warna": "Hijau"},
                    {"Rentang Adherence": f">= {adh_th.monitor_min}% dan < {adh_th.good_min}%", "Label UI": adh_th.label_monitor, "Warna": "Kuning"},
                    {"Rentang Adherence": f"< {adh_th.monitor_min}%", "Label UI": adh_th.label_action_needed, "Warna": "Merah"},
                ]
            ),
            width="stretch",
            hide_index=True,
        )
