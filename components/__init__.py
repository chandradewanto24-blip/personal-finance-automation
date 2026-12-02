"""Komponen UI Streamlit yang digunakan ulang di seluruh halaman aplikasi."""

from components.budget_calendar import (
    CalendarMonthStats,
    build_calendar_weeks_grid,
    classify_calendar_day_status,
    compute_calendar_month_stats,
    format_rupiah_short,
    render_budget_calendar_html,
    render_budget_calendar_panel,
    render_date_detail_panel,
)
from components.charts import (
    build_category_breakdown_chart,
    build_daily_spending_trend_chart,
    build_weekly_plan_vs_actual_chart,
)
from components.metrics import (
    render_empty_state,
    render_guardrail_alert,
    render_metric_card,
    render_note,
    render_page_header,
    render_stat_strip,
    render_status_badge,
    status_badge_html,
)
from components.quick_input import (
    flush_toast,
    queue_toast,
)
from components.sidebar import (
    ensure_app_bootstrapped,
    get_active_context,
    get_backend_label,
    get_service,
    render_shared_sidebar,
)
from components.styles import inject_global_styles

__all__ = [
    "CalendarMonthStats",
    "build_calendar_weeks_grid",
    "classify_calendar_day_status",
    "compute_calendar_month_stats",
    "format_rupiah_short",
    "render_budget_calendar_html",
    "render_budget_calendar_panel",
    "render_date_detail_panel",
    "inject_global_styles",
    "status_badge_html",
    "render_status_badge",
    "render_metric_card",
    "render_note",
    "render_stat_strip",
    "render_guardrail_alert",
    "render_empty_state",
    "render_page_header",
    "build_daily_spending_trend_chart",
    "build_weekly_plan_vs_actual_chart",
    "build_category_breakdown_chart",
    "flush_toast",
    "queue_toast",
    "ensure_app_bootstrapped",
    "get_backend_label",
    "get_service",
    "get_active_context",
    "render_shared_sidebar",
]
