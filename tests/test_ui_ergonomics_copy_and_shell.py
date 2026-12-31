"""Tes regresi UX ergonomis PR #16: shell, navigasi, palet warna, anti-jargon, dan nol strip panjang."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STATIC_FILES = [
    "web/static/index.html",
    "web/static/css/tokens.css",
    "web/static/css/base.css",
    "web/static/css/layout.css",
    "web/static/css/components.css",
    "web/static/js/app.js",
    "web/static/js/api.js",
    "web/static/js/charts.js",
    "web/static/js/utils.js",
    "web/static/js/views/dashboard.js",
    "web/static/js/views/calendar.js",
    "web/static/js/views/transactions.js",
    "web/static/js/views/settings.js",
    "web/static/js/views/wallets.js",
    "web/static/js/views/wealth.js",
    "web/static/js/components/editors.js",
    "web/static/js/components/budgetPlanner.js",
    "web/static/js/components/quickAddModal.js",
    "web/static/js/components/quickInput.js",
    "web/static/js/components/categoryDrawer.js",
    "web/static/js/components/accountMutationsDrawer.js",
]

UI_COPY_FILES = [
    "web/static/index.html",
    "web/static/js/views/dashboard.js",
    "web/static/js/charts.js",
    "web/static/js/views/calendar.js",
    "web/static/js/views/transactions.js",
    "web/static/js/views/settings.js",
    "web/static/js/views/wallets.js",
    "web/static/js/components/editors.js",
    "web/static/js/components/budgetPlanner.js",
    "web/static/js/components/quickAddModal.js",
    "web/static/js/components/quickInput.js",
    "web/static/js/components/categoryDrawer.js",
    "web/static/js/components/accountMutationsDrawer.js",
    "web/static/js/views/wealth.js",
]

FORBIDDEN_JARGON_PATTERN = re.compile(
    r"\b("
    r"EWMA|SPC|IQR|Z-score|Pareto|Poka-Yoke|Outlier|"
    r"Saving Rate|Burn-Up|Smoothing|Rollover|Realisasi|Alokasi|"
    r"Cutoff|Tutup Bulan|Cek Saldo|Budget Khusus|Di luar jatah harian"
    r")\b",
    re.IGNORECASE,
)

# Abaikan identifier kode/properti API yang kebetulan memuat kata serupa
ALLOWED_IDENTIFIERS = (
    "ewma_smoothed",
    "usable_opening_rollover",
    "closing_rollover",
    "rollover_release_percentage",
    "max_daily_rollover_cap",
    "default_rollover_release_percentage",
    "default_max_daily_rollover_cap",
    "allocated_amount",
    "allocated_percentage",
    "allocated_formatted",
    "allocated_total",
    "is_over_allocated",
    "category_allocations",
    "total_outflow_and_allocations",
    "is_before_cutoff",
    "is_after_cutoff",
    "data-cutoff",
    "dataset.cutoff",
    'status_code === "cutoff"',
    'status_code !== "cutoff"',
    'cutoff: "neutral"',
    "st-cutoff",
    "renderPeriodBurnUpChart",
    "font-smoothing",
)


def _strip_allowed_identifiers(text: str) -> str:
    cleaned = text
    for token in ALLOWED_IDENTIFIERS:
        cleaned = cleaned.replace(token, "")
    return cleaned


def test_zero_em_and_en_dashes_in_static_ui() -> None:
    for rel in STATIC_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "\u2013" not in text, f"En-dash ditemukan di {rel}"
        assert "\u2014" not in text, f"Em-dash ditemukan di {rel}"


def test_zero_forbidden_jargon_in_ui_files() -> None:
    for rel in UI_COPY_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        cleaned = _strip_allowed_identifiers(text)
        matches = FORBIDDEN_JARGON_PATTERN.findall(cleaned)
        assert not matches, f"Jargon terlarang ditemukan di {rel}: {sorted(set(matches))}"


def test_shell_top_pill_nav_and_mobile_fab() -> None:
    index_html = (ROOT / "web/static/index.html").read_text(encoding="utf-8")
    assert "top-pill-nav" in index_html
    assert '<aside class="sidebar"' not in index_html
    for label in ("Ringkasan", "Budget", "Transaksi", "Dompet", "Kekayaan"):
        assert label in index_html, f"Menu utama {label} tidak ditemukan di index.html"
    assert 'id="nav-settings"' in index_html
    assert 'id="mobile-nav"' in index_html
    assert "mobile-nav-fab" in index_html
    assert 'id="mnav-quick-add"' in index_html


def test_ergonomic_color_tokens() -> None:
    tokens_css = (ROOT / "web/static/css/tokens.css").read_text(encoding="utf-8")
    for hex_code in ("#F5F6F4", "#0F766E", "#C2410C", "#1C2120", "#121514"):
        assert hex_code in tokens_css.upper(), f"Token warna {hex_code} tidak ada di tokens.css"


def test_feature_contracts_dashboard_tx_cal_editors_settings_wallets() -> None:
    dashboard_js = (ROOT / "web/static/js/views/dashboard.js").read_text(encoding="utf-8")
    for marker in (
        "Boleh Belanja Hari Ini",
        "Terpakai vs Rencana",
        "Perlu Dicek",
        "markTransactionNonDaily",
        "renderPeriodBurnUpChart",
        "renderDailyPatternChart",
        "renderCategoryBulletSection",
        "renderWeekdayMedianChart",
        "renderPeriodTrendsChart",
    ):
        assert marker in dashboard_js, f"Marker {marker} hilang di dashboard.js"
    assert "Kunci Periode" not in dashboard_js
    assert "hero-card" not in dashboard_js

    budget_planner_js = (ROOT / "web/static/js/components/budgetPlanner.js").read_text(encoding="utf-8")
    assert "Kunci Periode" in budget_planner_js

    tx_js = (ROOT / "web/static/js/views/transactions.js").read_text(encoding="utf-8")
    for marker in ("account_id", "hide_auto_bank", "non_daily", "tx-date-group", "bunga/biaya otomatis"):
        assert marker in tx_js, f"Marker {marker} hilang di transactions.js"

    cal_js = (ROOT / "web/static/js/views/calendar.js").read_text(encoding="utf-8")
    for marker in ("cal-nondaily-pill", "Belanja Harian", "Non-Harian", "Jangan potong jatah hari ini"):
        assert marker in cal_js, f"Marker {marker} hilang di calendar.js"

    editors_js = (ROOT / "web/static/js/components/editors.js").read_text(encoding="utf-8")
    assert "Jangan potong jatah hari ini" in editors_js
    assert "clear_locked_pocket" in editors_js

    settings_js = (ROOT / "web/static/js/views/settings.js").read_text(encoding="utf-8")
    for expected in ("Kategori", "Tagihan Rutin", "Sheets, PIN & Backup"):
        assert expected in settings_js, f"Tab {expected} tidak ada di settings.js"
    for removed in (
        "Kelola Akun",
        "Maksimal Reward",
        "Batas Tambahan Harian",
        "Tabungan Dikunci",
        "Parameter Bawaan Bulan Baru",
        "Target Budget Bulanan",
    ):
        assert removed not in settings_js, f"Elemen lama {removed} masih ada di settings.js"

    wallets_js = (ROOT / "web/static/js/views/wallets.js").read_text(encoding="utf-8")
    assert "Samakan dengan Bank" in wallets_js
    assert "Cek Saldo" not in wallets_js
