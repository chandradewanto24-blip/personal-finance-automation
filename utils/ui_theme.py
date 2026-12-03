"""Design system UI/UX: palet aplikasi bank digital modern, CSS responsif, dan helper HTML ringkas.

Seluruh helper HTML dibangun tanpa indentasi awal dan tanpa baris kosong
agar aman terhadap aturan CommonMark di `st.markdown(..., unsafe_allow_html=True)`.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence

# ---------------------------------------------------------------------------
# Token warna utama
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
[data-testid="stMainBlockContainer"],
.block-container {
padding-top: 3.75rem !important;
padding-bottom: 3.5rem !important;
max-width: 1440px;
}
[data-testid="stAppViewContainer"],
[data-testid="stMain"] {
background-color: var(--pfa-bg);
}
/* Angka rupiah selalu rata kolom */
.pfa-num, [data-testid="stMetricValue"], [data-testid="stDataFrame"], .pfa-card-value,
.pfa-hero-amount, .pfa-cal-cell, .pfa-acc-balance, .pfa-stat-value {
font-variant-numeric: tabular-nums;
font-feature-settings: "tnum" 1;
}
/* Sidebar rapi dan tidak memotong teks */
[data-testid="stSidebar"] {
min-width: 274px;
}
[data-testid="stSidebarNavLink"] span {
white-space: normal;
line-height: 1.3;
}
/* Pemisah bawah navigasi bagian */
.pfa-nav-divider {
height: 1px;
background: var(--pfa-border);
margin: 0.35rem 0 0.85rem 0;
}
/* Garis aksen atas kartu akun native */
.pfa-acc-accent {
height: 3px;
border-radius: 999px;
margin-bottom: 0.55rem;
}
.pfa-acc-accent-bank { background: #0284C7; }
.pfa-acc-accent-ewallet { background: #7C3AED; }
.pfa-acc-accent-cash { background: #64748B; }
.pfa-acc-accent-savings { background: #0F766E; }
.pfa-acc-accent-reward_wallet { background: #D97706; }
/* Baris ringkas riwayat & pengaturan */
.pfa-row-title { font-size: 0.9rem; font-weight: 700; color: var(--pfa-text); line-height: 1.3; }
.pfa-row-sub { font-size: 0.78rem; color: var(--pfa-muted); margin-top: 0.12rem; line-height: 1.35; }
.pfa-row-amt { font-size: 0.94rem; font-weight: 800; color: var(--pfa-text); font-variant-numeric: tabular-nums; }
.pfa-row-amt-reward { color: var(--pfa-reward); }
/* App bar ringkas */
.pfa-appbar {
display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
gap: 0.6rem; margin-bottom: 0.7rem;
}
.pfa-appbar-title { font-size: 1.38rem; font-weight: 750; color: var(--pfa-text); margin: 0; letter-spacing: -0.015em; }
.pfa-appbar-sub { font-size: 0.86rem; color: var(--pfa-muted); margin: 0.15rem 0 0 0; }
.pfa-appbar-pills { display: flex; gap: 0.4rem; flex-wrap: wrap; align-items: center; }
/* Header seksi */
.pfa-page-header { margin: 0.2rem 0 0.85rem 0; }
.pfa-page-title { font-size: 1.14rem; font-weight: 700; color: var(--pfa-text); margin: 0; line-height: 1.3; }
.pfa-page-subtitle { font-size: 0.86rem; color: var(--pfa-muted); margin: 0.2rem 0 0 0; }
.pfa-section-title { font-size: 0.98rem; font-weight: 700; color: var(--pfa-text); margin: 1.05rem 0 0.5rem 0; display: flex; align-items: center; gap: 0.45rem; flex-wrap: wrap; }
/* Kartu metrik lega */
.pfa-card {
background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 14px;
padding: 0.9rem 1.05rem; margin-bottom: 0.75rem; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
height: 100%; min-width: 0; overflow-wrap: break-word;
}
.pfa-card-label { font-size: 0.74rem; font-weight: 650; color: var(--pfa-muted); margin-bottom: 0.3rem; }
.pfa-card-value { font-size: clamp(1.05rem, 1.25vw, 1.32rem); font-weight: 750; color: var(--pfa-text); margin-bottom: 0.3rem; line-height: 1.2; }
.pfa-card-subtitle { font-size: 0.8rem; color: var(--pfa-muted); margin-top: 0.2rem; line-height: 1.38; }
/* Badge status */
.pfa-badge {
display: inline-flex; align-items: center; gap: 0.26rem; padding: 0.16rem 0.56rem; border-radius: 999px;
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
background: linear-gradient(135deg, #0F766E 0%, #115E59 58%, #134E4A 100%);
color: #F0FDFA; border-radius: 18px; padding: 1.2rem 1.35rem; box-shadow: 0 10px 26px rgba(15, 118, 110, 0.16);
margin-bottom: 0.85rem; min-width: 0;
}
.pfa-hero-top { display: flex; justify-content: space-between; align-items: center; gap: 0.6rem; flex-wrap: wrap; }
.pfa-hero-label { font-size: 0.82rem; font-weight: 650; color: #CCFBF1; }
.pfa-hero-amount { font-size: clamp(1.85rem, 2.5vw, 2.4rem); font-weight: 800; line-height: 1.12; margin: 0.35rem 0 0.25rem 0; letter-spacing: -0.02em; color: #FFFFFF; }
.pfa-hero-amount.pfa-neg { color: #FECDD3; }
.pfa-hero-sub { font-size: 0.84rem; color: #CCFBF1; line-height: 1.4; }
.pfa-hero-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.55rem; margin-top: 0.9rem; }
.pfa-hero-item { background: rgba(255, 255, 255, 0.10); border: 1px solid rgba(255, 255, 255, 0.15); border-radius: 12px; padding: 0.5rem 0.65rem; min-width: 0; }
.pfa-hero-item-label { font-size: 0.72rem; color: #CCFBF1; line-height: 1.25; }
.pfa-hero-item-value { font-size: clamp(0.84rem, 0.95vw, 0.98rem); font-weight: 700; color: #FFFFFF; font-variant-numeric: tabular-nums; margin-top: 0.12rem; }
.pfa-hero .pfa-badge { background: rgba(255, 255, 255, 0.94); }
/* Strip statistik lega (maksimal 2, 3, atau 4 kartu per baris) */
.pfa-stat-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.65rem; margin: 0.35rem 0 0.85rem 0; }
.pfa-stat-grid-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.pfa-stat-grid-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.pfa-stat-grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.pfa-stat { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 14px; padding: 0.72rem 0.85rem; min-width: 0; overflow-wrap: break-word; }
.pfa-stat-label { font-size: 0.76rem; color: var(--pfa-muted); font-weight: 600; line-height: 1.3; }
.pfa-stat-value { font-size: clamp(0.96rem, 1.1vw, 1.16rem); font-weight: 750; color: var(--pfa-text); margin-top: 0.22rem; line-height: 1.2; }
.pfa-stat-caption { font-size: 0.76rem; color: var(--pfa-muted); margin-top: 0.18rem; line-height: 1.35; }
.pfa-stat.pfa-tone-green .pfa-stat-value { color: var(--pfa-pos); }
.pfa-stat.pfa-tone-red .pfa-stat-value { color: var(--pfa-neg); }
.pfa-stat.pfa-tone-amber .pfa-stat-value { color: var(--pfa-reward); }
.pfa-stat.pfa-tone-teal .pfa-stat-value { color: var(--pfa-primary); }
/* Kartu akun modern (maksimal 3-4 kolom lega) */
.pfa-acc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(235px, 1fr)); gap: 0.75rem; margin: 0.45rem 0 1.05rem 0; }
.pfa-acc-card { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 16px; padding: 0.9rem 1rem; min-width: 0; overflow-wrap: break-word; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04); }
.pfa-acc-card.pfa-inactive { opacity: 0.56; }
.pfa-acc-head { display: flex; align-items: center; justify-content: space-between; gap: 0.4rem; }
.pfa-acc-name { font-weight: 700; color: var(--pfa-text); font-size: 0.95rem; min-width: 0; }
.pfa-acc-icon { font-size: 1.1rem; }
.pfa-acc-balance { font-size: clamp(1.08rem, 1.3vw, 1.28rem); font-weight: 800; color: var(--pfa-text); margin: 0.5rem 0 0.25rem 0; }
.pfa-acc-sub { font-size: 0.76rem; color: var(--pfa-muted); margin-top: 0.3rem; line-height: 1.35; }
.pfa-acc-card.pfa-type-bank { border-top: 3px solid #0284C7; }
.pfa-acc-card.pfa-type-ewallet { border-top: 3px solid #7C3AED; }
.pfa-acc-card.pfa-type-cash { border-top: 3px solid #64748B; }
.pfa-acc-card.pfa-type-savings { border-top: 3px solid #0F766E; }
.pfa-acc-card.pfa-type-reward_wallet { border-top: 3px solid #D97706; }
/* Panel detail tanggal di kolom kanan */
.pfa-detail-head { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 16px; padding: 0.85rem 1rem; margin-bottom: 0.65rem; min-width: 0; }
.pfa-detail-date { font-size: 1rem; font-weight: 750; color: var(--pfa-text); margin: 0 0 0.25rem 0; }
.pfa-tx-item { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.6rem; padding: 0.55rem 0.7rem; background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 12px; margin-bottom: 0.45rem; min-width: 0; }
.pfa-tx-meta { min-width: 0; flex: 1; }
.pfa-tx-title { font-size: 0.86rem; font-weight: 650; color: var(--pfa-text); line-height: 1.3; overflow-wrap: break-word; }
.pfa-tx-sub { font-size: 0.75rem; color: var(--pfa-muted); margin-top: 0.1rem; }
.pfa-tx-amt { font-size: 0.88rem; font-weight: 750; color: var(--pfa-text); white-space: nowrap; font-variant-numeric: tabular-nums; }
.pfa-tx-amt.pfa-tx-reward { color: var(--pfa-reward); }
/* Panduan 3 langkah saat mulai dari 0 */
.pfa-onboard { background: linear-gradient(135deg, #F0FDFA 0%, #FFFFFF 100%); border: 1px solid #99F6E4; border-radius: 18px; padding: 1.25rem 1.4rem; margin-bottom: 1rem; }
.pfa-onboard-title { font-size: 1.2rem; font-weight: 800; color: #0F172A; margin: 0 0 0.25rem 0; }
.pfa-onboard-sub { font-size: 0.88rem; color: #475569; margin: 0 0 0.9rem 0; line-height: 1.45; }
.pfa-onboard-card { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 14px; padding: 0.95rem 1rem; height: 100%; min-width: 0; }
.pfa-onboard-card.pfa-done { border-color: #A7F3D0; background: #F7FEFC; }
.pfa-onboard-step { font-size: 0.74rem; font-weight: 700; color: #0F766E; margin-bottom: 0.25rem; }
.pfa-onboard-name { font-size: 0.96rem; font-weight: 750; color: #0F172A; margin-bottom: 0.25rem; }
.pfa-onboard-desc { font-size: 0.82rem; color: #64748B; line-height: 1.4; margin: 0; }
/* Langkah visual impor CSV */
.pfa-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.55rem; margin: 0.35rem 0 0.9rem 0; }
.pfa-step { border: 1px solid var(--pfa-border); background: var(--pfa-surface); border-radius: 12px; padding: 0.6rem 0.8rem; font-size: 0.82rem; color: var(--pfa-muted); min-width: 0; }
.pfa-step b { color: var(--pfa-text); }
.pfa-step.pfa-step-active { border-color: var(--pfa-primary); background: #F0FDFA; color: #115E59; }
.pfa-step.pfa-step-done { border-color: #A7F3D0; background: #ECFDF5; color: #065F46; }
/* Empty state */
.pfa-empty-state { background: var(--pfa-surface); border: 1px dashed #CBD5E1; border-radius: 14px; padding: 1.35rem 1.15rem; text-align: center; margin: 0.6rem 0; }
.pfa-empty-title { font-size: 0.98rem; font-weight: 700; color: var(--pfa-text); margin-bottom: 0.25rem; }
.pfa-empty-desc { font-size: 0.85rem; color: var(--pfa-muted); margin: 0; }
/* Catatan ringkas */
.pfa-note { display: flex; gap: 0.45rem; align-items: flex-start; font-size: 0.82rem; color: var(--pfa-muted); background: #F8FAFC; border: 1px solid var(--pfa-border); border-radius: 12px; padding: 0.55rem 0.75rem; margin: 0.35rem 0 0.75rem 0; line-height: 1.4; }
.pfa-note.pfa-note-warn { background: #FFFBEB; border-color: #FDE68A; color: #92400E; }
.pfa-note.pfa-note-lock { background: #FFF1F2; border-color: #FECDD3; color: #9F1239; }
.pfa-note.pfa-note-ok { background: #ECFDF5; border-color: #A7F3D0; color: #065F46; }
.pfa-guardrail { background: #FFFBEB; border: 1px solid #FDE68A; border-radius: 12px; padding: 0.55rem 0.8rem; color: #92400E; font-size: 0.82rem; margin: 0.4rem 0 0.8rem 0; }
/* Sidebar */
.pfa-env-pill { background: #F0FDFA; border: 1px solid #99F6E4; color: #115E59; border-radius: 999px; padding: 0.26rem 0.72rem; font-size: 0.75rem; font-weight: 650; display: inline-block; margin: 0.35rem 0 0.5rem 0; }
.pfa-brand { font-weight: 800; font-size: 1.05rem; color: var(--pfa-text); margin-bottom: 0.1rem; }
.pfa-brand-sub { font-size: 0.78rem; color: var(--pfa-muted); margin-bottom: 0.7rem; line-height: 1.35; }
/* Kalender Budget Bulanan (lega dan bebas teks terpotong di kolom kiri) */
.pfa-cal-wrap { background: var(--pfa-surface); border: 1px solid var(--pfa-border); border-radius: 18px; padding: 0.55rem; min-width: 0; }
.pfa-cal { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 0.26rem; }
.pfa-cal-head { font-size: 0.72rem; font-weight: 700; color: var(--pfa-muted); text-align: center; padding: 0.18rem 0; }
.pfa-cal-cell { min-height: 90px; min-width: 0; border: 1px solid var(--pfa-border); border-radius: 11px; padding: 0.34rem 0.28rem; background: #FFFFFF; display: flex; flex-direction: column; gap: 0.1rem; overflow: hidden; }
.pfa-cal-empty { min-height: 90px; border-radius: 11px; background: #F8FAFC; opacity: 0.55; }
.pfa-cal-top { display: flex; justify-content: space-between; align-items: center; gap: 0.12rem; min-width: 0; }
.pfa-cal-day { font-weight: 800; font-size: 0.8rem; color: var(--pfa-text); white-space: nowrap; }
.pfa-cal-star { color: var(--pfa-reward); font-size: 0.72rem; margin-left: 0.08rem; }
.pfa-cal-status { font-size: 0.56rem; font-weight: 700; padding: 0.04rem 0.26rem; border-radius: 999px; white-space: nowrap; }
.pfa-cal-actual { font-size: clamp(0.68rem, 0.78vw, 0.8rem); font-weight: 800; color: var(--pfa-text); margin-top: 0.12rem; line-height: 1.15; white-space: nowrap; }
.pfa-cal-jatah { font-size: 0.62rem; color: var(--pfa-muted); line-height: 1.2; white-space: nowrap; }
.pfa-cal-roll { font-size: 0.64rem; font-weight: 700; line-height: 1.2; margin-top: auto; white-space: nowrap; }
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
.pfa-cal-cell.pfa-st-future .pfa-cal-actual { color: #94A3B8; font-weight: 650; }
.pfa-cal-cell.pfa-today { border: 2px solid #0F766E; box-shadow: 0 0 0 2px rgba(15, 118, 110, 0.14); }
.pfa-cal-cell.pfa-selected { outline: 2px dashed #0284C7; outline-offset: 1px; }
.pfa-cal-today-tag { font-size: 0.56rem; font-weight: 800; color: #0F766E; letter-spacing: 0.03em; }
.pfa-cal-pills { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0.25rem 0 0.6rem 0; }
.pfa-cal-legend { display: flex; flex-wrap: wrap; gap: 0.65rem; font-size: 0.72rem; color: var(--pfa-muted); margin-top: 0.55rem; }
@media (max-width: 1120px) {
.pfa-stat-grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.pfa-hero-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 900px) {
.pfa-stat-grid, .pfa-stat-grid-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.pfa-steps { grid-template-columns: 1fr; }
.pfa-cal { gap: 0.22rem; }
.pfa-cal-cell, .pfa-cal-empty { min-height: 76px; padding: 0.28rem; }
.pfa-cal-jatah { display: none; }
}
</style>
"""


