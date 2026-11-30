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

render_page_header(
    f"Ringkasan Harian & Rollover — {format_month_year(year, month)}",
    "Pantau daily base budget, opening rollover, effective available budget, pengeluaran aktual, dan closing buffer/deficit tiap hari kalender.",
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

c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    render_metric_card("Daily Base Budget", format_rupiah(selected_day.daily_base_budget))
with c2:
    render_metric_card(
        "Opening Rollover",
        format_signed_rupiah(selected_day.opening_rollover),
        "Closing rollover hari sebelumnya",
    )
with c3:
    render_metric_card(
        "Effective Available",
        format_rupiah(selected_day.effective_available_today),
        f"Sebelum batas bulanan: {format_rupiah(selected_day.available_before_monthly_cap)}",
        status_label="Guardrail Aktif" if selected_day.is_monthly_cap_applied else "Normal",
        status_tone="yellow" if selected_day.is_monthly_cap_applied else "green",
    )
with c4:
    render_metric_card(
        "Actual Spending",
        format_rupiah(selected_day.actual_today),
        status_label=selected_day.status_label,
        status_tone=selected_day.status_tone,
    )
with c5:
    render_metric_card(
        "Closing Rollover",
        format_signed_rupiah(selected_day.closing_rollover),
        "Buffer (+) atau Defisit (-) ke besok",
        status_label="Buffer" if selected_day.closing_rollover >= 0 else "Defisit",
        status_tone="green" if selected_day.closing_rollover >= 0 else "red",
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
            "Daily Base": format_rupiah(d.daily_base_budget),
            "Opening Rollover": format_signed_rupiah(d.opening_rollover),
            "Available (Sebelum Cap)": format_rupiah(d.available_before_monthly_cap),
            "Sisa Bulanan Sebelum Hari Ini": format_rupiah(d.monthly_remaining_before_today),
            "Effective Available": format_rupiah(d.effective_available_today),
            "Actual Eligible": format_rupiah(d.actual_today) if d.is_elapsed else "Belum Berjalan",
            "Reward Expense": format_rupiah(d.reward_spending_today),
            "Closing Rollover": format_signed_rupiah(d.closing_rollover) if d.is_elapsed else "-",
            "Guardrail": "Ya (Dibatasi Bulanan)" if d.is_monthly_cap_applied else "Tidak",
            "Status": d.status_label,
        }
    )

st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
