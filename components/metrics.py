"""Komponen tampilan kartu metrik, badge status berbasis teks+ikon, catatan ringkas, dan empty state."""

from __future__ import annotations

import html

import streamlit as st

from utils.ui_theme import badge_html, note_html, stat_strip_html


def status_badge_html(label: str, tone: str = "neutral") -> str:
    """Menghasilkan HTML badge status dengan ikon, teks eksplisit, dan warna konsisten."""
    return badge_html(label, tone)


def render_status_badge(label: str, tone: str = "neutral") -> None:
    """Menampilkan badge status ke halaman Streamlit."""
    st.markdown(status_badge_html(label, tone), unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str) -> None:
    """Menampilkan header seksi yang seragam, ringkas, dan rapi."""
    markup = (
        '<div class="pfa-page-header">'
        f'<div class="pfa-page-title">{html.escape(title)}</div>'
        f'<p class="pfa-page-subtitle">{html.escape(subtitle)}</p>'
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
    """Menampilkan kartu KPI/metrik dengan angka tabular rapi dan badge status opsional."""
    badge_block = (
        f'<div style="margin-bottom:0.25rem;">{status_badge_html(status_label, status_tone)}</div>'
        if status_label
        else ""
    )
    subtitle_block = (
        f'<div class="pfa-card-subtitle">{html.escape(subtitle)}</div>' if subtitle else ""
    )
    markup = (
        '<div class="pfa-card">'
        f'<div class="pfa-card-label">{html.escape(title)}</div>'
        f'<div class="pfa-card-value">{html.escape(value)}</div>'
        f"{badge_block}"
        f"{subtitle_block}"
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_note(message: str, kind: str = "info") -> None:
    """Catatan satu baris ringkas (info/warn/lock/ok) pengganti banner besar."""
    st.markdown(note_html(message, kind), unsafe_allow_html=True)


def render_stat_strip(tiles: list[tuple[str, str, str, str]]) -> None:
    """Strip statistik responsif: setiap tile berisi (label, nilai, caption, tone)."""
    st.markdown(stat_strip_html(tiles), unsafe_allow_html=True)


def render_guardrail_alert(message: str) -> None:
    """Menampilkan catatan guardrail batas bulanan secara ringkas."""
    markup = (
        '<div class="pfa-guardrail">'
        f"<strong>▲ Guardrail aktif:</strong> {html.escape(message)}"
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)


def render_empty_state(title: str, description: str) -> None:
    """Menampilkan tampilan empty state yang informatif saat data belum tersedia."""
    markup = (
        '<div class="pfa-empty-state">'
        f'<div class="pfa-empty-title">{html.escape(title)}</div>'
        f'<p class="pfa-empty-desc">{html.escape(description)}</p>'
        "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)
