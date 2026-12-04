"""Pengujian Mode Kekayaan (Net Worth CRUD, Snapshot MoM Growth, 6 Rasio Financial Checkup & Override Asumsi)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "wealth_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_net_worth_auto_cash_plus_assets_liabilities_crud_and_snapshots(client: TestClient) -> None:
    """Net Worth menggabungkan saldo Dompet + piutang talangan + aset investasi/tetap dikurangi utang."""
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 10_000_000},
    ).json()["account"]

    # Piutang talangan Rp500.000 (saldo BCA jadi 9.5jt, piutang 500rb -> Aset Kas tetap 10.000.000!)
    client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-11-05",
            "counterparty": "Kantor",
            "total_amount": 500_000,
            "personal_share": 0,
            "account_id": bca["id"],
        },
    )
    # Utang talangan Rp200.000 -> otomatis masuk Utang Jangka Pendek
    client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-06",
            "counterparty": "Budi",
            "total_amount": 200_000,
            "personal_share": 0,
            "reimbursable_amount": 200_000,
        },
    )

    # Tambah aset investasi & aset tetap
    inv = client.post(
        "/api/wealth/assets",
        json={
            "asset_group": "investment",
            "category": "Emas",
            "name": "Emas Antam 10g",
            "current_value": 15_000_000,
            "acquisition_value": 12_000_000,
        },
    ).json()["asset"]
    fix = client.post(
        "/api/wealth/assets",
        json={
            "asset_group": "fixed",
            "category": "Kendaraan",
            "name": "Motor Harian",
            "current_value": 20_000_000,
        },
    ).json()["asset"]

    # Tambah utang jangka panjang
    liab = client.post(
        "/api/wealth/liabilities",
        json={
            "liability_group": "long_term",
            "category": "Cicilan Motor",
            "name": "Cicilan Leasing",
            "remaining_amount": 4_800_000,
            "monthly_installment": 800_000,
        },
    ).json()["liability"]

    ov = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    nw = ov["net_worth"]
    assert nw["wallet_cash"] == 9_500_000
    assert nw["receivable_talangan"] == 500_000
    assert nw["cash_assets"] == 10_000_000
    assert nw["investment_assets"] == 15_000_000
    assert nw["fixed_assets"] == 20_000_000
    assert nw["total_assets"] == 45_000_000
    assert nw["payable_talangan"] == 200_000
    assert nw["short_term_liabilities"] == 200_000
    assert nw["long_term_liabilities"] == 4_800_000
    assert nw["total_liabilities"] == 5_000_000
    assert nw["net_worth"] == 40_000_000

    # Edit aset investasi -> 18.000.000, cek update Net Worth jadi 43.000.000
    assert (
        client.put(
            f"/api/wealth/assets/{inv['id']}",
            json={
                "asset_group": "investment",
                "category": "Emas",
                "name": "Emas Antam 10g",
                "current_value": 18_000_000,
                "acquisition_value": 12_000_000,
            },
        ).status_code
        == 200
    )

    # Simpan snapshot manual Okt 2026 (35.000.000) + capture otomatis Nov 2026 (43.000.000) -> growth +22.9%
    assert (
        client.post(
            "/api/wealth/snapshots",
            json={
                "year": 2026,
                "month": 10,
                "cash_assets": 10_000_000,
                "investment_assets": 10_000_000,
                "fixed_assets": 20_000_000,
                "short_term_liabilities": 0,
                "long_term_liabilities": 5_000_000,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/wealth/snapshots/capture",
            json={"year": 2026, "month": 11, "snapshot_date": "2026-11-15"},
        ).status_code
        == 200
    )

    ov2 = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    assert len(ov2["snapshots"]) == 2
    assert ov2["snapshots"][1]["net_worth"] == 43_000_000
    assert ov2["snapshots"][1]["mom_delta"] == 8_000_000
    assert ov2["snapshots"][1]["mom_growth_pct"] == pytest.approx(22.9, abs=0.2)

    # Hapus aset tetap & utang + snapshot
    assert client.delete(f"/api/wealth/assets/{fix['id']}").status_code == 200
    assert client.delete(f"/api/wealth/liabilities/{liab['id']}").status_code == 200
    assert client.delete("/api/wealth/snapshots/2026/10").status_code == 200


def test_six_financial_checkup_ratios_and_flexible_assumptions_override(client: TestClient) -> None:
    """6 Rasio Financial Checkup merespons override Dana Darurat, Pendapatan, dan Setoran Investasi secara akurat."""
    # Muat data contoh dulu
    client.post("/api/settings/load-demo", json={"reference_date": "2026-11-15"})

    ov_auto = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    ck_auto = ov_auto["checkup"]
    assert len(ck_auto["ratios"]) == 6
    ratio_keys = [r["key"] for r in ck_auto["ratios"]]
    assert ratio_keys == [
        "emergency_fund",
        "net_cash_flow",
        "debt_service_ratio",
        "saving_investment_ratio",
        "living_cost_ratio",
        "solvency_ratio",
    ]
    assert ck_auto["using_emergency_override"] is False

    # Override asumsi: Dana Darurat Rp40jt, Pendapatan Rp12jt, Investasi Rp3jt, Biaya Hidup Rp4jt -> semua sehat!
    save_asm = client.put(
        "/api/wealth/checkup-assumptions",
        json={
            "emergency_fund_override": 40_000_000,
            "monthly_income_override": 12_000_000,
            "monthly_saving_override": 3_000_000,
            "monthly_expense_override": 4_000_000,
        },
    )
    assert save_asm.status_code == 200

    ov_custom = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    ck = ov_custom["checkup"]
    assert ck["using_emergency_override"] is True
    assert ck["using_income_override"] is True
    assert ck["using_saving_override"] is True
    assert ck["using_expense_override"] is True
    assert ck["emergency_fund_amount"] == 40_000_000
    assert ck["monthly_income"] == 12_000_000
    assert ck["monthly_saving_investment"] == 3_000_000
    assert ck["monthly_expense"] == 4_000_000

    by_key = {r["key"]: r for r in ck["ratios"]}
    assert by_key["emergency_fund"]["status"] == "healthy"  # 40jt / (4jt + cicilan) >= 6x
    assert by_key["net_cash_flow"]["status"] == "healthy"
    assert by_key["saving_investment_ratio"]["status"] == "healthy"  # 3jt / 12jt = 25% >= 20%
    assert by_key["living_cost_ratio"]["status"] == "healthy"  # 4jt / 12jt = 33.3% < 60%
    assert ck["overall_score"] >= 85

    # Reset asumsi kembali ke otomatis (null semua)
    assert (
        client.put(
            "/api/wealth/checkup-assumptions",
            json={
                "emergency_fund_override": None,
                "monthly_income_override": None,
                "monthly_saving_override": None,
                "monthly_expense_override": None,
            },
        ).status_code
        == 200
    )
    ov_reset = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    assert ov_reset["checkup"]["using_emergency_override"] is False
    assert ov_reset["checkup"]["using_income_override"] is False
