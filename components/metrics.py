"""Komponen tampilan kartu metrik, badge status berbasis teks+ikon, guardrail, dan empty state."""

from __future__ import annotations

import html

import streamlit as st

_TONE_ICON: dict[str, str] = {
    "green": "✓",
    "yellow": "▲",
    "red": "✕",
    "neutral": "●",
}


def status_badge_html(label: str, tone: str = "neutral") -> str:
    """Menghasilkan HTML badge status dengan ikon, teks eksplisit, dan warna konsisten."""
    safe_tone = tone if tone in _TONE_ICON else "neutral"
    icon = _TONE_ICON[safe_tone]
    safe_label = html.escape(label)
    return (
        f'<span class="pfa-badge pfa-badge-{safe_tone}">'
        f"<span>{icon}</span><span>{safe_label}</span>"
        f"</span>"
    )


def render_status_badge(label: str, tone: str = "neutral") -> None:
    """Menampilkan badge status ke halaman Streamlit."""
    st.markdown(status_badge_html(label, tone), unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str) -> None:
    """Menampilkan header halaman yang seragam dan rapi."""
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    markup = (
        '<div class="pfa-page-header">'
        f'<h1 class="pfa-page-title">{safe_title}</h1>'
        f'<p class="pfa-page-subtitle">{safe_subtitle}</p>'
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_metric_card(
    title: str,
    value: str,
    subtitle: str = "",
    *,
    status_label: str | None = None,
    status_tone: str = "neutral",
) -> None:
    """Menampilkan kartu KPI/metrik dengan format rupiah/angka rapi dan badge status opsional."""
    safe_title = html.escape(title)
    safe_value = html.escape(value)
    badge_block = (
        f'<div style="margin-bottom:0.3rem;">{status_badge_html(status_label, status_tone)}</div>'
        if status_label
        else ""
    )
    subtitle_block = (
        f'<div class="pfa-card-subtitle">{html.escape(subtitle)}</div>' if subtitle else ""
    )

    markup = (
        '<div class="pfa-card">'
        f'<div class="pfa-card-label">{safe_title}</div>'
        f'<div class="pfa-card-value">{safe_value}</div>'
        f"{badge_block}"
        f"{subtitle_block}"
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_guardrail_alert(message: str) -> None:
    """Menampilkan kotak peringatan guardrail batas bulanan yang jelas."""
    safe_msg = html.escape(message)
    markup = (
        '<div class="pfa-guardrail">'
        f"<strong>▲ Perhatian Guardrail Budget:</strong> {safe_msg}"
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_empty_state(title: str, description: str) -> None:
    """Menampilkan tampilan empty state yang informatif saat data belum tersedia."""
    safe_title = html.escape(title)
    safe_desc = html.escape(description)
    markup = (
        '<div class="pfa-empty-state">'
        f'<div class="pfa-empty-title">{safe_title}</div>'
        f'<p class="pfa-empty-desc">{safe_desc}</p>'
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)
