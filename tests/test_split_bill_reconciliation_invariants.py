"""Pengujian invarian kebenaran Split Bill, Mutasi Rekening, Rekonsiliasi, & Google Sheets Sync Mode Bersih."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.main import create_app


def _d(val: Any) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "invariants.db") -> Path:
    db_file = tmp_path / name
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    return db_file


def _assert_single_source_of_truth(client: TestClient, expected_balances: dict[int, Decimal], *, year: int = 2026, month: int = 12, as_of: str = "2026-12-19") -> None:
    """Pastikan saldo setiap rekening identik sampai ke sen di Dashboard, Dompet, Mutasi, dan Kekayaan."""
    params = {"year": year, "month": month, "as_of_date": as_of}
    dash = client.get("/api/dashboard", params=params).json()
    wallets = client.get("/api/wallets", params=params).json()
    wealth = client.get("/api/wealth/overview", params=params).json()

    dash_map = {int(a["id"]): _d(a["current_balance"]) for a in dash["ledger_summary"]["accounts"]}
    wal_map = {int(a["id"]): _d(a["current_balance"]) for a in wallets["accounts"]}
    wal_ledger_map = {int(a["id"]): _d(a["current_balance"]) for a in wallets["ledger_summary"]["accounts"]}

    total_expected = Decimal("0.00")
    for acc_id, exp in expected_balances.items():
        exp_d = _d(exp)
        total_expected += exp_d
        assert dash_map[acc_id] == exp_d, f"Dashboard mismatch acc {acc_id}: {dash_map[acc_id]} != {exp_d}"
        assert wal_map[acc_id] == exp_d, f"Wallets mismatch acc {acc_id}: {wal_map[acc_id]} != {exp_d}"
        assert wal_ledger_map[acc_id] == exp_d, f"Wallets ledger mismatch acc {acc_id}: {wal_ledger_map[acc_id]} != {exp_d}"

        mut = client.get(f"/api/wallets/accounts/{acc_id}/mutations", params={"mutation_type": "all"}).json()
        assert _d(mut["account"]["current_balance"]) == exp_d
        summary = mut["summary"]
        opening_d = _d(summary["opening_balance"])
        in_d = _d(summary["total_in"])
        out_d = _d(summary["total_out"])
        net_d = _d(summary["net_change"])
        closing_d = _d(summary["closing_balance"])
        assert in_d - out_d == net_d, f"Mutasi summary net mismatch acc {acc_id}: {in_d} - {out_d} != {net_d}"
        assert opening_d + net_d == closing_d, f"Mutasi opening+net != closing acc {acc_id}"
        assert closing_d == exp_d, f"Mutasi closing != expected acc {acc_id}: {closing_d} != {exp_d}"
        if mut["mutations"]:
            # Mutasi terurut terbaru di atas -> running_balance index 0 wajib sama dengan saldo akhir
            assert _d(mut["mutations"][0]["running_balance"]) == exp_d
            assert len(mut["mutations"]) == int(summary["total_count_all"])
        else:
            assert _d(mut["account"]["initial_balance"]) == exp_d

    # Total kas dompet di Mode Kekayaan harus identik dengan jumlah saldo seluruh rekening
    assert _d(wealth["net_worth"]["wallet_cash_balance"]) == total_expected


def _create_base_accounts(client: TestClient) -> tuple[int, int, int]:
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 1_000_000},
    ).json()["account"]["id"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "Seabank", "account_type": "bank", "initial_balance": 500_000},
    ).json()["account"]["id"]
    cats = client.get("/api/settings").json()["categories"]
    food_cat_id = int(cats[0]["id"])
    return int(bca), int(seabank), food_cat_id


def test_repro1_split_bill_edit_wallet_moves_all_components_zero_double_deduction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduksi bug #1: 2 Split Bill (Warkop Brewok Prime Rp20.000 & SSB Malang Blimbing Rp20.350) dipindah BCA -> Seabank."""
    _setup_env(tmp_path, monkeypatch, "repro1.db")

    with TestClient(create_app()) as client:
        client.put(
            "/api/settings/periods/2026/12",
            json={
                "monthly_budget": 3_000_000,
                "default_daily_budget": 100_000,
                "savings_percentage": 80,
                "reward_percentage": 10,
                "next_month_buffer_percentage": 10,
                "maximum_reward": 100_000,
                "rollover_release_percentage": 100,
            },
        )
        bca, seabank, cat_id = _create_base_accounts(client)

        sb1_payload = {
            "transaction_date": "2026-12-10",
            "merchant": "Warkop Brewok Prime",
            "category_id": cat_id,
            "payer_type": "self",
            "payer_name": "Saya",
            "account_id": bca,
            "participants": ["Saya", "Pujo", "Budi"],
            "items": [
                {
                    "item_name": "Kopi Susu",
                    "qty": 1,
                    "unit_price": 15_000,
                    "assignments": [{"participant": "Saya", "qty": 1}],
                },
                {
                    "item_name": "Kopi Brewok Pujo",
                    "qty": 1,
                    "unit_price": 20_000,
                    "assignments": [{"participant": "Pujo", "qty": 1}],
                },
                {
                    "item_name": "Es Teh Budi",
                    "qty": 1,
                    "unit_price": 10_000,
                    "assignments": [{"participant": "Budi", "qty": 1}],
                },
            ],
        }
        sb2_payload = {
            "transaction_date": "2026-12-11",
            "merchant": "SSB Malang Blimbing",
            "category_id": cat_id,
            "payer_type": "self",
            "payer_name": "Saya",
            "account_id": bca,
            "participants": ["Saya", "Pujo", "Rina"],
            "items": [
                {
                    "item_name": "Soto Ayam Saya",
                    "qty": 1,
                    "unit_price": 18_000,
                    "assignments": [{"participant": "Saya", "qty": 1}],
                },
                {
                    "item_name": "Soto Ayam Pujo",
                    "qty": 1,
                    "unit_price": 20_350,
                    "assignments": [{"participant": "Pujo", "qty": 1}],
                },
                {
                    "item_name": "Jeruk Rina",
                    "qty": 1,
                    "unit_price": 8_000,
                    "assignments": [{"participant": "Rina", "qty": 1}],
                },
            ],
        }

        sb1_res = client.post("/api/split-bills", json=sb1_payload)
        assert sb1_res.status_code == 200, sb1_res.text
        sb1 = sb1_res.json()["item"]

        sb2_res = client.post("/api/split-bills", json=sb2_payload)
        assert sb2_res.status_code == 200, sb2_res.text
        sb2 = sb2_res.json()["item"]

        # Awalnya kedua split bill memotong BCA: 45.000 + 46.350 = 91.350
        _assert_single_source_of_truth(
            client,
            {bca: Decimal("908650.00"), seabank: Decimal("500000.00")},
        )

        # Edit #1 melalui endpoint PUT /api/split-bills/{id}: BCA -> Seabank
        sb1_edit_res = client.put(f"/api/split-bills/{sb1['id']}", json={**sb1_payload, "account_id": seabank})
        assert sb1_edit_res.status_code == 200, sb1_edit_res.text

        # Edit #2 melalui endpoint PUT /api/transactions/{linked_tx_id}: BCA -> Seabank
        tx2_edit_res = client.put(
            f"/api/transactions/{sb2['linked_transaction_id']}",
            json={
                "transaction_date": "2026-12-11",
                "amount": sb2["personal_share"],
                "category_id": cat_id,
                "description": "[Split Bill] SSB Malang Blimbing",
                "account_id": seabank,
                "is_reward": False,
                "is_complete": True,
            },
        )
        assert tx2_edit_res.status_code == 200, tx2_edit_res.text

        # BCA wajib kembali utuh 100% (0 sisa mutasi & 0 talangan), Seabank terpotong tepat 91.350
        _assert_single_source_of_truth(
            client,
            {bca: Decimal("1000000.00"), seabank: Decimal("408650.00")},
        )
        bca_mut = client.get(f"/api/wallets/accounts/{bca}/mutations", params={"mutation_type": "all"}).json()
        assert bca_mut["mutations"] == []
        assert bca_mut["orphan_count"] == 0

        reimbs = client.get("/api/reimbursements").json()["items"]
        assert len(reimbs) == 4
        assert all(int(r["account_id"]) == seabank for r in reimbs)
        assert all(int(r["account_id"]) != bca for r in reimbs)

        # Cek filter Utang & Piutang di Mutasi Seabank menampilkan semua talangan
        sea_debt_mut = client.get(
            f"/api/wallets/accounts/{seabank}/mutations",
            params={"mutation_type": "settlement"},
        ).json()
        assert len(sea_debt_mut["mutations"]) == 4


