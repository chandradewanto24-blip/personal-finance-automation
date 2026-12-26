"""Pengujian performa mode privasi, tab instan, cache-busting, tipografi Apple iOS HIG, ergonomi, & ikon PWA/iOS."""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "web" / "static"
CSS_DIR = STATIC_DIR / "css"
JS_DIR = STATIC_DIR / "js"
ICONS_DIR = STATIC_DIR / "icons"


@pytest.fixture()
def web_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "hig_perf_icons_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client


def test_privacy_mode_has_no_mutation_observer_and_no_refetch() -> None:
    app_js = (JS_DIR / "app.js").read_text(encoding="utf-8")
    assert "MutationObserver" not in app_js
    assert "initPrivacyObserver" not in app_js

    m = re.search(
        r'getElementById\("btn-privacy-toggle"\)\?\.addEventListener\("click",\s*\(\)\s*=>\s*\{(.*?)\n\s*\}\);',
        app_js,
        flags=re.DOTALL,
    )
    assert m, "Handler klik #btn-privacy-toggle harus ada di app.js"
    handler_body = m.group(1)
    assert "renderCurrentView(" not in handler_body
    assert "togglePrivacyMode()" in handler_body
    assert "applyPrivacyMask(" in handler_body


def test_dashboard_instant_tabs_ergonomics_and_honest_badges() -> None:
    dash_js = (JS_DIR / "views" / "dashboard.js").read_text(encoding="utf-8")
    settings_js = (JS_DIR / "views" / "settings.js").read_text(encoding="utf-8")
    charts_js = (JS_DIR / "charts.js").read_text(encoding="utf-8")

    # Pindah tab Ringkasan <-> Analitik memakai data di memori tanpa refetch
    m = re.search(
        r'querySelectorAll\("\[data-dtab\]"\)\.forEach\(\(btn\)\s*=>\s*\{(.*?)\n\s*\}\);',
        dash_js,
        flags=re.DOTALL,
    )
    assert m, "Handler [data-dtab] harus ada di dashboard.js"
    assert "switchDashboardTab(" in m.group(1)
    assert "renderDashboardView(" not in m.group(1)

    # Tidak ada tombol + Catat dobel di kartu kiri dan tidak ada panah ASCII ->
    assert "btn-bento-quick-add" not in dash_js
    assert "-&gt;" not in dash_js
    assert "-&gt;" not in settings_js

    # Badge vs lalu disembunyikan pada awal periode (< 7 hari) atau kategori tanpa transaksi
    assert "elapsedDays) >= 7" in charts_js
    assert "txCount > 0" in charts_js


def test_cache_control_headers_and_asset_version_query(web_client: TestClient) -> None:
    js_res = web_client.get("/static/js/app.js")
    assert js_res.status_code == 200
    assert "no-cache" in js_res.headers.get("cache-control", "").lower()

    css_res = web_client.get("/static/css/tokens.css")
    assert css_res.status_code == 200
    assert "no-cache" in css_res.headers.get("cache-control", "").lower()

    home_res = web_client.get("/")
    assert home_res.status_code == 200
    assert re.search(r'href="/static/css/tokens\.css\?v=[0-9a-f]{8}"', home_res.text)
    assert re.search(r'href="/static/css/base\.css\?v=[0-9a-f]{8}"', home_res.text)
    assert re.search(r'href="/static/css/layout\.css\?v=[0-9a-f]{8}"', home_res.text)
    assert re.search(r'href="/static/css/components\.css\?v=[0-9a-f]{8}"', home_res.text)
    assert re.search(r'src="/static/js/app\.js\?v=[0-9a-f]{8}"', home_res.text)


def test_icons_manifest_and_routes_exempt_when_pin_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "pin_icons_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_PIN", "1234")

    with TestClient(create_app()) as client:
        # Endpoint API biasa wajib terkunci 401 tanpa cookie PIN
        assert client.get("/api/dashboard").status_code == 401

        for path in (
            "/favicon.ico",
            "/apple-touch-icon.png",
            "/apple-touch-icon-precomposed.png",
            "/static/icons/icon.svg",
            "/static/icons/apple-touch-icon.png",
            "/static/icons/icon-192.png",
            "/static/icons/icon-512.png",
            "/static/manifest.webmanifest",
        ):
            res = client.get(path)
            assert res.status_code == 200, f"{path} harus mengembalikan HTTP 200 saat PIN aktif"

        manifest = json.loads(client.get("/static/manifest.webmanifest").text)
        assert manifest["name"] == "Catatan Keuangan"
        assert manifest["short_name"] == "Keuangan"
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == "/"
        assert any(i["sizes"] == "192x192" for i in manifest["icons"])
        assert any(i["sizes"] == "512x512" for i in manifest["icons"])


def test_png_icons_valid_solid_rgb_dimensions() -> None:
    expected = {
        "apple-touch-icon.png": (180, 180),
        "icon-192.png": (192, 192),
        "icon-512.png": (512, 512),
    }
    png_signature = b"\x89PNG\r\n\x1a\n"
    for filename, size in expected.items():
        path = ICONS_DIR / filename
        assert path.exists(), f"{filename} belum dibuat"
        data = path.read_bytes()
        assert data.startswith(png_signature), f"{filename} bukan file PNG valid"
        assert data[12:16] == b"IHDR", f"{filename} tidak memiliki header IHDR valid"
        width, height = struct.unpack(">II", data[16:24])
        bit_depth = data[24]
        color_type = data[25]
        assert (width, height) == size, f"{filename} berdimensi {width}x{height}, seharusnya {size}"
        assert bit_depth == 8, f"{filename} bit depth {bit_depth}, seharusnya 8"
        assert color_type == 2, f"{filename} color type {color_type}, seharusnya 2 (RGB solid)"


