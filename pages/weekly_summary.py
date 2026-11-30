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
latest_week_closing_rollover = (
    evaluated_weeks[-1].closing_rollover if evaluated_weeks else 0
)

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
        "Minggu berjalan dengan varians core budget >= Rp0",
        status_label=(
            "Terkendali"
            if weeks_on_budget == len(evaluated_weeks) and evaluated_weeks
            else "Ada Overspending"
            if evaluated_weeks
            else "Belum Dimulai"
        ),
        status_tone=(
            "green"
            if weeks_on_budget == len(evaluated_weeks) and evaluated_weeks
            else "yellow"
            if evaluated_weeks
            else "neutral"
        ),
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
        "Saldo Rollover Akhir Minggu",
        format_signed_rupiah(latest_week_closing_rollover),
        "Closing rollover pada hari berjalan terakhir minggu aktif terbaru (bukan penjumlahan rollover harian)",
        status_label="Buffer Positif" if latest_week_closing_rollover > 0 else "Defisit" if latest_week_closing_rollover < 0 else "Seimbang",
        status_tone="green" if latest_week_closing_rollover > 0 else "red" if latest_week_closing_rollover < 0 else "neutral",
    )

st.plotly_chart(build_weekly_plan_vs_actual_chart(weekly), width="stretch")

st.subheader("Tabel Ringkasan Mingguan (Senin–Minggu)")
rows = []
for w in weekly:
    rows.append(
        {
            "Minggu": f"Minggu {w.week_number}" + (" (Parsial)" if w.is_partial_week else ""),
            "Tanggal Awal": format_indonesian_date(w.start_date),
            "Tanggal Akhir": format_indonesian_date(w.end_date),
            "Hari Berjalan / Total": f"{w.completed_days_count} / {w.days_in_week}",
            "Budget Dasar Mingguan": format_rupiah(w.planned_base_budget),
            "Rollover Awal": format_signed_rupiah(w.opening_rollover),
            "Total Kapasitas": format_rupiah(w.total_available),
            "Pengeluaran Budget Utama": format_rupiah(w.actual_expenses),
            "Pengeluaran Reward": format_rupiah(w.reward_expenses),
            "Total Arus Kas Keluar": format_rupiah(w.total_cash_outflow),
            "Saldo Rollover Akhir Minggu": format_signed_rupiah(w.closing_rollover),
            "Variance (Core)": format_signed_rupiah(w.variance),
            "Adherence": format_percentage(w.adherence_percentage, empty_label="Belum Dimulai"),
            "Status Minggu": w.status_label,
        }
    )

st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

st.info(
    "**Catatan Aturan Mingguan:** Minggu kalender menggunakan Senin–Minggu dan tidak pernah menarik hari dari bulan lain. "
    "**Saldo Rollover Akhir Minggu** adalah nilai closing rollover pada hari berjalan terakhir yang relevan dalam minggu tersebut "
    "(**bukan** penjumlahan seluruh closing rollover harian). "
    "`Weekly Variance = Total Kapasitas - Pengeluaran Budget Utama`, dan "
    "`Total Arus Kas Keluar = Pengeluaran Budget Utama + Pengeluaran Reward`."
)
