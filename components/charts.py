"""Grafik Plotly interaktif untuk tren pengeluaran harian, mingguan, dan kategori."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from models.domain import (
    CategoryBreakdownItem,
    DailyBudgetSummary,
    WeeklyBudgetSummary,
)
from utils.formatting import format_rupiah


def build_daily_spending_trend_chart(
    daily_summaries: list[DailyBudgetSummary],
) -> go.Figure:
    """Grafik tren pengeluaran harian versus daily base budget, effective available, dan closing rollover."""
    rows = []
    for d in daily_summaries:
        rows.append(
            {
                "tanggal": d.target_date.strftime("%d/%m"),
                "actual": d.actual_today if d.is_elapsed else None,
                "daily_base": d.daily_base_budget,
                "effective_available": d.effective_available_today,
                "closing_rollover": d.closing_rollover if d.is_elapsed else None,
                "status": d.status_label,
                "actual_fmt": format_rupiah(d.actual_today) if d.is_elapsed else "Belum berjalan",
                "avail_fmt": format_rupiah(d.effective_available_today),
                "roll_fmt": format_rupiah(d.closing_rollover) if d.is_elapsed else "Belum berjalan",
            }
        )

    df = pd.DataFrame(rows)
    fig = go.Figure()

    # Batang pengeluaran aktual harian
    fig.add_trace(
        go.Bar(
            x=df["tanggal"],
            y=df["actual"],
            name="Pengeluaran Aktual Harian",
            marker_color="#1B6B52",
            opacity=0.88,
            customdata=df[["actual_fmt", "avail_fmt", "roll_fmt", "status"]],
            hovertemplate=(
                "<b>Tanggal %{x}</b><br>"
                "Aktual: %{customdata[0]}<br>"
                "Available Efektif: %{customdata[1]}<br>"
                "Closing Rollover: %{customdata[2]}<br>"
                "Status: %{customdata[3]}<extra></extra>"
            ),
        )
    )

    # Garis Effective Available Budget
    fig.add_trace(
        go.Scatter(
            x=df["tanggal"],
            y=df["effective_available"],
            name="Effective Available Budget",
            mode="lines+markers",
            line={"color": "#0284C7", "width": 2.5},
            marker={"size": 5},
            hovertemplate="Tanggal %{x}<br>Available Efektif: Rp%{y:,.0f}<extra></extra>",
        )
    )

    # Garis Daily Base Budget
    fig.add_trace(
        go.Scatter(
            x=df["tanggal"],
            y=df["daily_base"],
            name="Daily Base Budget",
            mode="lines",
            line={"color": "#64748B", "width": 1.8, "dash": "dash"},
            hovertemplate="Tanggal %{x}<br>Daily Base: Rp%{y:,.0f}<extra></extra>",
        )
    )

    fig.update_layout(
        title="Tren Pengeluaran Harian vs Available Budget",
        xaxis_title="Tanggal (Hari/Bulan)",
        yaxis_title="Nominal (Rupiah)",
        yaxis={"tickprefix": "Rp", "separatethousands": True, "gridcolor": "#E2E8F0"},
        xaxis={"tickangle": -35},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        margin={"l": 16, "r": 16, "t": 60, "b": 40},
        height=390,
        hovermode="x unified",
    )
    return fig


def build_weekly_plan_vs_actual_chart(
    weekly_summaries: list[WeeklyBudgetSummary],
) -> go.Figure:
    """Grafik perbandingan rencana budget mingguan (planned base & total available) vs aktual."""
    labels = []
    planned = []
    available = []
    actual = []
    hover_notes = []

    for w in weekly_summaries:
        partial_tag = " (Parsial)" if w.is_partial_week else ""
        labels.append(
            f"M{w.week_number}: {w.start_date.strftime('%d/%m')}–{w.end_date.strftime('%d/%m')}{partial_tag}"
        )
        planned.append(w.planned_base_budget)
        available.append(w.total_available)
        actual.append(w.actual_expenses)
        hover_notes.append(
            f"Status: {w.status_label} | Varians: {format_rupiah(w.variance)}"
        )

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=labels,
            y=planned,
            name="Planned Base Budget",
            marker_color="#94A3B8",
            hovertemplate="%{x}<br>Planned Base: Rp%{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=available,
            name="Total Available (Termasuk Rollover)",
            marker_color="#0284C7",
            hovertemplate="%{x}<br>Total Available: Rp%{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=actual,
            name="Aktual Pengeluaran",
            marker_color="#1B6B52",
            customdata=hover_notes,
            hovertemplate="%{x}<br>Aktual: Rp%{y:,.0f}<br>%{customdata}<extra></extra>",
        )
    )

    fig.update_layout(
        title="Perbandingan Mingguan: Rencana vs Available vs Aktual (Senin–Minggu)",
        barmode="group",
        xaxis_title="Minggu Kalender",
        yaxis_title="Nominal (Rupiah)",
        yaxis={"tickprefix": "Rp", "separatethousands": True, "gridcolor": "#E2E8F0"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        margin={"l": 16, "r": 16, "t": 60, "b": 40},
        height=380,
    )
    return fig


def build_category_breakdown_chart(
    breakdown: list[CategoryBreakdownItem],
) -> go.Figure:
    """Grafik batang horizontal distribusi pengeluaran bulanan per kategori."""
    ordered = list(reversed(breakdown))
    names = [item.category_name for item in ordered]
    amounts = [item.total_amount for item in ordered]
    texts = [
        f"{format_rupiah(item.total_amount)} ({item.percentage_of_expenses:.1f}%)"
        for item in ordered
    ]

    fig = go.Figure(
        go.Bar(
            x=amounts,
            y=names,
            orientation="h",
            marker_color="#1B6B52",
            text=texts,
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Total: Rp%{x:,.0f}<extra></extra>",
        )
    )

    max_val = max(amounts) if amounts else 0
    fig.update_layout(
        title="Distribusi Pengeluaran Bulanan per Kategori",
        xaxis_title="Total Pengeluaran (Rupiah)",
        yaxis_title="",
        xaxis={
            "tickprefix": "Rp",
            "separatethousands": True,
            "gridcolor": "#E2E8F0",
            "range": [0, max_val * 1.28 if max_val > 0 else 100_000],
        },
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        margin={"l": 16, "r": 24, "t": 55, "b": 40},
        height=max(300, 52 * len(names) + 100),
    )
    return fig
