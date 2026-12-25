"""Golden Master test lintas 2 periode berantai untuk mengunci integritas akuntansi."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web.main import create_app


@pytest.fixture()
def gm_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "golden_master.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_golden_master_two_chained_periods_full_accounting(gm_client: TestClient) -> None:
    """Skenario penuh 2 periode berantai: dompet, pemasukan, transfer berbiaya, harian, non-harian, utang, cicilan, bunga otomatis."""
    # 1. Buat 3 dompet dengan saldo awal total Rp15.500.000
    bca = gm_client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    gopay = gm_client.post(
        "/api/wallets/accounts",
        json={"name": "GoPay", "account_type": "ewallet", "initial_balance": 500_000},
    ).json()["account"]
    seabank = gm_client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "savings", "initial_balance": 10_000_000},
    ).json()["account"]

    # Aktifkan bunga harian otomatis SeaBank mulai 2026-12-26 (3.65% p.a., pajak 20% saldo > 7,5jt -> Rp800/hari net)
    auto_cfg = gm_client.put(
        f"/api/wallets/accounts/{seabank['id']}/automation",
        json={
            "interest_enabled": True,
            "interest_rate_pa": 3.65,
            "interest_frequency": "daily",
            "interest_day_count": 365,
            "interest_rounding": "floor_rupiah",
            "interest_start_date": "2026-12-26",
            "interest_tax_mode": "auto_id_7_5m",
            "admin_fee_enabled": False,
        },
    )
    assert auto_cfg.status_code == 200, auto_cfg.text

    # Kategori harian & non-harian
    cats = {c["name"]: c["id"] for c in gm_client.get("/api/meta").json()["categories"]}
    makan_id = cats["Makanan & Minuman"]
    special_cat = gm_client.post(
        "/api/settings/categories",
        json={"name": "Relationship", "budget_scope": "special"},
    ).json()["category"]

    # 2. Setup Periode 1 (2026-12): awalnya 1-31 Des, lalu otomatis dipotong ke 1-25 Des saat periode 2 dimulai
    assert (
        gm_client.put(
            "/api/budget-planner/2026/12",
            json={
                "funding_mode": "manual",
                "monthly_budget": 2_500_000,
                "default_daily_budget": 100_000,
                "effective_start_date": "2026-12-01",
                "update_effective_start_date": True,
                "effective_end_date": "2026-12-31",
                "update_effective_end_date": True,
            },
        ).status_code
        == 200
    )

    # Periode 1 aktivitas keuangan:
    # - Pemasukan +Rp6.000.000 ke BCA
    assert (
        gm_client.post(
            "/api/wallets/incomes",
            json={
                "account_id": bca["id"],
                "entry_date": "2026-12-02",
                "amount": 6_000_000,
                "source": "Gaji",
                "notes": "Gaji Desember",
            },
        ).status_code
        == 200
    )
    # - Transfer Rp1.000.000 BCA -> GoPay dengan biaya admin Rp2.500 (masuk pengeluaran Harian)
    assert (
        gm_client.post(
            "/api/wallets/transfers",
            json={
                "from_account_id": bca["id"],
                "to_account_id": gopay["id"],
                "transfer_date": "2026-12-05",
                "amount": 1_000_000,
                "fee_amount": 2_500,
                "notes": "Top up GoPay",
            },
        ).status_code
        == 200
    )
    # - Belanja Harian GoPay Rp197.500 (total Harian P1 = Rp2.500 fee + Rp197.500 = Rp200.000)
    assert (
        gm_client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-10",
                "amount": 197_500,
                "category_id": makan_id,
                "account_id": gopay["id"],
                "description": "Makan harian periode 1",
            },
        ).status_code
        == 200
    )
    # - Belanja Non-Harian BCA: Rp400.000 kategori special + Rp150.000 is_reward=True (total Non-Harian P1 = Rp550.000)
    assert (
        gm_client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-12",
                "amount": 400_000,
                "category_id": special_cat["id"],
                "account_id": bca["id"],
                "description": "Dinner spesial P1",
            },
        ).status_code
        == 200
    )
    assert (
        gm_client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-15",
                "amount": 150_000,
                "category_id": makan_id,
                "account_id": bca["id"],
                "description": "Self reward P1",
                "is_reward": True,
            },
        ).status_code
        == 200
    )
    # - Utang masuk dompet +Rp1.000.000 ke BCA lalu pelunasan sebagian -Rp350.000 dari BCA
    loan_id = gm_client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-12-18",
            "counterparty": "Budi",
            "description": "Pinjaman talangan",
            "total_amount": 1_000_000,
            "personal_share": 0,
            "reimbursable_amount": 1_000_000,
            "account_id": bca["id"],
        },
    ).json()["item"]["id"]
    assert (
        gm_client.post(
            f"/api/reimbursements/{loan_id}/payments",
            json={"account_id": bca["id"], "amount": 350_000, "payment_date": "2026-12-22"},
        ).status_code
        == 200
    )

    # 3. Mulai Periode 2 berantai lintas tahun: 2026-12-26 .. 2027-01-24 (30 hari, budget Rp3.000.000 = Rp100rb/hari)
    start_p2 = gm_client.post(
        "/api/periods/start-new",
        json={
            "start_date": "2026-12-26",
            "end_date": "2027-01-24",
            "monthly_budget": 3_000_000,
            "copy_previous_plan": True,
        },
    )
    assert start_p2.status_code == 200, start_p2.text
    p2_info = start_p2.json()
    assert p2_info["year"] == 2027
    assert p2_info["month"] == 1
    assert p2_info["trimmed_previous_period"]["end_date"] == "2026-12-25"
    assert p2_info["trimmed_previous_period"]["active_days"] == 25

    # Periode 2 aktivitas keuangan (as_of_date = 2026-12-30 -> 5 hari berjalan):
    # - Pemasukan +Rp2.000.000 ke BCA
    assert (
        gm_client.post(
            "/api/wallets/incomes",
            json={
                "account_id": bca["id"],
                "entry_date": "2026-12-26",
                "amount": 2_000_000,
                "source": "Bonus",
                "notes": "Bonus akhir tahun",
            },
        ).status_code
        == 200
    )
    # - Belanja Harian GoPay: 5 x Rp50.000 = Rp250.000
    for day in range(26, 31):
        assert (
            gm_client.post(
                "/api/transactions",
                json={
                    "transaction_date": f"2026-12-{day:02d}",
                    "amount": 50_000,
                    "category_id": makan_id,
                    "account_id": gopay["id"],
                    "description": f"Makan P2 hari {day}",
                },
            ).status_code
            == 200
        )
    # - Belanja Non-Harian P2: Rp300.000 special BCA + Rp120.000 reward GoPay (total = Rp420.000)
    assert (
        gm_client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-27",
                "amount": 300_000,
                "category_id": special_cat["id"],
                "account_id": bca["id"],
                "description": "Kado tahun baru",
            },
        ).status_code
        == 200
    )
    assert (
        gm_client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-29",
                "amount": 120_000,
                "category_id": makan_id,
                "account_id": gopay["id"],
                "description": "Traktir reward P2",
                "is_reward": True,
            },
        ).status_code
        == 200
    )

    # 4. Trigger dashboard P2 pada 2026-12-30 (menjalankan bunga otomatis SeaBank 5 hari: 26..30 Des = +Rp4.000)
    dash_p2 = gm_client.get("/api/dashboard?year=2027&month=1&as_of_date=2026-12-30").json()
    dash_p1 = gm_client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-30").json()

    # 5. Verifikasi saldo tiap dompet EXACT
    wallets = gm_client.get("/api/wallets?year=2027&month=1&as_of_date=2026-12-30").json()
    acc_by_name = {a["name"]: a["current_balance"] for a in wallets["accounts"]}
    assert acc_by_name["Bank BCA"] == 11_797_500
    assert acc_by_name["GoPay"] == 932_500
    assert acc_by_name["SeaBank"] == 10_004_000
    assert sum(acc_by_name.values()) == 22_734_000

    # 6. Verifikasi total kekayaan bersih EXACT (konservasi akuntansi)
    ov = gm_client.get("/api/wealth/overview?year=2027&month=1&as_of_date=2026-12-30").json()
    nw = ov["net_worth"]
    assert nw["wallet_cash_balance"] == 22_734_000
    assert nw["active_payables"] == 650_000
    assert nw["net_worth"] == 22_084_000
    expected_conservation = 15_500_000 + 8_000_000 + 4_000 - (200_000 + 550_000 + 250_000 + 420_000)
    assert nw["net_worth"] == expected_conservation

    # 7. Verifikasi jatah harian & sisa kemarin tidak terpengaruh Non-Harian di kedua periode
    assert dash_p1["monthly_summary"]["core_budget_expense"] == 200_000
    assert dash_p1["monthly_summary"]["accumulated_rollover"] == 2_300_000

    assert dash_p2["monthly_summary"]["core_budget_expense"] == 250_000
    assert dash_p2["hero"]["daily_base_budget"] == 100_000
    assert dash_p2["hero"]["usable_opening_rollover"] == 200_000
    assert dash_p2["hero"]["effective_available_today"] == 300_000
    assert dash_p2["hero"]["actual_today"] == 50_000
    assert dash_p2["monthly_summary"]["accumulated_rollover"] == 250_000

    # 8. Verifikasi total pengeluaran di rich_analytics = Harian + Non-Harian di kedua periode
    cm_p1 = dash_p1["rich_analytics"]["category_map"]
    assert cm_p1["daily_spent"] == 200_000
    assert cm_p1["non_daily_spent"] == 550_000
    assert cm_p1["total_spent"] == 750_000
    assert cm_p1["total_spent"] == cm_p1["daily_spent"] + cm_p1["non_daily_spent"]

    cm_p2 = dash_p2["rich_analytics"]["category_map"]
    assert cm_p2["daily_spent"] == 250_000
    assert cm_p2["non_daily_spent"] == 420_000
    assert cm_p2["total_spent"] == 670_000
    assert cm_p2["total_spent"] == cm_p2["daily_spent"] + cm_p2["non_daily_spent"]

    # Verifikasi tren multi-periode memuat kedua periode secara kronologis
    trends = dash_p2["rich_analytics"]["period_trends"]
    assert len(trends) == 2
    assert trends[0]["year"] == 2026 and trends[0]["month"] == 12
    assert trends[0]["income_total"] == 6_000_000
    assert trends[0]["total_spent"] == 750_000
    assert trends[1]["year"] == 2027 and trends[1]["month"] == 1
    assert trends[1]["income_total"] == 2_000_000
    assert trends[1]["total_spent"] == 670_000
    assert trends[1]["net_saved"] == 1_330_000