def test_repro2_split_bill_delete_and_restore_zero_orphans_no_resurrection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduksi bug #2: hapus Split Bill (setelah create & setelah edit pindah dompet) + undo restore + sync roundtrip."""
    _setup_env(tmp_path, monkeypatch, "repro2.db")
    fake_wb = FakeSpreadsheet()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "fake-sheet-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    with TestClient(create_app()) as client:
        bca, seabank, cat_id = _create_base_accounts(client)

        sb_payload = {
            "transaction_date": "2026-12-12",
            "merchant": "Warkop Brewok Prime",
            "category_id": cat_id,
            "payer_type": "self",
            "payer_name": "Saya",
            "account_id": bca,
            "participants": ["Saya", "Pujo", "Doni"],
            "items": [
                {"item_name": "Kopi Saya", "qty": 1, "unit_price": 12_000, "assignments": [{"participant": "Saya", "qty": 1}]},
                {"item_name": "Kopi Pujo", "qty": 1, "unit_price": 20_000, "assignments": [{"participant": "Pujo", "qty": 1}]},
                {"item_name": "Snack Doni", "qty": 1, "unit_price": 15_000, "assignments": [{"participant": "Doni", "qty": 1}]},
            ],
        }
        sb_a = client.post("/api/split-bills", json=sb_payload).json()["item"]
        # Pindahkan sb_a ke Seabank lalu hapus lewat DELETE /api/split-bills/{id}
        client.put(f"/api/split-bills/{sb_a['id']}", json={**sb_payload, "account_id": seabank})
        del_a = client.delete(f"/api/split-bills/{sb_a['id']}")
        assert del_a.status_code == 200

        # Buat sb_b di bulan berbeda dari tampilan saat ini, lalu hapus lewat DELETE /api/transactions/{linked_tx_id}
        sb_b_payload = {**sb_payload, "transaction_date": "2026-11-28", "merchant": "SSB Malang Blimbing"}
        sb_b = client.post("/api/split-bills", json=sb_b_payload).json()["item"]
        del_b = client.delete(f"/api/transactions/{sb_b['linked_transaction_id']}")
        assert del_b.status_code == 200
        assert "Split Bill" in del_b.json()["message"]

        # Nol sisa di Utang/Piutang, Mutasi, dan saldo kembali persis semula
        assert client.get("/api/reimbursements").json()["items"] == []
        assert client.get("/api/split-bills").json()["items"] == []
        assert client.get("/api/reimbursements/orphans").json()["count"] == 0
        _assert_single_source_of_truth(
            client,
            {bca: Decimal("1000000.00"), seabank: Decimal("500000.00")},
        )

        # Push -> Pull roundtrip tidak boleh menghidupkan kembali Split Bill / talangan yang dihapus
        assert client.post("/api/sync/now", json={"direction": "push"}).status_code == 200
        assert client.post("/api/sync/now", json={"direction": "pull"}).status_code == 200
        assert client.get("/api/reimbursements").json()["items"] == []
        assert client.get("/api/split-bills").json()["items"] == []

        # Uji Undo Restore pada transaksi Split Bill: mengembalikan induk + seluruh talangan bersama
        after_accs = {a["name"]: int(a["id"]) for a in client.get("/api/wallets").json()["accounts"]}
        bca_after = after_accs["BCA"]
        seabank_after = after_accs["Seabank"]
        sb_c_res = client.post(
            "/api/split-bills",
            json={**sb_payload, "account_id": bca_after, "merchant": "Bakso Solo"},
        )
        assert sb_c_res.status_code == 200, sb_c_res.text
        sb_c = sb_c_res.json()["item"]
        tx_c_id = sb_c["linked_transaction_id"]
        assert client.delete(f"/api/transactions/{tx_c_id}").status_code == 200
        assert client.get("/api/reimbursements").json()["items"] == []
        assert client.post(f"/api/transactions/{tx_c_id}/restore").status_code == 200
        assert len(client.get("/api/reimbursements").json()["items"]) == 2
        assert len(client.get("/api/split-bills").json()["items"]) == 1
        _assert_single_source_of_truth(
            client,
            {bca_after: Decimal("953000.00"), seabank_after: Decimal("500000.00")},
        )


