"""Design system UI/UX — token warna fintech yang tenang, CSS global, dan helper HTML ringkas.

Seluruh helper HTML di modul ini dibangun TANPA indentasi awal dan TANPA baris kosong,
karena `st.markdown(..., unsafe_allow_html=True)` mengikuti aturan CommonMark: HTML
berindentasi setelah baris kosong akan berubah menjadi blok kode (`<pre><code>`).
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence

# ---------------------------------------------------------------------------
# Token warna (palet fintech tenang)
# ---------------------------------------------------------------------------
COLOR_BACKGROUND = "#F8FAFC"
COLOR_SURFACE = "#FFFFFF"
COLOR_BORDER = "#E2E8F0"
COLOR_PRIMARY = "#0F766E"
COLOR_PRIMARY_SOFT = "#CCFBF1"
COLOR_TEXT = "#0F172A"
COLOR_TEXT_MUTED = "#64748B"
COLOR_POSITIVE = "#047857"
COLOR_POSITIVE_SOFT = "#ECFDF5"
COLOR_WARNING = "#B45309"
COLOR_WARNING_SOFT = "#FFFBEB"
COLOR_NEGATIVE = "#BE123C"
COLOR_NEGATIVE_SOFT = "#FFF1F2"
COLOR_REWARD = "#D97706"
COLOR_INFO = "#0284C7"
COLOR_NEUTRAL = "#94A3B8"

THEME_TOKENS: dict[str, str] = {
    "background": COLOR_BACKGROUND,
    "surface": COLOR_SURFACE,
    "border": COLOR_BORDER,
    "primary": COLOR_PRIMARY,
    "primary_soft": COLOR_PRIMARY_SOFT,
    "text": COLOR_TEXT,
    "text_muted": COLOR_TEXT_MUTED,
    "positive": COLOR_POSITIVE,
    "warning": COLOR_WARNING,
    "negative": COLOR_NEGATIVE,
    "reward": COLOR_REWARD,
    "info": COLOR_INFO,
    "neutral": COLOR_NEUTRAL,
}

# Ikon tekstual agar status tidak hanya dibedakan lewat warna (aksesibilitas)
TONE_ICONS: dict[str, str] = {
    "green": "✓",
    "yellow": "▲",
    "red": "✕",
    "neutral": "●",
    "teal": "◆",
    "amber": "★",
}

ACCOUNT_TYPE_ICONS: dict[str, str] = {
    "bank": "🏦",
    "ewallet": "📱",
    "cash": "💵",
    "savings": "🐷",
    "reward_wallet": "🎁",
}

GLOBAL_CSS = """
<style>
:root {
--pfa-bg: #F8FAFC;
--pfa-surface: #FFFFFF;
--pfa-border: #E2E8F0;
--pfa-primary: #0F766E;
--pfa-primary-soft: #CCFBF1;
--pfa-text: #0F172A;
--pfa-muted: #64748B;
--pfa-pos: #047857;
--pfa-pos-soft: #ECFDF5;
--pfa-warn: #B45309;
--pfa-warn-soft: #FFFBEB;
--pfa-neg: #BE123C;
--pfa-neg-soft: #FFF1F2;
--pfa-reward: #D97706;
}
.block-container {
padding-top: 1.4rem;
padding-bottom: 3rem;
max-width: 1360px;
}
/* Angka rupiah selalu tabular agar kolom rapi */
.pfa-num, [data-testid="stMetricValue"], [data-testid="stDataFrame"], .pfa-card-value,
.pfa-hero-amount, .pfa-cal-cell, .pfa-acc-balance, .pfa-stat-value {
font-variant-numeric: tabular-nums;
font-feature-settings: "tnum" 1;
}
/* Tabs modern */
.stTabs [data-baseweb="tab-list"] {
gap: 0.25rem;
border-bottom: 1px solid var(--pfa-border);
}
.stTabs [data-baseweb="tab"] {
padding: 0.55rem 0.9rem;
font-weight: 600;
color: var(--pfa-muted);
border-radius: 0.5rem 0.5rem 0 0;
}
.stTabs [aria-selected="true"] {
color: var(--pfa-primary) !important;
background: rgba(15, 118, 110, 0.06);
}
/* App bar ringkas */
.pfa-appbar {
display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
gap: 0.6rem; margin-bottom: 0.4rem;
}
.pfa-appbar-title { font-size: 1.35rem; font-weight: 750; color: var(--pfa-text); margin: 0; letter-spacing: -0.01em; }
.pfa-appbar-sub { font-size: 0.86rem; color: var(--pfa-muted); margin: 0.1rem 0 0 0; }
.pfa-appbar-pills { display: flex; gap: 0.4rem; flex-wrap: wrap; }
/* Header seksi */
.pfa-page-header { margin: 0.2rem 0 0.9rem 0; }
.pfa-page-title { font-size: 1.15rem; font-weight: 700; color: var(--pfa-text); margin: 0; line-height: 1.3; }
.pfa-page-subtitle { font-size: 0.86rem; color: var(--pfa-muted); margin: 0.2rem 0 0 0; }
.pfa-section-title { font-size: 1.0rem; font-weight: 700; color: var(--pfa-text); margin: 1.1rem 0 0.5rem 0; }
/* Kartu metrik */
.pfa-card {
background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 12px;
padding: 0.85rem 1rem; margin-bottom: 0.7rem; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); height: 100%;
}
.pfa-card-label { font-size: 0.74rem; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; color: var(--pfa-muted); margin-bottom: 0.3rem; }
.pfa-card-value { font-size: 1.32rem; font-weight: 750; color: var(--pfa-text); margin-bottom: 0.3rem; line-height: 1.2; }
.pfa-card-subtitle { font-size: 0.8rem; color: var(--pfa-muted); margin-top: 0.2rem; line-height: 1.35; }
/* Badge status (ikon + teks + warna) */
.pfa-badge {
display: inline-flex; align-items: center; gap: 0.28rem; padding: 0.14rem 0.55rem; border-radius: 999px;
font-size: 0.74rem; font-weight: 650; line-height: 1.25; border: 1px solid transparent; white-space: nowrap;
}
.pfa-badge-green { background: #ECFDF5; color: #065F46; border-color: #A7F3D0; }
.pfa-badge-yellow { background: #FFFBEB; color: #92400E; border-color: #FDE68A; }
.pfa-badge-red { background: #FFF1F2; color: #9F1239; border-color: #FECDD3; }
.pfa-badge-neutral { background: #F1F5F9; color: #334155; border-color: #CBD5E1; }
.pfa-badge-teal { background: #F0FDFA; color: #0F766E; border-color: #99F6E4; }
.pfa-badge-amber { background: #FFF7ED; color: #B45309; border-color: #FED7AA; }
/* Hero card Sisa Jatah Hari Ini */
.pfa-hero {
background: linear-gradient(135deg, #0F766E 0%, #115E59 60%, #134E4A 100%);
color: #F0FDFA; border-radius: 16px; padding: 1.15rem 1.3rem; box-shadow: 0 8px 24px rgba(15, 118, 110, 0.18);
margin-bottom: 0.8rem;
}
.pfa-hero-top { display: flex; justify-content: space-between; align-items: center; gap: 0.6rem; flex-wrap: wrap; }
.pfa-hero-label { font-size: 0.8rem; font-weight: 650; letter-spacing: 0.05em; text-transform: uppercase; color: #99F6E4; }
.pfa-hero-amount { font-size: 2.3rem; font-weight: 800; line-height: 1.1; margin: 0.35rem 0 0.2rem 0; letter-spacing: -0.02em; color: #FFFFFF; }
.pfa-hero-amount.pfa-neg { color: #FECDD3; }
.pfa-hero-sub { font-size: 0.84rem; color: #CCFBF1; }
.pfa-hero-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.5rem; margin-top: 0.85rem; }
.pfa-hero-item { background: rgba(255, 255, 255, 0.09); border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 10px; padding: 0.45rem 0.6rem; }
.pfa-hero-item-label { font-size: 0.7rem; color: #99F6E4; text-transform: uppercase; letter-spacing: 0.04em; }
.pfa-hero-item-value { font-size: 0.98rem; font-weight: 700; color: #FFFFFF; font-variant-numeric: tabular-nums; }
.pfa-hero .pfa-badge { background: rgba(255, 255, 255, 0.92); }
/* Strip statistik ringkas */
.pfa-stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0.55rem; margin: 0.3rem 0 0.8rem 0; }
.pfa-stat { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 12px; padding: 0.6rem 0.75rem; }
.pfa-stat-label { font-size: 0.72rem; color: var(--pfa-muted); font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; }
.pfa-stat-value { font-size: 1.08rem; font-weight: 750; color: var(--pfa-text); margin-top: 0.15rem; }
.pfa-stat-caption { font-size: 0.74rem; color: var(--pfa-muted); margin-top: 0.1rem; }
.pfa-stat.pfa-tone-green .pfa-stat-value { color: var(--pfa-pos); }
.pfa-stat.pfa-tone-red .pfa-stat-value { color: var(--pfa-neg); }
.pfa-stat.pfa-tone-amber .pfa-stat-value { color: var(--pfa-reward); }
.pfa-stat.pfa-tone-teal .pfa-stat-value { color: var(--pfa-primary); }
/* Kartu akun */
.pfa-acc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 0.65rem; margin: 0.4rem 0 1rem 0; }
.pfa-acc-card { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 14px; padding: 0.8rem 0.9rem; position: relative; }
.pfa-acc-card.pfa-inactive { opacity: 0.55; }
.pfa-acc-head { display: flex; align-items: center; justify-content: space-between; gap: 0.4rem; }
.pfa-acc-name { font-weight: 700; color: var(--pfa-text); font-size: 0.95rem; }
.pfa-acc-icon { font-size: 1.15rem; }
.pfa-acc-balance { font-size: 1.28rem; font-weight: 800; color: var(--pfa-text); margin: 0.45rem 0 0.15rem 0; }
.pfa-acc-sub { font-size: 0.75rem; color: var(--pfa-muted); }
.pfa-acc-card.pfa-type-bank { border-top: 3px solid #0284C7; }
.pfa-acc-card.pfa-type-ewallet { border-top: 3px solid #7C3AED; }
.pfa-acc-card.pfa-type-cash { border-top: 3px solid #64748B; }
.pfa-acc-card.pfa-type-savings { border-top: 3px solid #0F766E; }
.pfa-acc-card.pfa-type-reward_wallet { border-top: 3px solid #D97706; }
/* Langkah visual (import CSV) */
.pfa-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.5rem; margin: 0.3rem 0 0.9rem 0; }
.pfa-step { border: 1px solid var(--pfa-border); background: var(--pfa-surface); border-radius: 12px; padding: 0.55rem 0.75rem; font-size: 0.82rem; color: var(--pfa-muted); }
.pfa-step b { color: var(--pfa-text); }
.pfa-step.pfa-step-active { border-color: var(--pfa-primary); background: #F0FDFA; color: #115E59; }
.pfa-step.pfa-step-done { border-color: #A7F3D0; background: #ECFDF5; color: #065F46; }
/* Empty state */
.pfa-empty-state { background: var(--pfa-surface); border: 1px dashed #CBD5E1; border-radius: 12px; padding: 1.4rem 1.2rem; text-align: center; margin: 0.6rem 0; }
.pfa-empty-title { font-size: 1rem; font-weight: 700; color: var(--pfa-text); margin-bottom: 0.25rem; }
.pfa-empty-desc { font-size: 0.86rem; color: var(--pfa-muted); margin: 0; }
/* Catatan ringkas pengganti banner besar */
.pfa-note { display: flex; gap: 0.45rem; align-items: flex-start; font-size: 0.8rem; color: var(--pfa-muted); background: #F8FAFC; border: 1px solid var(--pfa-border); border-radius: 10px; padding: 0.45rem 0.65rem; margin: 0.3rem 0 0.7rem 0; }
.pfa-note.pfa-note-warn { background: #FFFBEB; border-color: #FDE68A; color: #92400E; }
.pfa-note.pfa-note-lock { background: #FFF1F2; border-color: #FECDD3; color: #9F1239; }
.pfa-note.pfa-note-ok { background: #ECFDF5; border-color: #A7F3D0; color: #065F46; }
/* Guardrail (legacy, dipertahankan untuk kompatibilitas) */
.pfa-guardrail { background: #FFFBEB; border: 1px solid #FDE68A; border-radius: 10px; padding: 0.5rem 0.75rem; color: #92400E; font-size: 0.82rem; margin: 0.4rem 0 0.8rem 0; }
/* Sidebar */
.pfa-env-pill { background: #F0FDFA; border: 1px solid #99F6E4; color: #115E59; border-radius: 999px; padding: 0.25rem 0.7rem; font-size: 0.74rem; font-weight: 650; display: inline-block; margin: 0.2rem 0 0.6rem 0; }
.pfa-brand { font-weight: 800; font-size: 1.05rem; color: var(--pfa-text); margin-bottom: 0.1rem; }
.pfa-brand-sub { font-size: 0.76rem; color: var(--pfa-muted); margin-bottom: 0.6rem; }
/* ---------------- Kalender Budget Bulanan ---------------- */
.pfa-cal-wrap { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 16px; padding: 0.75rem; }
.pfa-cal { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 0.4rem; }
.pfa-cal-head { font-size: 0.72rem; font-weight: 700; color: var(--pfa-muted); text-transform: uppercase; letter-spacing: 0.05em; text-align: center; padding: 0.2rem 0; }
.pfa-cal-cell { min-height: 104px; border: 1px solid var(--pfa-border); border-radius: 12px; padding: 0.4rem 0.45rem; background: #FFFFFF; display: flex; flex-direction: column; gap: 0.1rem; overflow: hidden; }
.pfa-cal-empty { min-height: 104px; border-radius: 12px; background: repeating-linear-gradient(45deg, #F8FAFC, #F8FAFC 6px, #F1F5F9 6px, #F1F5F9 12px); opacity: 0.6; }
.pfa-cal-top { display: flex; justify-content: space-between; align-items: center; gap: 0.2rem; }
.pfa-cal-day { font-weight: 800; font-size: 0.92rem; color: var(--pfa-text); }
.pfa-cal-star { color: var(--pfa-reward); font-size: 0.8rem; margin-left: 0.15rem; }
.pfa-cal-status { font-size: 0.62rem; font-weight: 700; padding: 0.05rem 0.38rem; border-radius: 999px; white-space: nowrap; }
.pfa-cal-actual { font-size: 0.92rem; font-weight: 800; color: var(--pfa-text); margin-top: 0.15rem; line-height: 1.15; }
.pfa-cal-jatah { font-size: 0.68rem; color: var(--pfa-muted); line-height: 1.2; }
.pfa-cal-roll { font-size: 0.7rem; font-weight: 700; line-height: 1.2; margin-top: auto; }
.pfa-roll-pos { color: #047857; }
.pfa-roll-neg { color: #BE123C; }
.pfa-roll-zero { color: #64748B; }
.pfa-cal-cell.pfa-st-hemat { background: #FBFFFD; }
.pfa-cal-cell.pfa-st-hemat .pfa-cal-status { background: #ECFDF5; color: #065F46; }
.pfa-cal-cell.pfa-st-nospend { background: #F7FEFC; }
.pfa-cal-cell.pfa-st-nospend .pfa-cal-status { background: #CCFBF1; color: #115E59; }
.pfa-cal-cell.pfa-st-tight { background: #FFFDF5; }
.pfa-cal-cell.pfa-st-tight .pfa-cal-status { background: #FEF3C7; color: #92400E; }
.pfa-cal-cell.pfa-st-over { background: #FFF8F9; border-color: #FECDD3; }
.pfa-cal-cell.pfa-st-over .pfa-cal-status { background: #FFE4E6; color: #9F1239; }
.pfa-cal-cell.pfa-st-future { background: #FAFBFC; }
.pfa-cal-cell.pfa-st-future .pfa-cal-status { background: #F1F5F9; color: #64748B; }
.pfa-cal-cell.pfa-st-future .pfa-cal-actual { color: #94A3B8; font-weight: 600; }
.pfa-cal-cell.pfa-today { border: 2px solid #0F766E; box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.16); }
.pfa-cal-cell.pfa-selected { outline: 2px dashed #0284C7; outline-offset: 1px; }
.pfa-cal-today-tag { font-size: 0.58rem; font-weight: 800; color: #0F766E; text-transform: uppercase; letter-spacing: 0.05em; }
.pfa-cal-pills { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.2rem 0 0.6rem 0; }
.pfa-cal-legend { display: flex; flex-wrap: wrap; gap: 0.75rem; font-size: 0.72rem; color: var(--pfa-muted); margin-top: 0.55rem; }
@media (max-width: 900px) {
.pfa-hero-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.pfa-steps { grid-template-columns: 1fr; }
.pfa-cal { gap: 0.25rem; }
.pfa-cal-cell, .pfa-cal-empty { min-height: 78px; padding: 0.3rem; }
.pfa-cal-jatah { display: none; }
.pfa-cal-actual { font-size: 0.74rem; }
.pfa-cal-status { font-size: 0.55rem; }
}
</style>
"""


def _esc(value: object) -> str:
    return html.escape(str(value))


def badge_html(label: str, tone: str = "neutral", *, icon: bool = True, title: str | None = None) -> str:
    """Badge status ringkas (ikon + teks + warna) — tidak pernah hanya mengandalkan warna."""
    safe_tone = tone if tone in TONE_ICONS else "neutral"
    icon_part = f"<span>{TONE_ICONS[safe_tone]}</span>" if icon else ""
    title_attr = f' title="{_esc(title)}"' if title else ""
    return (
        f'<span class="pfa-badge pfa-badge-{safe_tone}"{title_attr}>'
        f"{icon_part}<span>{_esc(label)}</span></span>"
    )


def note_html(message: str, kind: str = "info") -> str:
    """Catatan satu baris yang ringkas sebagai pengganti banner `st.warning` / `st.info` besar."""
    kind_class = {"warn": " pfa-note-warn", "lock": " pfa-note-lock", "ok": " pfa-note-ok"}.get(kind, "")
    icon = {"warn": "▲", "lock": "🔒", "ok": "✓"}.get(kind, "ℹ")
    return f'<div class="pfa-note{kind_class}"><span>{icon}</span><span>{_esc(message)}</span></div>'


def section_title_html(title: str) -> str:
    return f'<div class="pfa-section-title">{_esc(title)}</div>'


def stat_tile_html(label: str, value: str, caption: str = "", tone: str = "") -> str:
    tone_class = f" pfa-tone-{tone}" if tone else ""
    caption_part = f'<div class="pfa-stat-caption">{_esc(caption)}</div>' if caption else ""
    return (
        f'<div class="pfa-stat{tone_class}">'
        f'<div class="pfa-stat-label">{_esc(label)}</div>'
        f'<div class="pfa-stat-value pfa-num">{_esc(value)}</div>'
        f"{caption_part}</div>"
    )


def stat_strip_html(tiles: Iterable[tuple[str, str, str, str]]) -> str:
    """Strip statistik responsif. Setiap tile: (label, value, caption, tone)."""
    inner = "".join(stat_tile_html(label, value, caption, tone) for label, value, caption, tone in tiles)
    return f'<div class="pfa-stat-grid">{inner}</div>'


def hero_card_html(
    *,
    label: str,
    amount_text: str,
    subtitle: str,
    badge: str = "",
    breakdown: Sequence[tuple[str, str]] = (),
    negative: bool = False,
) -> str:
    """Hero card besar untuk angka paling penting (Sisa Jatah Hari Ini)."""
    amount_class = "pfa-hero-amount pfa-neg" if negative else "pfa-hero-amount"
    items = "".join(
        f'<div class="pfa-hero-item"><div class="pfa-hero-item-label">{_esc(k)}</div>'
        f'<div class="pfa-hero-item-value">{_esc(v)}</div></div>'
        for k, v in breakdown
    )
    grid = f'<div class="pfa-hero-grid">{items}</div>' if items else ""
    return (
        '<div class="pfa-hero">'
        f'<div class="pfa-hero-top"><div class="pfa-hero-label">{_esc(label)}</div>{badge}</div>'
        f'<div class="{amount_class}">{_esc(amount_text)}</div>'
        f'<div class="pfa-hero-sub">{_esc(subtitle)}</div>'
        f"{grid}</div>"
    )


def account_card_html(
    *,
    name: str,
    account_type: str,
    type_label: str,
    balance_text: str,
    subtitle: str = "",
    is_active: bool = True,
) -> str:
    icon = ACCOUNT_TYPE_ICONS.get(account_type, "💼")
    inactive = "" if is_active else " pfa-inactive"
    status_badge = badge_html(type_label, "teal", icon=False) if is_active else badge_html("Nonaktif", "neutral")
    sub = f'<div class="pfa-acc-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        f'<div class="pfa-acc-card pfa-type-{_esc(account_type)}{inactive}">'
        f'<div class="pfa-acc-head"><span class="pfa-acc-name"><span class="pfa-acc-icon">{icon}</span> {_esc(name)}</span></div>'
        f'<div class="pfa-acc-balance">{_esc(balance_text)}</div>'
        f"<div>{status_badge}</div>{sub}</div>"
    )


def account_grid_html(cards: Iterable[str]) -> str:
    return f'<div class="pfa-acc-grid">{"".join(cards)}</div>'


def steps_html(steps: Sequence[str], active_index: int) -> str:
    """Langkah visual bernomor (misalnya alur Import CSV 3 langkah)."""
    parts = []
    for idx, text in enumerate(steps):
        state = " pfa-step-done" if idx < active_index else " pfa-step-active" if idx == active_index else ""
        parts.append(f'<div class="pfa-step{state}"><b>{idx + 1}.</b> {_esc(text)}</div>')
    return f'<div class="pfa-steps">{"".join(parts)}</div>'


def appbar_html(title: str, subtitle: str, pills: Sequence[str] = ()) -> str:
    return (
        '<div class="pfa-appbar"><div>'
        f'<div class="pfa-appbar-title">{_esc(title)}</div>'
        f'<div class="pfa-appbar-sub">{_esc(subtitle)}</div></div>'
        f'<div class="pfa-appbar-pills">{"".join(pills)}</div></div>'
    )