def _esc(value: object) -> str:
    return html.escape(str(value))


def badge_html(label: str, tone: str = "neutral", *, icon: bool = True, title: str | None = None) -> str:
    """Badge status ringkas (ikon + teks + warna)."""
    safe_tone = tone if tone in TONE_ICONS else "neutral"
    icon_part = f"<span>{TONE_ICONS[safe_tone]}</span>" if icon else ""
    title_attr = f' title="{_esc(title)}"' if title else ""
    return (
        f'<span class="pfa-badge pfa-badge-{safe_tone}"{title_attr}>'
        f"{icon_part}<span>{_esc(label)}</span></span>"
    )


def note_html(message: str, kind: str = "info") -> str:
    """Catatan ringkas yang ramah (info, warn, lock, ok)."""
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


def stat_strip_html(tiles: Iterable[tuple[str, str, str, str]], *, columns: int = 3) -> str:
    """Strip statistik lega dengan jumlah kolom terkendali (2, 3, atau 4 per baris)."""
    col_count = columns if columns in (2, 3, 4) else 3
    inner = "".join(stat_tile_html(label, value, caption, tone) for label, value, caption, tone in tiles)
    return f'<div class="pfa-stat-grid pfa-stat-grid-{col_count}">{inner}</div>'


def hero_card_html(
    *,
    label: str,
    amount_text: str,
    subtitle: str,
    badge: str = "",
    breakdown: Sequence[tuple[str, str]] = (),
    negative: bool = False,
) -> str:
    """Kartu utama Sisa Jatah Hari Ini dengan gaya aplikasi bank modern."""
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


