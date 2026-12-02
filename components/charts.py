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

CHART_FONT: dict[str, object] = {
    "family": "Inter, -apple-system, Segoe UI, Roboto, sans-serif",
    "size": 12,
    "color": "#334155",
}


def build_daily_spending_trend_chart(
    daily_summaries: list[DailyBudgetSummary],
) -> go.Figure:
    """Grafik pengeluaran harian (Budget + Reward) dibandingkan batas harian."""
    rows = []
    for d in daily_summaries:
        rows.append(
            {
                "tanggal": d.target_date.strftime("%d/%m"),
                "core_actual": d.actual_today if d.is_elapsed else None,
                "reward_actual": d.reward_spending_today if d.is_elapsed else None,
                "daily_base": d.daily_base_budget,
                "effective_available": d.effective_available_today if d.is_elapsed else d.daily_base_budget,
                "status": d.status_label,
                "core_fmt": format_rupiah(d.actual_today) if d.is_elapsed else "Belum jalan",
                "reward_fmt": format_rupiah(d.reward_spending_today) if d.is_elapsed else "Belum jalan",
                "outflow_fmt": (
                    format_rupiah(d.total_cash_outflow_today) if d.is_elapsed else "Belum jalan"
                ),
                "avail_fmt": format_rupiah(d.effective_available_today if d.is_elapsed else d.daily_base_budget),
                "roll_fmt": format_rupiah(d.closing_rollover) if d.is_elapsed else "Belum jalan",
            }
        )

    df = pd.DataFrame(rows)
    fig = go.Figure()

    fig.add_trace(
        go.Bar(
            x=df["tanggal"],
            y=df["core_actual"],
            name="Terpakai dari Budget",
            marker_color="#0F766E",
            opacity=0.88,
            customdata=df[["core_fmt", "reward_fmt", "outflow_fmt", "avail_fmt", "roll_fmt", "status"]],
            hovertemplate=(
                "<b>Tanggal %{x}</b><br>"
                "Terpakai dari Budget: %{customdata[0]}<br>"
                "Pengeluaran Reward: %{customdata[1]}<br>"
                "Total Pengeluaran: %{customdata[2]}<br>"
                "Jatah Hari Ini: %{customdata[3]}<br>"
                "Sisa ke Besok: %{customdata[4]}<br>"
                "Status: %{customdata[5]}<extra></extra>"
            ),
        )
    )

    fig.add_trace(
        go.Bar(
            x=df["tanggal"],
            y=df["reward_actual"],
            name="Pengeluaran Reward",
            marker_color="#D97706",
            opacity=0.90,
            hovertemplate="Tanggal %{x}<br>Pengeluaran Reward: Rp%{y:,.0f}<extra></extra>",
        )
    )

    fig.add_trace(
        go.Scatter(
            x=df["tanggal"],
            y=df["effective_available"],
            name="Jatah Harian",
            mode="lines+markers",
            line={"color": "#0284C7", "width": 2.4},
            marker={"size": 5},
            hovertemplate="Tanggal %{x}<br>Jatah Harian: Rp%{y:,.0f}<extra></extra>",
        )
    )

    fig.add_trace(
        go.Scatter(
            x=df["tanggal"],
            y=df["daily_base"],
            name="Budget Dasar Harian",
            mode="lines",
            line={"color": "#94A3B8", "width": 1.8, "dash": "dash"},
            hovertemplate="Tanggal %{x}<br>Budget Dasar: Rp%{y:,.0f}<extra></extra>",
        )
    )

    fig.update_layout(
        title="Tren Pengeluaran Harian vs Jatah Harian",
        barmode="stack",
        xaxis_title="Tanggal",
        yaxis_title="Nominal (Rupiah)",
        yaxis={"tickprefix": "Rp", "separatethousands": True, "gridcolor": "#E2E8F0"},
        xaxis={"tickangle": -35},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        font=CHART_FONT,
        title_font={"size": 14, "color": "#0F172A"},
        margin={"l": 16, "r": 16, "t": 65, "b": 40},
        height=380,
        hovermode="x unified",
    )
    return fig


def build_weekly_plan_vs_actual_chart(
    weekly_summaries: list[WeeklyBudgetSummary],
) -> go.Figure:
    """Grafik perbandingan mingguan: target dasar, jatah mingguan, terpakai, dan total pengeluaran."""
    labels = []
    planned = []
    available = []
    core_actual = []
    total_outflow = []
    hover_notes = []

    for w in weekly_summaries:
        partial_tag = " (Parsial)" if w.is_partial_week else ""
        labels.append(
            f"M{w.week_number}: {w.start_date.strftime('%d/%m')} - {w.end_date.strftime('%d/%m')}{partial_tag}"
        )
        planned.append(w.planned_base_budget)
        available.append(w.total_available)
        core_actual.append(w.actual_expenses)
        total_outflow.append(w.total_cash_outflow)
        hover_notes.append(
            f"Reward: {format_rupiah(w.reward_expenses)} | "
            f"Total Pengeluaran: {format_rupiah(w.total_cash_outflow)} | "
            f"Sisa Akhir Minggu: {format_rupiah(w.closing_rollover)}"
        )

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=labels,
            y=planned,
            name="Target Dasar Mingguan",
            marker_color="#94A3B8",
            hovertemplate="%{x}<br>Target Dasar: Rp%{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=available,
            name="Jatah Mingguan",
            marker_color="#0284C7",
            hovertemplate="%{x}<br>Jatah Mingguan: Rp%{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=core_actual,
            name="Terpakai dari Budget",
            marker_color="#0F766E",
            customdata=hover_notes,
            hovertemplate="%{x}<br>Terpakai dari Budget: Rp%{y:,.0f}<br>%{customdata}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=total_outflow,
            name="Total Pengeluaran",
            marker_color="#D97706",
            hovertemplate="%{x}<br>Total Pengeluaran: Rp%{y:,.0f}<extra></extra>",
        )
    )

    fig.update_layout(
        title="Perbandingan Mingguan (Senin s/d Minggu)",
        barmode="group",
        xaxis_title="Minggu",
        yaxis_title="Nominal (Rupiah)",
        yaxis={"tickprefix": "Rp", "separatethousands": True, "gridcolor": "#E2E8F0"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        font=CHART_FONT,
        title_font={"size": 14, "color": "#0F172A"},
        margin={"l": 16, "r": 16, "t": 65, "b": 40},
        height=370,
    )
    return fig


def build_category_breakdown_chart(
    breakdown: list[CategoryBreakdownItem],
) -> go.Figure:
    """Grafik batang horizontal distribusi pengeluaran budget per kategori."""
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
            marker_color="#0F766E",
            text=texts,
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Terpakai: Rp%{x:,.0f}<extra></extra>",
        )
    )

    max_val = max(amounts) if amounts else 0
    fig.update_layout(
        title="Pengeluaran per Kategori",
        xaxis_title="Total Pengeluaran (Rupiah)",
        yaxis_title="",
        xaxis={
            "tickprefix": "Rp",
            "separatethousands": True,
            "gridcolor": "#E2E8F0",
            "range": [0, max_val * 1.32 if max_val > 0 else 100_000],
        },
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        font=CHART_FONT,
        title_font={"size": 14, "color": "#0F172A"},
        margin={"l": 16, "r": 24, "t": 55, "b": 40},
        height=max(300, 50 * len(names) + 100),
    )
    return fig
