"""Halaman Ringkasan Harian — Audit rollover harian lengkap untuk setiap hari kalender."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.charts import build_daily_spending_trend_chart
from components.metrics import (
    render_guardrail_alert,
    render_metric_card,
    render_page_header,
)
from components.sidebar import get_active_context
from utils.date_utils import INDONESIAN_WEEKDAYS
from utils.formatting import (
    format_indonesian_date,
    format_month_year,
    format_rupiah,
    format_signed_rupiah,
)

service, year, month, ref_date = get_active_context()
snapshot = service.get_dashboard_snapshot(year, month, as_of_date=ref_date)
daily = snapshot.daily_summaries
ms = snapshot.monthly_summary

render_page_header(
    f"Ringkasan Harian & Rollover — {format_month_year(year, month)}",
    "Pantau Budget Dasar Harian, Rollover Awal, Kapasitas Efektif Hari Ini, Sisa Budget Bulanan, Pengeluaran Hari Ini, dan Buffer atau Defisit Penutupan tiap hari kalender.",
)

# Inspektor satu hari yang dipilih pengguna
date_options = [d.target_date for d in daily]
default_idx = 0
if snapshot.focus_day is not None and snapshot.focus_day.target_date in date_options:
    default_idx = date_options.index(snapshot.focus_day.target_date)

selected_date = st.selectbox(
    "Pilih Tanggal untuk Audit Detail",
    options=date_options,
    index=default_idx,
    format_func=lambda d: format_indonesian_date(d, include_weekday=True),
)
selected_day = next(d for d in daily if d.target_date == selected_date)

if selected_day.is_monthly_cap_applied and selected_day.guardrail_message:
    render_guardrail_alert(selected_day.guardrail_message)

# 6 elemen terpisah secara eksplisit sesuai standar Rollover UX
row1_c1, row1_c2, row1_c3 = st.columns(3)
with row1_c1:
    render_metric_card(
        "Budget Dasar Harian",
        format_rupiah(selected_day.daily_base_budget),
        "Alokasi standar harian sebelum rollover",
    )
with row1_c2:
    roll_in_label = (
        "Buffer Positif"
        if selected_day.opening_rollover > 0
        else "Defisit Bawaan"
        if selected_day.opening_rollover < 0
        else "Netral"
    )
    roll_in_tone = (
        "green"
        if selected_day.opening_rollover > 0
        else "red"
        if selected_day.opening_rollover < 0
        else "neutral"
    )
    render_metric_card(
        "Rollover Awal",
        format_signed_rupiah(selected_day.opening_rollover),
        "Saldo rollover penutupan dari hari sebelumnya",
        status_label=roll_in_label,
        status_tone=roll_in_tone,
    )
with row1_c3:
    render_metric_card(
        "Kapasitas Efektif Hari Ini",
        format_rupiah(selected_day.effective_available_today),
        f"Sebelum batas bulanan: {format_rupiah(selected_day.available_before_monthly_cap)}",
        status_label="Guardrail Aktif" if selected_day.is_monthly_cap_applied else "Tersedia",
        status_tone=(
            "yellow"
            if selected_day.is_monthly_cap_applied
            else "green"
            if selected_day.effective_available_today >= 0
            else "red"
        ),
    )

row2_c1, row2_c2, row2_c3 = st.columns(3)
with row2_c1:
    remaining_after_day = (
        selected_day.monthly_remaining_before_today - selected_day.actual_today
    )
    render_metric_card(
        "Sisa Budget Bulanan",
        format_rupiah(remaining_after_day),
        f"Sebelum hari ini: {format_rupiah(selected_day.monthly_remaining_before_today)} | Total sisa periode: {format_rupiah(ms.remaining_budget)}",
        status_label="Budget Terlampaui" if remaining_after_day < 0 else "Sisa Tersedia",
        status_tone="red" if remaining_after_day < 0 else "green",
    )
with row2_c2:
    day_spend_sub = (
        f"Reward: {format_rupiah(selected_day.reward_spending_today)} | Total Kas Keluar: {format_rupiah(selected_day.total_cash_outflow_today)}"
        if selected_day.reward_spending_today > 0
        else "Pengeluaran budget utama (core expense) pada tanggal terpilih"
    )
    render_metric_card(
        "Pengeluaran Hari Ini",
        format_rupiah(selected_day.actual_today),
        day_spend_sub,
        status_label=selected_day.status_label,
        status_tone=selected_day.status_tone,
    )
with row2_c3:
    roll_out_label = (
        "Buffer Positif"
        if selected_day.closing_rollover > 0
        else "Defisit"
        if selected_day.closing_rollover < 0
        else "Seimbang"
    )
    roll_out_tone = (
        "green"
        if selected_day.closing_rollover > 0
        else "red"
        if selected_day.closing_rollover < 0
        else "neutral"
    )
    render_metric_card(
        "Buffer atau Defisit Penutupan",
        format_signed_rupiah(selected_day.closing_rollover),
        "Diteruskan sebagai Rollover Awal hari berikutnya",
        status_label=roll_out_label,
        status_tone=roll_out_tone,
    )

st.info(
    "**Catatan Rollover:** Rollover positif menunjukkan kapasitas berdasarkan sisa budget hari sebelumnya, "
    "bukan rekomendasi untuk menghabiskan seluruh nominal tersebut."
)

st.plotly_chart(build_daily_spending_trend_chart(daily), width="stretch")

st.subheader("Tabel Audit Harian Lengkap")
st.caption(
    "Hari yang sudah berlalu tanpa transaksi dihitung memiliki pengeluaran aktual **Rp0**. "
    "Hari yang belum berjalan ditandai **Belum Berjalan** dan tidak dihitung sebagai completed day."
)

rows = []
for d in daily:
    rows.append(
        {
            "Tanggal": d.target_date.isoformat(),
            "Hari": INDONESIAN_WEEKDAYS[d.target_date.weekday()],
            "Budget Dasar Harian": format_rupiah(d.daily_base_budget),
            "Rollover Awal": format_signed_rupiah(d.opening_rollover),
            "Kapasitas (Sebelum Batas Bulanan)": format_rupiah(d.available_before_monthly_cap),
            "Sisa Budget Bulanan Sebelum Hari Ini": format_rupiah(d.monthly_remaining_before_today),
            "Kapasitas Efektif Hari Ini": format_rupiah(d.effective_available_today),
            "Pengeluaran Budget Utama": format_rupiah(d.actual_today) if d.is_elapsed else "Belum Berjalan",
            "Pengeluaran Reward": format_rupiah(d.reward_spending_today) if d.is_elapsed else "Belum Berjalan",
            "Total Arus Kas Keluar": format_rupiah(d.total_cash_outflow_today) if d.is_elapsed else "Belum Berjalan",
            "Buffer / Defisit Penutupan": format_signed_rupiah(d.closing_rollover) if d.is_elapsed else "-",
            "Guardrail": "Ya (Dibatasi Bulanan)" if d.is_monthly_cap_applied else "Tidak",
            "Status": d.status_label,
        }
    )

st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
