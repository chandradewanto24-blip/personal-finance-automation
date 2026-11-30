"""Halaman Ringkasan Mingguan — Agregasi kalender Senin–Minggu termasuk partial week."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.charts import build_weekly_plan_vs_actual_chart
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
weekly = snapshot.weekly_summaries
ms = snapshot.monthly_summary

render_page_header(
    f"Ringkasan Mingguan (Senin–Minggu) — {format_month_year(year, month)}",
    "Agregasi minggu kalender yang hanya mencakup hari di dalam bulan aktif, termasuk penanganan minggu parsial pada awal dan akhir bulan.",
)

evaluated_weeks = [w for w in weekly if w.completed_days_count > 0]
weeks_on_budget = sum(1 for w in evaluated_weeks if w.variance >= 0)
partial_weeks_count = sum(1 for w in weekly if w.is_partial_week)

c1, c2, c3, c4 = st.columns(4)
with c1:
    render_metric_card(
        "Jumlah Minggu Kalender",
        f"{len(weekly)} Minggu",
        f"Termasuk {partial_weeks_count} minggu parsial dalam bulan aktif",
    )
with c2:
    render_metric_card(
        "Minggu Sesuai Budget",
        f"{weeks_on_budget} / {len(evaluated_weeks)}",
        "Minggu berjalan dengan varians >= Rp0",
        status_label="Terkendali" if weeks_on_budget == len(evaluated_weeks) and evaluated_weeks else "Ada Overspending" if evaluated_weeks else "Belum Dimulai",
        status_tone="green" if weeks_on_budget == len(evaluated_weeks) and evaluated_weeks else "yellow" if evaluated_weeks else "neutral",
    )
with c3:
    render_metric_card(
        "Weekly Adherence (Minggu Terbaru)",
        format_percentage(ms.weekly_adherence_pct, empty_label="Belum Dimulai"),
        "Kepatuhan hari berjalan pada minggu aktif terbaru",
        status_label=ms.weekly_adherence_status_label,
        status_tone=ms.weekly_adherence_status_tone,
    )
with c4:
    render_metric_card(
        "Akumulasi Rollover",
        format_signed_rupiah(ms.accumulated_rollover),
        "Closing rollover terakhir bulan aktif",
        status_label="Buffer" if ms.accumulated_rollover >= 0 else "Defisit",
        status_tone="green" if ms.accumulated_rollover >= 0 else "red",
    )

st.plotly_chart(build_weekly_plan_vs_actual_chart(weekly), width="stretch")

st.subheader("Tabel Akumulasi Mingguan")
rows = []
for w in weekly:
    rows.append(
        {
            "Minggu": f"Minggu {w.week_number}" + (" (Parsial)" if w.is_partial_week else ""),
            "Tanggal Awal": format_indonesian_date(w.start_date),
            "Tanggal Akhir": format_indonesian_date(w.end_date),
            "Hari Berjalan / Total": f"{w.completed_days_count} / {w.days_in_week}",
            "Planned Base Budget": format_rupiah(w.planned_base_budget),
            "Opening Rollover": format_signed_rupiah(w.opening_rollover),
            "Total Available": format_rupiah(w.total_available),
            "Actual Expenses": format_rupiah(w.actual_expenses),
            "Closing Rollover": format_signed_rupiah(w.closing_rollover),
            "Variance": format_signed_rupiah(w.variance),
            "Adherence": format_percentage(w.adherence_percentage, empty_label="Belum Dimulai"),
            "Status Minggu": w.status_label,
        }
    )

st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

st.info(
    "**Catatan Aturan Mingguan:** Minggu kalender menggunakan Senin–Minggu. "
    "Hari dari bulan sebelum atau sesudahnya tidak pernah dimasukkan ke dalam pengeluaran bulan aktif. "
    "`Weekly Variance = Total Available - Actual Expenses`, dan "
    "`Weekly Adherence = (Completed Days dengan Actual <= Effective Available / Completed Days) × 100%`."
)
