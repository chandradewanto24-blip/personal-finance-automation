"""Pengujian Akuntansi Bersih Talangan, Reimburse & Split Bill (2 Arah + Pelunasan 1 Klik)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "talangan_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_receivable_pure_reimbursement_zero_budget_impact_and_1click_settle(client: TestClient) -> None:
    """Saya Talangin murni (personal_share=0): saldo turun penuh, budget terpotong Rp0, lunas tidak jadi gaji."""
    client.put(
        "/api/settings/periods/2026/11",
        json={"monthly_budget": 3_000_000, "default_daily_budget": 100_000},
    )
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 2_000_000},
    ).json()["account"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "bank", "initial_balance": 500_000},
    ).json()["account"]

    # Talangin tiket kantor Rp400.000, porsi pribadi Rp0
    create_res = client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-11-10",
            "counterparty": "Kantor",
            "description": "Reimburse transport dinas",
            "total_amount": 400_000,
            "personal_share": 0,
            "split_count": 1,
            "account_id": bca["id"],
        },
    )
    assert create_res.status_code == 200
    reimb = create_res.json()["item"]
    assert reimb["reimbursable_amount"] == 400_000
    assert reimb["status"] == "open"

    # Saldo BCA turun Rp400.000 -> Rp1.600.000
    wallets = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    bca_after = next(a for a in wallets["accounts"] if a["id"] == bca["id"])
    assert bca_after["current_balance"] == 1_600_000

    # Budget harian terpotong Rp0
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    assert dash["monthly_summary"]["core_budget_expense"] == 0
    assert dash["hero"]["actual_today"] == 0

    # Meta open count = 1
    assert client.get("/api/meta").json()["open_reimbursements_count"] == 1

    # Pelunasan 1 klik masuk ke SeaBank -> saldo SeaBank jadi Rp900.000, pemasukan tetap Rp0!
    settle_res = client.post(
        f"/api/reimbursements/{reimb['id']}/settle",
        json={"settlement_account_id": seabank["id"], "settlement_date": "2026-11-12"},
    )
    assert settle_res.status_code == 200
    assert settle_res.json()["item"]["status"] == "settled"

    wallets2 = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-12").json()
    sb_after = next(a for a in wallets2["accounts"] if a["id"] == seabank["id"])
    assert sb_after["current_balance"] == 900_000
    assert wallets2["incomes_total"] == 0
    assert len(wallets2["incomes"]) == 0
    assert client.get("/api/meta").json()["open_reimbursements_count"] == 0


def test_receivable_split_bill_and_payable_friend_accounting(client: TestClient) -> None:
    """Split bill saya talangin 4 orang & ditalangin teman menjaga konservasi saldo dan budget harian."""
    client.put(
        "/api/settings/periods/2026/11",
        json={"monthly_budget": 3_000_000, "default_daily_budget": 100_000},
    )
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000},
    ).json()["account"]
    cat_id = client.get("/api/meta").json()["categories"][0]["id"]

    # 1. Split bill makan Rp200.000 dibagi 4 orang -> porsi pribadi Rp50.000, piutang Rp150.000
    r1 = client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-11-10",
            "counterparty": "Geng Kantor",
            "description": "Makan siang bareng",
            "category_id": cat_id,
            "total_amount": 200_000,
            "personal_share": 50_000,
            "split_count": 4,
            "account_id": bca["id"],
        },
    ).json()["item"]
    assert r1["reimbursable_amount"] == 150_000

    # Saldo BCA turun Rp200.000 -> Rp800.000, budget harian terpotong Rp50.000 saja!
    w1 = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    assert w1["accounts"][0]["current_balance"] == 800_000
    d1 = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    assert d1["monthly_summary"]["core_budget_expense"] == 50_000

    # 2. Ditalangin teman Rp30.000 (personal_share = 30.000, payable = 30.000)
    r2 = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-10",
            "counterparty": "Dina",
            "description": "Titip kopi",
            "category_id": cat_id,
            "total_amount": 30_000,
            "personal_share": 30_000,
            "reimbursable_amount": 30_000,
            "split_count": 1,
        },
    ).json()["item"]
    assert r2["direction"] == "payable"

    # Saldo BCA belum berubah (masih Rp800.000), tapi budget harian sekarang Rp80.000!
    w2 = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    assert w2["accounts"][0]["current_balance"] == 800_000
    d2 = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    assert d2["monthly_summary"]["core_budget_expense"] == 80_000

    # Bayar utang ke Dina via BCA -> saldo BCA berkurang Rp30.000 jadi Rp770.000, budget tetap Rp80.000
    assert (
        client.post(
            f"/api/reimbursements/{r2['id']}/settle",
            json={"settlement_account_id": bca["id"], "settlement_date": "2026-11-11"},
        ).status_code
        == 200
    )
    w3 = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-11").json()
    assert w3["accounts"][0]["current_balance"] == 770_000
    d3 = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-11").json()
    assert d3["monthly_summary"]["core_budget_expense"] == 80_000

    # Hapus r1 -> porsi pribadi Rp50.000 hilang & saldo BCA pulih +Rp200.000 -> Rp970.000
    assert client.delete(f"/api/reimbursements/{r1['id']}").status_code == 200
    w4 = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-11").json()
    assert w4["accounts"][0]["current_balance"] == 970_000
    d4 = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-11").json()
    assert d4["monthly_summary"]["core_budget_expense"] == 30_000