def test_apple_hig_typography_scale_css_vars_and_no_long_dashes() -> None:
    tokens_css = (CSS_DIR / "tokens.css").read_text(encoding="utf-8")
    defined_vars = set(re.findall(r"(--[a-z0-9-]+)\s*:", tokens_css))
    required_fs = {
        "--fs-caption": 0.75,
        "--fs-subhead": 0.8125,
        "--fs-body": 0.875,
        "--fs-headline": 0.9375,
        "--fs-title": 1.25,
        "--fs-hero": 1.75,
    }
    for name, expected_rem in required_fs.items():
        m = re.search(rf"{re.escape(name)}\s*:\s*([0-9.]+)rem", tokens_css)
        assert m, f"{name} harus terdefinisi di tokens.css"
        val = float(m.group(1))
        assert abs(val - expected_rem) < 1e-6, f"{name} harus {expected_rem}rem, dapat {val}rem"

    # Audit semua CSS & JS inline: 0 font < 0.75rem/12px, 0 > 1.75rem/28px (kecuali input 16px & skor gauge 28)
    for css_path in sorted(CSS_DIR.glob("*.css")):
        content = css_path.read_text(encoding="utf-8")
        for line_no, line in enumerate(content.splitlines(), 1):
            for rem_str in re.findall(r"font-size\s*:\s*[^;]*?([0-9.]+)rem", line):
                rem = float(rem_str)
                assert 0.75 <= rem <= 1.75, f"{css_path.name}:{line_no} font-size {rem}rem di luar skala HIG"
            for px_str in re.findall(r"font-size\s*:\s*[^;]*?([0-9.]+)px", line):
                px = float(px_str)
                assert 12.0 <= px <= 28.0, f"{css_path.name}:{line_no} font-size {px}px di luar skala HIG"
            assert "clamp(" not in line or "font-size" not in line, f"{css_path.name}:{line_no} masih memakai clamp font-size"
        for used_var in re.findall(r"var\((--[a-z0-9-]+)\)", content):
            assert used_var in defined_vars, f"{css_path.name} memakai variabel tak terdefinisi: {used_var}"

    for js_path in sorted(JS_DIR.rglob("*.js")):
        content = js_path.read_text(encoding="utf-8")
        for line_no, line in enumerate(content.splitlines(), 1):
            for rem_str in re.findall(r"font-size\s*:\s*([0-9.]+)rem", line):
                rem = float(rem_str)
                assert 0.75 <= rem <= 1.75, f"{js_path.name}:{line_no} inline font-size {rem}rem di luar skala HIG"
            for px_str in re.findall(r'font-size="([0-9.]+)"', line):
                px = float(px_str)
                assert 12.0 <= px <= 28.0, f"{js_path.name}:{line_no} SVG font-size {px}px di luar skala HIG"
        for used_var in re.findall(r"var\((--[a-z0-9-]+)\)", content):
            assert used_var in defined_vars, f"{js_path.name} memakai variabel tak terdefinisi: {used_var}"

    # Pastikan 0 em-dash / en-dash di aset statis teks & DESIGN.md
    text_suffixes = {".html", ".css", ".js", ".svg", ".webmanifest", ".json", ".txt"}
    for path in list(STATIC_DIR.rglob("*")) + [PROJECT_ROOT / "DESIGN.md"]:
        if path.is_file() and (path.suffix.lower() in text_suffixes or path.name == "DESIGN.md"):
            text = path.read_text(encoding="utf-8")
            assert "\u2014" not in text and "\u2013" not in text, f"Long dash ditemukan di {path}"


def test_safe_daily_remaining_rounded_without_cents_comma(web_client: TestClient) -> None:
    # Buat periode 2026-12 dengan budget 1.700.000 & pengeluaran 426.500
    # Pada as_of_date=2026-12-04 -> sisa hari = 28 -> 1.273.500 / 28 = 45.482,14... -> bulat Rp45.482
    meta = web_client.get("/api/meta").json()
    makan = next(c for c in meta["categories"] if c["budget_scope"] == "daily")
    acc_res = web_client.post(
        "/api/wallets/accounts",
        json={"name": "Cash Test", "account_type": "cash", "initial_balance": 2_000_000},
    )
    assert acc_res.status_code == 200, acc_res.text
    cash_id = acc_res.json()["account"]["id"]

    p_res = web_client.put(
        "/api/settings/periods/2026/12",
        json={
            "monthly_budget": 1_700_000,
            "default_daily_budget": 54_838,
            "savings_percentage": 80,
            "reward_percentage": 10,
            "next_month_buffer_percentage": 10,
            "maximum_reward": 100_000,
        },
    )
    assert p_res.status_code == 200, p_res.text

    tx_res = web_client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-02",
            "amount": 426_500,
            "category_id": makan["id"],
            "account_id": cash_id,
            "description": "Belanja awal",
        },
    )
    assert tx_res.status_code == 200, tx_res.text

    dash = web_client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-04").json()
    pbs = dash["period_balance_summary"]
    assert pbs["remaining_days"] == 28
    assert pbs["safe_daily_remaining"] == 45_482
    assert pbs["safe_daily_remaining_formatted"] == "Rp45.482"
    assert "," not in pbs["safe_daily_remaining_formatted"]
