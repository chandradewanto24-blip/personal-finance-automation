"""Pengujian Kunci PIN Opsional (APP_PIN) dan Sinkronisasi Google Sheets 8 Tab (Roundtrip Penuh)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.auth import reset_pin_throttle_state
from web.main import create_app


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    gsync.reset_runtime_sync_state()
    reset_pin_throttle_state()
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("SYNC_SECRET", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    yield
    gsync.reset_runtime_sync_state()
    reset_pin_throttle_state()


def test_optional_pin_lock_flow_unlock_lock_and_exempt_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saat APP_PIN diatur, /api/* terkunci 401 sampai unlock berhasil, /healthz & webhook tetap terbuka."""
    db_file = tmp_path / "pin_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_PIN", "2580")

    with TestClient(create_app()) as client:
        # /healthz, /, dan /api/auth/status tetap bisa diakses tanpa PIN
        assert client.get("/healthz").status_code == 200
        assert client.get("/").status_code == 200
        st = client.get("/api/auth/status").json()
        assert st["pin_enabled"] is True
        assert st["unlocked"] is False

        # Endpoint data terkunci 401 PIN_REQUIRED
        blocked = client.get("/api/meta")
        assert blocked.status_code == 401
        assert blocked.json()["code"] == "PIN_REQUIRED"

        # PIN salah -> 401 PIN_INVALID
        wrong = client.post("/api/auth/unlock", json={"pin": "9999"})
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "PIN_INVALID"

        # PIN benar -> 200 + cookie HttpOnly aktif
        ok = client.post("/api/auth/unlock", json={"pin": "2580"})
        assert ok.status_code == 200
        assert ok.json()["unlocked"] is True

        # Sekarang endpoint /api/meta dan /api/dashboard terbuka
        assert client.get("/api/meta").status_code == 200
        assert client.get("/api/dashboard").status_code == 200
        assert client.get("/api/auth/status").json()["unlocked"] is True

        # Kunci kembali
        lock_res = client.post("/api/auth/lock")
        assert lock_res.status_code == 200
        assert client.get("/api/meta").status_code == 401


def test_google_sheets_8_tab_full_roundtrip_planner_talangan_wealth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seluruh data baru (Alokasi_Budget, Pos_Terkunci, Utang_Piutang, Split_Bill, Kekayaan_NetWorth, Override Checkup) roundtrip utuh."""
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1TestEightTabsRoundtrip_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db1 = tmp_path / "node1_8tabs.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db1))

    with TestClient(create_app()) as c1:
        assert set(fake_wb.worksheets_map.keys()) == set(gsync.ALL_TABS)
        assert len(gsync.ALL_TABS) == 10

        # 1. Buat akun & simpan Budget Planner (mode accounts + alokasi kategori)
        bca = c1.post(
            "/api/wallets/accounts",
            json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 10_000_000},
        ).json()["account"]
        cats = c1.get("/api/meta").json()["categories"]
        c_makan = cats[0]["id"]
        c_trans = cats[1]["id"]

        assert (
            c1.put(
                "/api/budget-planner/2026/11",
                json={
                    "funding_mode": "accounts",
                    "funding_sources": [{"account_id": bca["id"], "percentage": 30}],
                    "category_allocations": [
                        {"category_id": c_makan, "percentage": 60},
                        {"category_id": c_trans, "percentage": 40},
                    ],
                },
            ).status_code
            == 200
        )

        # 2. Catat split bill (total 200k, porsi pribadi 50k, piutang 150k)
        assert (
            c1.post(
                "/api/reimbursements",
                json={
                    "direction": "receivable",
                    "transaction_date": "2026-11-10",
                    "counterparty": "Tim Produk",
                    "description": "Kopi rapat",
                    "category_id": c_makan,
                    "total_amount": 200_000,
                    "personal_share": 50_000,
                    "split_count": 4,
                    "account_id": bca["id"],
                },
            ).status_code
            == 200
        )

        # 3. Catat aset investasi, utang, snapshot Net Worth, dan override asumsi Checkup
        assert (
            c1.post(
                "/api/wealth/assets",
                json={
                    "asset_group": "investment",
                    "category": "Saham",
                    "name": "BBCA Bluechip",
                    "current_value": 12_500_000,
                    "acquisition_value": 10_000_000,
                },
            ).status_code
            == 200
        )
        assert (
            c1.post(
                "/api/wealth/liabilities",
                json={
                    "liability_group": "short_term",
                    "category": "Kartu Kredit",
                    "name": "Tagihan KK",
                    "remaining_amount": 1_500_000,
                    "monthly_installment": 500_000,
                },
            ).status_code
            == 200
        )
        assert (
            c1.post(
                "/api/wealth/snapshots/capture",
                json={"year": 2026, "month": 11, "snapshot_date": "2026-11-15"},
            ).status_code
            == 200
        )
        assert (
            c1.put(
                "/api/wealth/checkup-assumptions",
                json={
                    "emergency_fund_override": 24_000_000,
                    "monthly_income_override": 11_000_000,
                    "monthly_saving_override": 2_500_000,
                },
            ).status_code
            == 200
        )

        gsync.flush_pending_sheets_sync(timeout=5.0)

    # Cold-boot di database SQLite baru (db2) -> otomatis pull dari Google Sheets!
    db2 = tmp_path / "node2_8tabs.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db2))

    with TestClient(create_app()) as c2:
        # Budget planner pulih utuh
        bp = c2.get("/api/budget-planner?year=2026&month=11&as_of_date=2026-11-15").json()
        assert bp["funding_mode"] == "accounts"
        assert bp["period"]["monthly_budget"] == 3_000_000
        assert bp["total_allocated_pct"] == 100

        # Talangan & saldo BCA pulih tanpa double-counting porsi split 50k!
        reimbs = c2.get("/api/reimbursements").json()
        assert len(reimbs["items"]) == 1
        assert reimbs["items"][0]["counterparty"] == "Tim Produk"
        assert reimbs["items"][0]["reimbursable_amount"] == 150_000

        w2 = c2.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
        assert w2["accounts"][0]["current_balance"] == 9_800_000
        d2 = c2.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-15").json()
        assert d2["monthly_summary"]["core_budget_expense"] == 50_000

        # Wealth assets, liabilities, snapshots, dan checkup overrides pulih utuh
        ov = c2.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
        assert len(ov["assets"]) == 1
        assert ov["assets"][0]["name"] == "BBCA Bluechip"
        assert len(ov["liabilities"]) == 1
        assert ov["liabilities"][0]["name"] == "Tagihan KK"
        assert len(ov["snapshots"]) == 1
        assert ov["assumptions"]["emergency_fund_override"] == 24_000_000
        assert ov["assumptions"]["monthly_income_override"] == 11_000_000
        assert ov["assumptions"]["monthly_saving_override"] == 2_500_000
