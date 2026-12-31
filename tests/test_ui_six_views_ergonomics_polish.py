"""Regresi statis & ergonomi UI PR #21: penyeragaman 6 halaman non-dashboard."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "web" / "static"

TOUCHED_JS_FILES = [
    "web/static/js/views/transactions.js",
    "web/static/js/views/wallets.js",
    "web/static/js/views/calendar.js",
    "web/static/js/views/wealth.js",
    "web/static/js/views/settings.js",
    "web/static/js/components/budgetPlanner.js",
    "web/static/js/components/debtLedger.js",
    "web/static/js/components/quickAddModal.js",
    "web/static/js/components/recurringSection.js",
]

FORBIDDEN_UI_JARGON = re.compile(
    r"\b("
    r"EWMA|SPC|IQR|Z-score|Pareto|Poka-Yoke|Outlier|"
    r"Saving Rate|Burn-Up|Smoothing|Rollover|Realisasi|Alokasi|"
    r"Cutoff|Tutup Bulan|Cek Saldo|Budget Khusus|Di luar jatah harian|"
    r"Pos Terkunci|Weekday vs Weekend|Financial Checkup"
    r")\b",
    re.IGNORECASE,
)

ALLOWED_IDENTIFIERS = re.compile(
    r"cutoff|is_before_cutoff|is_after_cutoff|rollover|closing_rollover|opening_rollover|"
    r"usable_opening_rollover|weekday_weekend|is_over_allocated|allocation|checkup",
    re.IGNORECASE,
)


def _read(rel_path: str) -> str:
    return (ROOT / rel_path).read_text(encoding="utf-8")


def _extract_css_block(css: str, selector_snippet: str) -> str:
    idx = css.rfind(selector_snippet)
    assert idx != -1, f"CSS block not found: {selector_snippet}"
    open_brace = css.find("{", idx)
    close_brace = css.find("}", open_brace)
    assert open_brace != -1 and close_brace != -1
    return css[open_brace + 1 : close_brace]


def test_zero_nested_boxes_flat_list_rows_and_wallets_grid() -> None:
    css = _read("web/static/css/components.css")
    assert "/* PR #21:" in css
    pr21_css = css.split("/* PR #21:", 1)[1]

    stack_block = _extract_css_block(pr21_css, ".card .list-stack,")
    assert "gap: 0;" in stack_block

    row_block = _extract_css_block(pr21_css, ".card .list-row,")
    assert "border: none;" in row_block
    assert "border-bottom: 1px solid var(--border-subtle);" in row_block
    assert "border-radius: 0;" in row_block
    assert "background: transparent;" in row_block
    assert "padding: 12px 4px;" in row_block

    last_child_block = _extract_css_block(pr21_css, ".card .list-row:last-child,")
    assert "border-bottom: none;" in last_child_block

    hover_block = _extract_css_block(pr21_css, ".card .list-row:hover,")
    assert "background: var(--bg-surface-hover);" in hover_block
    assert "border-radius: 8px;" in hover_block

    wallets_js = _read("web/static/js/views/wallets.js")
    assert '<div id="wallet-sub-slot"></div>' in wallets_js
    before_slot = wallets_js.split('<div id="wallet-sub-slot"></div>', 1)[0]
    assert 'section class="section-block card"' not in before_slot
    assert 'grid-auto-wallets' in wallets_js

    settings_js = _read("web/static/js/views/settings.js")
    assert "list-stack settings-cat-list" in settings_js
    assert '<div class="grid-3">' not in settings_js

    debt_js = _read("web/static/js/components/debtLedger.js")
    assert "callout callout-warn" in debt_js
    assert "rgba(254,243,199" not in debt_js


def test_dead_quick_input_removed_and_duplicate_buttons_cleaned() -> None:
    assert not (ROOT / "web/static/js/components/quickInput.js").exists()

    tx_js = _read("web/static/js/views/transactions.js")
    assert "quickInput" not in tx_js
    assert "renderQuickInputWidget" not in tx_js
    assert "tx-quick-slot" not in tx_js
    assert "btn-tx-open-manual" not in tx_js
    assert "btn-tx-open-debt" not in tx_js
    assert "btn-tx-open-split-bill" not in tx_js
    assert "btn-tx-open-csv" in tx_js

    wallets_js = _read("web/static/js/views/wallets.js")
    assert "btn-w-open-income" not in wallets_js
    assert "btn-w-open-transfer" not in wallets_js
    assert "btn-w-sub-add-income" not in wallets_js
    assert "btn-add-account" in wallets_js
    assert "btn-run-automation" in wallets_js

    auto_idx = wallets_js.index("Riwayat Bunga & Biaya Otomatis")
    run_btn_idx = wallets_js.index('id="btn-run-automation"')
    assert run_btn_idx > auto_idx


def test_settings_technical_blocks_folded_in_pengaturan_lanjutan() -> None:
    settings_js = _read("web/static/js/views/settings.js")

    details_match = re.search(
        r'<details\b([^>]*)class="[^"]*settings-advanced-details[^"]*"([^>]*)>(.*?)</details>',
        settings_js,
        re.DOTALL,
    )
    assert details_match is not None
    open_attrs = details_match.group(1) + details_match.group(2)
    assert not re.search(r"\bopen\b", open_attrs)

    details_body = details_match.group(3)
    assert (
        "<summary class=\"settings-advanced-summary\">"
        "Pengaturan Lanjutan (Model AI, Webhook, Data Contoh)"
        "</summary>"
    ) in details_body
    for element_id in (
        "ai-model-override",
        "btn-save-ai-config",
        "card-apps-script",
        "btn-copy-apps-script",
        "btn-settings-load-demo",
        "btn-settings-reset-zero",
    ):
        assert element_id in details_body

    outside = settings_js.replace(details_match.group(0), "")
    assert "Tampilan" in outside
    assert "Keamanan PIN" in outside
    assert "Penyimpanan &amp; Google Sheets" in outside
    assert "Ekspor Excel" in outside
    assert "btn-export-excel" in outside
    assert "-&gt;" not in settings_js


def test_copy_hygiene_font_scale_tokens_and_no_mutation_observer() -> None:
    calendar_js = _read("web/static/js/views/calendar.js")
    assert "Weekday vs Weekend" not in calendar_js
    assert "Hari Kerja vs Akhir Pekan" in calendar_js
    assert "Cut-off" not in calendar_js
    assert "Di luar batas periode" in calendar_js

    wealth_js = _read("web/static/js/views/wealth.js")
    assert "Financial Checkup" not in wealth_js
    assert "Cek Kesehatan Keuangan" in wealth_js
    assert "Read-only" not in wealth_js
    assert "% Growth" not in wealth_js

    for rel in TOUCHED_JS_FILES:
        src = _read(rel)
        assert not re.search(r"font-size:\s*0\.\d+rem", src), f"Ad-hoc rem font-size in {rel}"
        assert "MutationObserver" not in src, f"MutationObserver forbidden in {rel}"
        assert "talangin" not in src.lower(), f"Legacy term talangin in {rel}"
        assert "ditalangin" not in src.lower(), f"Legacy term ditalangin in {rel}"
        assert "nalangin" not in src.lower(), f"Legacy term nalangin in {rel}"

    tokens_css = _read("web/static/css/tokens.css")
    defined_tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", tokens_css))

    for path in sorted(STATIC_DIR.rglob("*")):
        if path.suffix not in {".css", ".js", ".html"}:
            continue
        content = path.read_text(encoding="utf-8")
        assert "\u2014" not in content, f"Em-dash found in {path}"
        assert "\u2013" not in content, f"En-dash found in {path}"
        assert "MutationObserver" not in content, f"MutationObserver found in {path}"

        for var_name in re.findall(r"var\((--[a-z0-9-]+)\)", content):
            assert var_name in defined_tokens, f"Undefined CSS var {var_name} in {path}"

        for px_val in re.findall(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", content):
            size = float(px_val)
            assert 12.0 <= size <= 28.0, f"font-size {size}px out of HIG range in {path}"

        for rem_val in re.findall(r"font-size\s*:\s*(\d+(?:\.\d+)?)rem", content):
            size = float(rem_val)
            assert 0.75 <= size <= 1.75, f"font-size {size}rem out of HIG range in {path}"

    for rel in TOUCHED_JS_FILES:
        src = _read(rel)
        stripped = re.sub(r"/\*.*?\*/", "", src, flags=re.DOTALL)
        stripped = re.sub(r"//.*", "", stripped)
        for line in stripped.splitlines():
            for m in FORBIDDEN_UI_JARGON.finditer(line):
                word = m.group(0)
                if ALLOWED_IDENTIFIERS.fullmatch(word):
                    continue
                if re.search(rf'data-[a-z-]+="{re.escape(word)}"|status_code\s*===?\s*"{re.escape(word)}"', line):
                    continue
                if word.lower() == "cutoff" and re.search(r"is_before_cutoff|is_after_cutoff|status_code|dataset\.cutoff", line):
                    continue
                raise AssertionError(f"Forbidden jargon '{word}' in {rel}: {line.strip()}")


def test_mobile_qa_tabs_horizontal_scroll_and_auto_scroll() -> None:
    css = _read("web/static/css/components.css")
    assert not re.search(r"\.qa-tabs\s*\{[^}]*flex-wrap\s*:\s*wrap", css)

    mobile_640 = css.split("@media (max-width: 640px)", 1)[1]
    qa_block = _extract_css_block(mobile_640, ".qa-tabs {")
    assert "flex-wrap: nowrap;" in qa_block
    assert "overflow-x: auto;" in qa_block

    btn_block = _extract_css_block(mobile_640, ".qa-tabs .tab-btn {")
    assert "flex: 0 0 auto;" in btn_block
    assert "white-space: nowrap;" in btn_block
    assert "min-height: 44px;" in btn_block

    qa_js = _read("web/static/js/components/quickAddModal.js")
    assert 'scrollIntoView({ inline: "nearest", block: "nearest" })' in qa_js
    assert 'role="tab"' in qa_js
    assert "aria-selected" in qa_js
    assert "applyPrivacyMask" in qa_js
