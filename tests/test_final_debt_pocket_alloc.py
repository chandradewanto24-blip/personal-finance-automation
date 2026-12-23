"""Pengujian PR penutup: Utang Masuk Dompet (Poin 1) dan Pos Terkunci di Alokasi Budget Planner (Poin 2)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from database.bootstrap import ensure_clean_database_ready
from services.budget_service import BudgetControlService
from tests.test_google_sheets_sync import FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "final_pr_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc, db_file


def test_payable_loan_into_wallet_mutations_settlement_net_worth_and_sheets(
    sandbox, tmp_path: Path
) -> None:
    """Utang masuk dompet menaikkan saldo dompet & mutasi, menjaga budget harian Rp0, Net Worth netral, dan roundtrip Sheets."""
    client, db_file = sandbox

    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 1_000_000},
    ).json()["account"]
    client.put(
        "/api/budget-planner/2026/11",
        json={"funding_mode": "manual", "monthly_budget": 1_500_000, "default_daily_budget": 50_000},
    )
    cats = client.get("/api/meta").json()["categories"]
    cat_id = cats[0]["id"]

    # Validasi tolak pinjaman masuk dompet jika personal_share > 0
    bad_personal = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-10",
            "counterparty": "Budi",
            "total_amount": 500_000,
            "personal_share": 50_000,
            "reimbursable_amount": 500_000,
            "account_id": bca["id"],
        },
    )
    assert bad_personal.status_code == 422

    # Validasi tolak pinjaman masuk dompet jika terhubung Split Bill
    bad_split = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-10",
            "counterparty": "Budi",
            "total_amount": 500_000,
            "personal_share": 0,
            "reimbursable_amount": 500_000,
            "account_id": bca["id"],
            "split_bill_id": 99,
        },
    )
    assert bad_split.status_code == 422

    # 1. Catat Pinjaman Masuk Dompet Rp500.000 ke BCA
    loan_res = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-10",
            "counterparty": "Budi",
            "description": "Pinjaman dana talangan",
            "category_id": cat_id,
            "total_amount": 500_000,
            "personal_share": 0,
            "reimbursable_amount": 500_000,
            "split_count": 1,
            "account_id": bca["id"],
        },
    )
    assert loan_res.status_code == 200
    loan = loan_res.json()["item"]
    assert loan["direction"] == "payable"
    assert loan["account_id"] == bca["id"]
    assert loan["personal_share"] == 0
    assert "masuk ke BCA" in loan_res.json()["message"]

    # Saldo dompet +500k, budget harian tetap Rp0
    wallets = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    assert wallets["accounts"][0]["current_balance"] == 1_500_000
    cl = wallets["cash_three_layers"]
    assert cl["total_saldo_kas"] == 1_500_000
    assert cl["saldo_efektif"] == 1_000_000

    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    assert dash["monthly_summary"]["core_budget_expense"] == 0

    # Mutasi rekening menampilkan +Rp500.000 (Pencairan Utang)
    mut = client.get(f"/api/wallets/accounts/{bca['id']}/mutations").json()
    loan_events = [m for m in mut["mutations"] if m["badge"] == "Pencairan Utang"]
    assert len(loan_events) == 1
    assert loan_events[0]["delta_amount"] == 500_000
    assert loan_events[0]["running_balance"] == 1_500_000

    # Net Worth tetap netral: kas naik +500k, utang naik +500k -> Net Worth = 1.000.000
    ov = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-10").json()
    nw = ov["net_worth"]
    assert nw["wallet_cash_balance"] == 1_500_000
    assert nw["active_payables"] == 500_000
    assert nw["net_worth"] == 1_000_000

    # Roundtrip Google Sheets (ekspor tab Utang_Piutang + tarik ke DB kosong)
    src_svc = BudgetControlService.from_sqlite(db_file)
    payloads = gsync._build_sheet_payloads(src_svc, as_of_date=date(2026, 11, 10))
    reimb_rows = payloads[gsync.TAB_REIMBURSEMENTS]
    assert reimb_rows[1][1] == "Pinjaman Masuk Dompet"
    assert reimb_rows[1][9] == "BCA"

    parsed = gsync._parse_reimbursements_sheet([[str(c) for c in r] for r in reimb_rows])
    assert len(parsed) == 1
    assert parsed[0]["direction"] == "payable"
    assert parsed[0]["account_name"] == "BCA"

    fake_wb = FakeSpreadsheet()
    for tab_name, rows in payloads.items():
        ws = fake_wb.add_worksheet(tab_name)
        ws.rows = [[str(c) for c in r] for r in rows]

    fresh_db = tmp_path / "fresh_pull.db"
    ensure_clean_database_ready(fresh_db)
    fresh_svc = BudgetControlService.from_sqlite(fresh_db)
    pull_res = gsync.pull_from_sheets(
        fresh_svc,
        db_path=fresh_db,
        as_of_date=date(2026, 11, 10),
        spreadsheet=fake_wb,
        refresh_derived_tabs=False,
    )
    assert pull_res["synced"] is True
    pulled_reimbs = fresh_svc.list_reimbursements()
    assert len(pulled_reimbs) == 1
    assert pulled_reimbs[0].direction == "payable"
    assert pulled_reimbs[0].account_name == "BCA"
    pulled_bca = next(a for a in fresh_svc.list_accounts() if a.name == "BCA")
    assert pulled_bca.current_balance == 1_500_000

    # 2. Cicilan sebagian Rp200.000 + Pelunasan Rp300.000 dari BCA
    assert (
        client.post(
            f"/api/reimbursements/{loan['id']}/payments",
            json={"account_id": bca["id"], "amount": 200_000, "payment_date": "2026-11-12"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/reimbursements/{loan['id']}/settle",
            json={"settlement_account_id": bca["id"], "settlement_date": "2026-11-15"},
        ).status_code
        == 200
    )
    w_settled = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert w_settled["accounts"][0]["current_balance"] == 1_000_000
    nw_settled = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()["net_worth"]
    assert nw_settled["active_payables"] == 0
    assert nw_settled["net_worth"] == 1_000_000

    # 3. Hapus pinjaman mengembalikan saldo dompet
    temp_loan = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-16",
            "counterparty": "Andi",
            "total_amount": 400_000,
            "personal_share": 0,
            "reimbursable_amount": 400_000,
            "account_id": bca["id"],
        },
    ).json()["item"]
    assert client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-16").json()["accounts"][0]["current_balance"] == 1_400_000
    assert client.delete(f"/api/reimbursements/{temp_loan['id']}").status_code == 200
    assert client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-16").json()["accounts"][0]["current_balance"] == 1_000_000

    # 4. Ditalangin Belanja (perilaku lama tetap utuh: account_id kosong, potong budget)
    ditalangin = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-16",
            "counterparty": "Citra",
            "description": "Nitip makan",
            "category_id": cat_id,
            "total_amount": 50_000,
            "personal_share": 50_000,
            "reimbursable_amount": 50_000,
            "account_id": None,
        },
    )
    assert ditalangin.status_code == 200
    assert client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-16").json()["accounts"][0]["current_balance"] == 1_000_000
    dash_after = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-16").json()
    assert dash_after["monthly_summary"]["core_budget_expense"] == 50_000


def test_locked_pocket_included_in_planner_allocations_and_deducted_from_slider_free_balance(
    sandbox,
) -> None:
    """Pos Terkunci masuk realisasi kategori teralokasi, mengurangi saldo bebas slider akun, dan tidak memotong jatah harian."""
    client, _ = sandbox

    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    pocket = client.post(
        "/api/locked-pockets",
        json={
            "name": "Kos & Makan",
            "pocket_type": "routine_obligation",
            "allocated_amount": 2_000_000,
            "account_id": bca["id"],
        },
    ).json()["item"]

    cats = client.get("/api/meta").json()["categories"]
    cat_alloc_id = cats[0]["id"]
    cat_unalloc_id = cats[1]["id"]

    # Cek saldo bebas akun sebelum simpan planner: 5jt - 2jt = 3jt
    p_before = client.get("/api/budget-planner?year=2026&month=11&as_of_date=2026-11-10").json()
    bca_src = next(s for s in p_before["funding_sources"] if s["account_id"] == bca["id"])
    assert bca_src["current_balance"] == 5_000_000
    assert bca_src["locked_amount"] == 2_000_000
    assert bca_src["available_free_balance"] == 3_000_000

    # Tarik 50% dari BCA (50% dari saldo bebas 3jt = 1,5jt, bukan 2,5jt!)
    save_res = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "accounts",
            "funding_sources": [{"account_id": bca["id"], "percentage": 50}],
            "category_allocations": [{"category_id": cat_alloc_id, "percentage": 50}],
        },
    )
    assert save_res.status_code == 200
    saved = save_res.json()
    assert saved["period"]["monthly_budget"] == 1_500_000
    bca_saved = next(s for s in saved["funding_sources"] if s["account_id"] == bca["id"])
    assert bca_saved["drawn_amount"] == 1_500_000
    assert bca_saved["remaining_safe_balance"] == 1_500_000

    # Transaksi operasional Rp100.000 + Pos Terkunci Rp300.000 di kategori teralokasi
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 100_000,
                "category_id": cat_alloc_id,
                "account_id": bca["id"],
                "description": "Makan operasional",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 300_000,
                "category_id": cat_alloc_id,
                "account_id": bca["id"],
                "locked_pocket_id": pocket["id"],
                "description": "Makan dari pos terkunci",
            },
        ).status_code
        == 200
    )
    # Transaksi Pos Terkunci Rp50.000 di kategori yang TIDAK dialokasikan
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 50_000,
                "category_id": cat_unalloc_id,
                "account_id": bca["id"],
                "locked_pocket_id": pocket["id"],
                "description": "Transpor dari pos terkunci",
            },
        ).status_code
        == 200
    )

    p_after = client.get("/api/budget-planner?year=2026&month=11&as_of_date=2026-11-10").json()
    by_cat = {c["category_id"]: c for c in p_after["category_allocations"]}
    # Kategori teralokasi (50% dari 1,5jt = 750rb) menghitung operasional + pos terkunci
    assert by_cat[cat_alloc_id]["allocated_amount"] == 750_000
    assert by_cat[cat_alloc_id]["operational_spent_amount"] == 100_000
    assert by_cat[cat_alloc_id]["locked_pocket_spent_amount"] == 300_000
    assert by_cat[cat_alloc_id]["spent_amount"] == 400_000
    assert by_cat[cat_alloc_id]["remaining_amount"] == 350_000
    # Kategori tanpa alokasi tidak menggabungkan pos terkunci ke spent_amount
    assert by_cat[cat_unalloc_id]["spent_amount"] == 0
    assert by_cat[cat_unalloc_id]["locked_pocket_spent_amount"] == 50_000

    # Jatah harian dan Kas 3 Lapis tetap utuh & tidak dobel hitung
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    assert dash["monthly_summary"]["core_budget_expense"] == 100_000
    cl = dash["cash_three_layers"]
    assert cl["total_saldo_kas"] == 4_550_000
    assert cl["sisa_budget_operasional"] == 1_400_000
    assert cl["sisa_pos_terkunci"] == 1_650_000
    assert cl["dana_bebas_murni"] == 1_500_000
    assert (
        cl["total_saldo_kas"]
        == cl["sisa_budget_operasional"] + cl["sisa_pos_terkunci"] + cl["dana_bebas_murni"]
    )