def test_legacy_orphan_split_bill_detection_and_safe_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulasi data sisa produksi (orphan): hapus langsung tx induk di DB lalu bersihkan aman lewat API."""
    db_file = _setup_env(tmp_path, monkeypatch, "orphans.db")

    with TestClient(create_app()) as client:
        bca, seabank, cat_id = _create_base_accounts(client)

        sb_payload = {
            "transaction_date": "2026-12-10",
            "merchant": "Warkop Brewok Prime",
            "category_id": cat_id,
            "payer_type": "self",
            "payer_name": "Saya",
            "account_id": bca,
            "participants": ["Saya", "Pujo"],
            "items": [
                {"item_name": "Kopi Saya", "qty": 1, "unit_price": 10_000, "assignments": [{"participant": "Saya", "qty": 1}]},
                {"item_name": "Kopi Pujo", "qty": 1, "unit_price": 20_000, "assignments": [{"participant": "Pujo", "qty": 1}]},
            ],
        }
        sb1 = client.post("/api/split-bills", json=sb_payload).json()["item"]
        sb2 = client.post(
            "/api/split-bills",
            json={**sb_payload, "merchant": "SSB Malang Blimbing", "items": [
                {"item_name": "Soto Saya", "qty": 1, "unit_price": 15_000, "assignments": [{"participant": "Saya", "qty": 1}]},
                {"item_name": "Soto Pujo", "qty": 1, "unit_price": 20_350, "assignments": [{"participant": "Pujo", "qty": 1}]},
            ]},
        ).json()["item"]
        # Buat satu pengeluaran normal di Seabank yang tidak boleh tersentuh
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-12",
                "amount": 25_000,
                "category_id": cat_id,
                "account_id": seabank,
                "description": "Parkir Seabank",
            },
        )

        # Simulasikan bug lama produksi: hanya transaksi induk yang ter-soft-delete, anak talangan tetap aktif di BCA
        with sqlite3.connect(str(db_file)) as conn:
            conn.execute(
                "UPDATE transactions SET deleted_at = '2026-12-12T10:00:00+00:00' WHERE id IN (?, ?)",
                (sb1["linked_transaction_id"], sb2["linked_transaction_id"]),
            )
            conn.commit()

        orph_res = client.get("/api/reimbursements/orphans").json()
        assert orph_res["count"] == 2
        assert _d(orph_res["total_amount"]) == Decimal("40350.00")

        bca_mut = client.get(f"/api/wallets/accounts/{bca}/mutations", params={"mutation_type": "all"}).json()
        assert bca_mut["orphan_count"] == 2
        assert all(m["is_orphan"] and m["deletable"] for m in bca_mut["mutations"])

        # Hapus satu orphan langsung dari endpoint DELETE /api/reimbursements/{id}
        first_orphan_id = orph_res["items"][0]["id"]
        assert client.delete(f"/api/reimbursements/{first_orphan_id}").status_code == 200
        assert client.get("/api/reimbursements/orphans").json()["count"] == 1

        # Bersihkan sisanya lewat endpoint massal cleanup-orphans
        cleanup = client.post("/api/reimbursements/cleanup-orphans", json={"account_id": bca}).json()
        assert cleanup["cleaned_count"] == 1
        assert client.get("/api/reimbursements/orphans").json()["count"] == 0
        assert client.get("/api/reimbursements").json()["items"] == []

        # Saldo BCA kembali penuh 1.000.000, Seabank tetap 475.000 (tidak tersentuh)
        _assert_single_source_of_truth(
            client,
            {bca: Decimal("1000000.00"), seabank: Decimal("475000.00")},
        )


def test_reconciliation_stability_full_lifecycle_and_two_clean_sheets_roundtrips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cocokkan Saldo + rangkaian penuh transaksi + bunga/admin + 2x roundtrip Google Sheets Sync Mode Bersih."""
    _setup_env(tmp_path, monkeypatch, "recon_sync.db")
    fake_wb = FakeSpreadsheet()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "fake-sheet-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    with TestClient(create_app()) as client:
        client.put(
            "/api/settings/periods/2026/12",
            json={
                "monthly_budget": 4_000_000,
                "default_daily_budget": 120_000,
                "savings_percentage": 80,
                "reward_percentage": 10,
                "next_month_buffer_percentage": 10,
                "maximum_reward": 100_000,
                "rollover_release_percentage": 100,
            },
        )
        bca, seabank, cat_id = _create_base_accounts(client)

        # 1. Pemasukan + edit pemasukan lintas dompet
        inc = client.post(
            "/api/wallets/incomes",
            json={"account_id": bca, "entry_date": "2026-12-01", "amount": 200_000, "source": "Bonus", "notes": "Awal"},
        ).json()["income"]
        client.put(
            f"/api/wallets/incomes/{inc['id']}",
            json={"account_id": seabank, "entry_date": "2026-12-02", "amount": 250_000, "source": "Bonus", "notes": "Pindah"},
        )
        exp_bca = Decimal("1000000.00")
        exp_sea = Decimal("750000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        # 2. Cocokkan saldo BCA ke Rp950.000 pada tanggal 2026-12-05 (mundur dari hari ini)
        rec = client.post(
            "/api/wallets/reconciliations",
            json={"account_id": bca, "actual_balance": 950_000, "reconciliation_date": "2026-12-05", "notes": "Cek m-Banking"},
        ).json()["reconciliation"]
        assert _d(rec["discrepancy_amount"]) == Decimal("-50000.00")
        exp_bca = Decimal("950000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        # 3. Pengeluaran biasa (tambah -> edit nominal -> hapus), harus bergerak presisi dari Rp950.000
        tx = client.post(
            "/api/transactions",
            json={"transaction_date": "2026-12-06", "amount": 30_000, "category_id": cat_id, "account_id": bca, "description": "Makan"},
        ).json()["transaction"]
        exp_bca -= Decimal("30000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        client.put(
            f"/api/transactions/{tx['id']}",
            json={"transaction_date": "2026-12-06", "amount": 45_000, "category_id": cat_id, "account_id": bca, "description": "Makan+"},
        )
        exp_bca -= Decimal("15000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        client.delete(f"/api/transactions/{tx['id']}")
        exp_bca += Decimal("45000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        # 4. Transfer dengan biaya admin & tanpa biaya admin
        tr_fee = client.post(
            "/api/wallets/transfers",
            json={"from_account_id": bca, "to_account_id": seabank, "transfer_date": "2026-12-07", "amount": 100_000, "fee_amount": 2_500, "notes": "Topup"},
        ).json()["transfer"]
        exp_bca -= Decimal("102500.00")
        exp_sea += Decimal("100000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        # 5. Split Bill + pelunasan sebagian + piutang tanpa rekening (tidak boleh memunculkan Dompet Utama)
        sb = client.post(
            "/api/split-bills",
            json={
                "transaction_date": "2026-12-08",
                "merchant": "Kafe Kopi",
                "category_id": cat_id,
                "payer_type": "self",
                "payer_name": "Saya",
                "account_id": bca,
                "participants": ["Saya", "Pujo"],
                "items": [
                    {"item_name": "Latte", "qty": 1, "unit_price": 25_000, "assignments": [{"participant": "Saya", "qty": 1}]},
                    {"item_name": "Matcha", "qty": 1, "unit_price": 30_000, "assignments": [{"participant": "Pujo", "qty": 1}]},
                ],
            },
        ).json()["item"]
        exp_bca -= Decimal("55000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        reimb_pujo = client.get("/api/reimbursements").json()["items"][0]
        client.post(
            f"/api/reimbursements/{reimb_pujo['id']}/payments",
            json={"account_id": seabank, "amount": 10_000, "payment_date": "2026-12-09", "notes": "Cicilan"},
        )
        exp_sea += Decimal("10000.00")
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea})

        # Piutang historis tanpa dompet (account_id=None) -> tidak boleh menciptakan rekening fiktif "Dompet Utama"
        client.post(
            "/api/reimbursements",
            json={
                "direction": "receivable",
                "transaction_date": "2026-12-03",
                "counterparty": "Andi",
                "description": "Piutang lama tunai",
                "total_amount": 50_000,
                "personal_share": 0,
                "reimbursable_amount": 50_000,
                "account_id": None,
            },
        )

        # 6. Bunga harian & biaya admin bulanan (affect budget & non-budget)
        client.put(
            f"/api/wallets/accounts/{seabank}/automation",
            json={
                "interest_enabled": True,
                "interest_rate_pa": 3.5,
                "interest_frequency": "daily",
                "interest_day": 1,
                "interest_day_count": 365,
                "interest_rounding": "round_nearest",
                "interest_start_date": "2026-12-10",
                "interest_tax_mode": "auto_20_if_gt_7_5m",
                "interest_tax_rate": 0,
                "admin_fee_enabled": True,
                "monthly_admin_fee": 10_000,
                "admin_fee_day": 10,
                "admin_fee_affects_budget": True,
            },
        )
        run_res = client.post("/api/wallets/automation/run", json={"as_of_date": "2026-12-10"})
        assert run_res.status_code == 200
        # Ambil saldo presisi setelah bunga+admin berjalan
        wal_after_auto = client.get("/api/wallets", params={"year": 2026, "month": 12, "as_of_date": "2026-12-10"}).json()
        exp_bca = _d(next(a["current_balance"] for a in wal_after_auto["accounts"] if a["id"] == bca))
        exp_sea = _d(next(a["current_balance"] for a in wal_after_auto["accounts"] if a["id"] == seabank))
        _assert_single_source_of_truth(client, {bca: exp_bca, seabank: exp_sea}, as_of="2026-12-10")

        # 7. Google Sheets Sync Mode Bersih Roundtrip x2 (tidak ada drift, tidak ada double admin fee, tidak ada Dompet Utama)
        for round_idx in range(2):
            push_res = client.post("/api/sync/now", json={"direction": "push"})
            assert push_res.status_code == 200, f"Push #{round_idx + 1} gagal: {push_res.text}"
            pull_res = client.post("/api/sync/now", json={"direction": "pull"})
            assert pull_res.status_code == 200, f"Pull #{round_idx + 1} gagal: {pull_res.text}"

            after_wal = client.get("/api/wallets", params={"year": 2026, "month": 12, "as_of_date": "2026-12-10"}).json()
            names = [a["name"] for a in after_wal["accounts"]]
            assert "Dompet Utama" not in names, f"Rekening fiktif Dompet Utama muncul: {names}"
            by_name = {a["name"]: _d(a["current_balance"]) for a in after_wal["accounts"]}
            assert by_name["BCA"] == exp_bca, f"Round {round_idx + 1} BCA drift: {by_name['BCA']} != {exp_bca}"
            assert by_name["Seabank"] == exp_sea, f"Round {round_idx + 1} Seabank drift: {by_name['Seabank']} != {exp_sea}"

        # 8. Hapus entri Cocokkan Saldo -> saldo BCA naik kembali persis sebesar Rp50.000
        all_recons = client.get("/api/wallets", params={"year": 2026, "month": 12, "as_of_date": "2026-12-10"}).json()["reconciliations"]
        bca_rec = next(r for r in all_recons if r["account_name"] == "BCA")
        assert client.delete(f"/api/wallets/reconciliations/{bca_rec['id']}").status_code == 200
        after_del_rec = client.get("/api/wallets", params={"year": 2026, "month": 12, "as_of_date": "2026-12-10"}).json()
        by_name_after = {a["name"]: _d(a["current_balance"]) for a in after_del_rec["accounts"]}
        assert by_name_after["BCA"] == exp_bca + Decimal("50000.00")
        assert by_name_after["Seabank"] == exp_sea
        # Transfer fee cleanup sanity
        assert tr_fee["id"] is not None