def tx_list_item_html(
    *,
    title: str,
    subtitle: str,
    amount_text: str,
    is_reward: bool = False,
) -> str:
    """Baris transaksi ringkas dan lega untuk Panel Detail Tanggal."""
    amt_cls = "pfa-tx-amt pfa-tx-reward" if is_reward else "pfa-tx-amt"
    prefix = "★ " if is_reward else ""
    return (
        '<div class="pfa-tx-item">'
        f'<div class="pfa-tx-meta"><div class="pfa-tx-title">{_esc(title)}</div>'
        f'<div class="pfa-tx-sub">{_esc(subtitle)}</div></div>'
        f'<div class="{amt_cls}">{prefix}{_esc(amount_text)}</div></div>'
    )


def onboarding_step_html(step_number: int, title: str, description: str, *, done: bool = False) -> str:
    cls = "pfa-onboard-card pfa-done" if done else "pfa-onboard-card"
    tag = f"✓ Langkah {step_number} (Selesai)" if done else f"Langkah {step_number}"
    return (
        f'<div class="{cls}">'
        f'<div class="pfa-onboard-step">{_esc(tag)}</div>'
        f'<div class="pfa-onboard-name">{_esc(title)}</div>'
        f'<p class="pfa-onboard-desc">{_esc(description)}</p></div>'
    )


def steps_html(steps: Sequence[str], active_index: int) -> str:
    """Langkah visual bernomor untuk alur Impor CSV."""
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
