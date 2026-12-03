"""Komponen UI Streamlit yang dipakai ulang di seluruh halaman aplikasi.

Ekspor dimuat secara lazy lewat `__getattr__` supaya mengimpor satu komponen
tidak menarik modul lain secara berantai atau memicu circular import.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MAP: dict[str, tuple[str, str]] = {
    "CalendarMonthStats": ("components.budget_calendar", "CalendarMonthStats"),
    "build_calendar_weeks_grid": ("components.budget_calendar", "build_calendar_weeks_grid"),
    "classify_calendar_day_status": ("components.budget_calendar", "classify_calendar_day_status"),
    "compute_calendar_month_stats": ("components.budget_calendar", "compute_calendar_month_stats"),
    "format_rupiah_compact_sub": ("components.budget_calendar", "format_rupiah_compact_sub"),
    "format_rupiah_short": ("components.budget_calendar", "format_rupiah_short"),
    "render_budget_calendar_html": ("components.budget_calendar", "render_budget_calendar_html"),
    "render_budget_calendar_panel": ("components.budget_calendar", "render_budget_calendar_panel"),
    "render_date_detail_panel": ("components.budget_calendar", "render_date_detail_panel"),
    "render_interactive_budget_calendar": (
        "components.budget_calendar",
        "render_interactive_budget_calendar",
    ),
    "build_category_breakdown_chart": ("components.charts", "build_category_breakdown_chart"),
    "build_daily_spending_trend_chart": ("components.charts", "build_daily_spending_trend_chart"),
    "build_weekly_plan_vs_actual_chart": ("components.charts", "build_weekly_plan_vs_actual_chart"),
    "render_empty_state": ("components.metrics", "render_empty_state"),
    "render_guardrail_alert": ("components.metrics", "render_guardrail_alert"),
    "render_metric_card": ("components.metrics", "render_metric_card"),
    "render_note": ("components.metrics", "render_note"),
    "render_page_header": ("components.metrics", "render_page_header"),
    "render_stat_strip": ("components.metrics", "render_stat_strip"),
    "render_status_badge": ("components.metrics", "render_status_badge"),
    "status_badge_html": ("components.metrics", "status_badge_html"),
    "flush_toast": ("components.quick_input", "flush_toast"),
    "queue_toast": ("components.quick_input", "queue_toast"),
    "render_section_nav": ("components.section_nav", "render_section_nav"),
    "set_section_nav": ("components.section_nav", "set_section_nav"),
    "ensure_app_bootstrapped": ("components.sidebar", "ensure_app_bootstrapped"),
    "get_active_context": ("components.sidebar", "get_active_context"),
    "get_backend_label": ("components.sidebar", "get_backend_label"),
    "get_service": ("components.sidebar", "get_service"),
    "render_shared_sidebar": ("components.sidebar", "render_shared_sidebar"),
    "request_period_switch": ("components.sidebar", "request_period_switch"),
    "inject_global_styles": ("components.styles", "inject_global_styles"),
}

__all__ = list(_EXPORT_MAP.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORT_MAP.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name)
    return getattr(module, attr_name)

