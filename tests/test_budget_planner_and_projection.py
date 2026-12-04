"""Pengujian Visual Budget Planner (sumber saldo akun, slider kategori, preset) & Analitik Proyeksi Otomatis."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from utils.budget_calendar import format_rupiah_mobile_cell
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "planner_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_budget_planner_account_slider_funding_and_category_allocations(client: TestClient) -> None:
    """Mode tarik saldo akun menghitung total budget & sisa aman tiap akun, dan alokasi kategori tersimpan akurat."""
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "bank", "initial_balance": 2_000_000},
    ).json()["account"]

    meta = client.get("/api/meta").json()
    cats = meta["categories"]
    c1, c2, c3 = cats[0]["id"], cats[1]["id"], cats[2]["id"]

    # Tarik 20% dari BCA (1.000.000) + 50% dari SeaBank (1.000.000) = 2.000.000
    save_res = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "accounts",
            "funding_sources": [
                {"account_id": bca["id"], "percentage": 20},
                {"account_id": seabank["id"], "percentage": 50},
            ],
            "category_allocations": [
                {"category_id": c1, "percentage": 50},
                {"category_id": c2, "percentage": 30},
                {"category_id": c3, "percentage": 20},
            ],
        },
    )
    assert save_res.status_code == 200
    payload = save_res.json()
    assert payload["funding_mode"] == "accounts"
    assert payload["period"]["monthly_budget"] == 2_000_000
    assert payload["total_from_accounts"] == 2_000_000
    assert payload["total_allocated_pct"] == 100

    # Verifikasi sisa saldo aman per akun
    by_acc = {s["account_id"]: s for s in payload["funding_sources"]}
    assert by_acc[bca["id"]]["drawn_amount"] == 1_000_000
    assert by_acc[bca["id"]]["remaining_safe_balance"] == 4_000_000
    assert by_acc[seabank["id"]]["drawn_amount"] == 1_000_000
    assert by_acc[seabank["id"]]["remaining_safe_balance"] == 1_000_000

    # Verifikasi alokasi kategori dan konversi rupiah
    by_cat = {c["category_id"]: c for c in payload["category_allocations"]}
    assert by_cat[c1]["allocated_amount"] == 1_000_000
    assert by_cat[c2]["allocated_amount"] == 600_000
    assert by_cat[c3]["allocated_amount"] == 400_000

    # Validasi tolak total kategori > 100%
    bad = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 2_000_000,
            "category_allocations": [
                {"category_id": c1, "percentage": 60},
                {"category_id": c2, "percentage": 50},
            ],
        },
    )
    assert bad.status_code == 422


def test_budget_planner_presets_and_dashboard_projection_insights(client: TestClient) -> None:
    """Preset rekomendasi riwayat & analitik proyeksi otomatis di Dashboard (surplus vs estimasi tanggal habis)."""
    # Buat target budget 3.000.000 (100.000/hari) untuk Nov 2026 (30 hari)
    res_save = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "default_daily_budget": 100_000,
        },
    )
    assert res_save.status_code == 200

    cats = client.get("/api/meta").json()["categories"]
    makan_id = cats[0]["id"]
    trans_id = cats[1]["id"]

    # Belanja boros di 10 hari pertama: 2.000.000 (burn rate 200.000/hari -> harus estimasi habis sebelum akhir bulan)
    for day in range(1, 11):
        r = client.post(
            "/api/transactions",
            json={
                "transaction_date": f"2026-11-{day:02d}",
                "amount": 200_000,
                "category_id": makan_id if day <= 7 else trans_id,
                "description": f"Belanja hari {day}",
            },
        )
        assert r.status_code == 200

    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    proj = dash["projection"]
    assert proj["burn_rate_daily"] == 200_000
    assert proj["burn_rate_pct_of_daily_budget"] == 200.0
    assert proj["adaptive_daily_limit"] < 100_000
    assert proj["estimated_depletion_date"] is not None
    assert proj["estimated_depletion_date"].startswith("2026-11-")
    assert proj["status_tone"] in ("yellow", "red")

    # Preset rekomendasi riwayat harus mencerminkan dominasi kategori makan (~70%)
    planner = client.get("/api/budget-planner?year=2026&month=11&as_of_date=2026-11-10").json()
    hist_preset = planner["presets"]["history"]["percentages"]
    assert sum(hist_preset.values()) == 100
    assert hist_preset[str(makan_id)] > hist_preset[str(trans_id)]


def test_calendar_mobile_compact_format_and_api_mobile_text(client: TestClient) -> None:
    """Format sel kalender HP super ringkas (anti-kepotong) dan hadir di respons /api/calendar."""
    assert format_rupiah_mobile_cell(0) == "0"
    assert format_rupiah_mobile_cell(35_000) == "35rb"
    assert format_rupiah_mobile_cell(265_000) == "265rb"
    assert format_rupiah_mobile_cell(1_250_000) == "1,2jt"
    assert format_rupiah_mobile_cell(12_000_000) == "12jt"

    client.post("/api/settings/load-demo", json={"reference_date": "2026-11-15"})
    cal = client.get("/api/calendar?year=2026&month=11&as_of_date=2026-11-15").json()
    cells = [c for w in cal["weeks"] for c in w if c is not None]
    assert len(cells) == 30
    for c in cells:
        assert "mobile_text" in c
        assert len(c["mobile_text"]) <= 6
