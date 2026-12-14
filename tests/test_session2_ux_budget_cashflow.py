"""Unit & Integration Tests untuk Sesi 2:
- Budget Harian Dinamis di Kalender (single/multi-date override, auto-rebalance, weekday/weekend preset, rollover, SQLite & Google Sheets roundtrip)
- Integrasi Kas 3 Lapis + Pos Terkunci (+ Kunci Dana, Pakai, Lepas ke Dana Bebas, Tautan Dompet, Defisit Kas)
- Endpoint Mutasi per Rekening bergaya m-Banking & Timeline Riwayat Transaksi (Transfer, Pemasukan, Edit/Hapus Rollback 2 Dompet, 0% Budget Pollution)
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def s2_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "session2_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client, db_file


def test_dynamic_daily_budget_overrides_auto_rebalance_rollover_and_sheets_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Custom jatah per tanggal, multi-select, preset Weekday/Weekend, auto-rebalance, rollover, dan roundtrip Sheets."""
    gsync.reset_runtime_sync_state()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1TestSession2DynamicDaily_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db1 = tmp_path / "s2_node1.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db1))

    with TestClient(create_app()) as c1:
        # Buat periode November 2026 (30 hari): target bulanan Rp3.000.000
        assert (
            c1.put(
                "/api/settings/periods/2026/11",
                json={
                    "monthly_budget": 3_000_000,
                    "default_daily_budget": 100_000,
                    "savings_percentage": 80,
                    "reward_percentage": 10,
                    "next_month_buffer_percentage": 10,
                    "maximum_reward": 100_000,
                    "rollover_release_percentage": 100,
                    "max_daily_rollover_cap": 0,
                    "protected_savings_buffer": 0,
                },
            ).status_code
            == 200
        )

        # Single-date override: 2026-11-10 -> Rp300.000
        r_single = c1.put(
            "/api/calendar/overrides",
            json={
                "year": 2026,
                "month": 11,
                "dates": ["2026-11-10"],
                "custom_amount": 300_000,
                "notes": "Acara keluarga",
            },
        )
        assert r_single.status_code == 200
        dyn1 = r_single.json()["dynamic_plan"]
        assert dyn1["override_count"] == 1
        assert dyn1["override_total"] == 300_000
        assert dyn1["remaining_for_non_overrides"] == 2_700_000
        assert dyn1["non_override_active_days"] == 29
        assert dyn1["is_over_allocated"] is False

        # Multi-date override: 2026-11-14 & 2026-11-15 -> Rp250.000/hari
        r_multi = c1.put(
            "/api/calendar/overrides",
            json={
                "year": 2026,
                "month": 11,
                "dates": ["2026-11-14", "2026-11-15"],
                "custom_amount": 250_000,
            },
        )
        assert r_multi.status_code == 200
        dyn2 = r_multi.json()["dynamic_plan"]
        assert dyn2["override_count"] == 3
        assert dyn2["override_total"] == 800_000
        assert dyn2["remaining_for_non_overrides"] == 2_200_000
        assert dyn2["non_override_active_days"] == 27
        # 2.200.000 dibagi rata ke 27 hari -> Rp81.481 (+Rp1 pada sisa hari) sehingga total bulanan tepat Rp3.000.000
        assert dyn2["auto_rebalanced_daily_amount"] == 81_481
        assert dyn2["total_planned_monthly"] == 3_000_000

        # Cek kalender & rollover menggunakan jatah custom + hasil auto-rebalance
        cal = c1.get("/api/calendar?year=2026&month=11&as_of_date=2026-11-10").json()
        flat_cells = {c["date"]: c for w in cal["weeks"] for c in w if c is not None}
        assert flat_cells["2026-11-10"]["is_custom_override"] is True
        assert flat_cells["2026-11-10"]["daily_base_budget"] == 300_000
        assert flat_cells["2026-11-01"]["is_custom_override"] is False
        assert flat_cells["2026-11-01"]["daily_base_budget"] in (81_481, 81_482)

        # Catat pengeluaran Rp200.000 pada 2026-11-10 -> tidak over karena jatah hari itu Rp300.000
        cats = c1.get("/api/meta").json()["categories"]
        c1.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 200_000,
                "category_id": cats[0]["id"],
                "description": "Makan malam spesial",
            },
        )
        day10 = c1.get("/api/calendar/day?date=2026-11-10&year=2026&month=11&as_of_date=2026-11-10").json()
        assert day10["day_summary"]["is_custom_override"] is True
        assert day10["day_summary"]["daily_base_budget"] == 300_000
        assert day10["day_summary"]["actual_today"] == 200_000
        assert day10["day_summary"]["effective_available_today"] > 300_000
        assert day10["day_summary"]["status_code"] != "over"

        # Uji warning jika total override melebihi target bulanan
        warn_res = c1.put(
            "/api/calendar/overrides",
            json={
                "year": 2026,
                "month": 11,
                "dates": [
                    "2026-11-20",
                    "2026-11-21",
                    "2026-11-22",
                    "2026-11-23",
                    "2026-11-24",
                ],
                "custom_amount": 500_000,
            },
        )
        assert warn_res.status_code == 200
        warn_plan = warn_res.json()["dynamic_plan"]
        assert warn_plan["is_over_allocated"] is True
        assert warn_plan["warning_message"]

        # Reset otomatis 5 tanggal besar -> kembali normal
        rst = c1.put(
            "/api/calendar/overrides",
            json={
                "year": 2026,
                "month": 11,
                "dates": [
                    "2026-11-20",
                    "2026-11-21",
                    "2026-11-22",
                    "2026-11-23",
                    "2026-11-24",
                ],
                "reset_to_auto": True,
            },
        )
        assert rst.json()["dynamic_plan"]["is_over_allocated"] is False
        assert rst.json()["dynamic_plan"]["override_count"] == 3

        # Preset cepat Weekday vs Weekend (Senin-Jumat 80k, Sabtu-Minggu 150k)
        preset_res = c1.post(
            "/api/calendar/overrides/preset",
            json={
                "year": 2026,
                "month": 11,
                "preset_type": "weekday_weekend",
                "weekday_amount": 80_000,
                "weekend_amount": 150_000,
            },
        )
        assert preset_res.status_code == 200
        cal_preset = c1.get("/api/calendar?year=2026&month=11&as_of_date=2026-11-10").json()
        preset_cells = {c["date"]: c for w in cal_preset["weeks"] for c in w if c is not None}
        # 2026-11-01 adalah Minggu (weekend), 2026-11-02 adalah Senin (weekday)
        assert preset_cells["2026-11-01"]["daily_base_budget"] == 150_000
        assert preset_cells["2026-11-02"]["daily_base_budget"] == 80_000

        gsync.flush_pending_sheets_sync(timeout=5.0)

    # Cold-boot di database SQLite kedua -> jatah harian custom harus pulih via Google Sheets
    db2 = tmp_path / "s2_node2.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db2))

    with TestClient(create_app()) as c2:
        cal2 = c2.get("/api/calendar?year=2026&month=11&as_of_date=2026-11-10").json()
        cells2 = {c["date"]: c for w in cal2["weeks"] for c in w if c is not None}
        assert cells2["2026-11-01"]["is_custom_override"] is True
        assert cells2["2026-11-01"]["daily_base_budget"] == 150_000
        assert cells2["2026-11-02"]["daily_base_budget"] == 80_000

    gsync.reset_runtime_sync_state()


def test_kas_3_lapis_single_source_and_locked_pocket_use_and_release(s2_client) -> None:
    """Single source of truth Kas 3 Lapis di semua endpoint + tautan dompet + Pakai + Lepas ke Dana Bebas."""
    client, _ = s2_client

    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "savings", "initial_balance": 3_000_000},
    ).json()["account"]

    # Target bulanan Rp2.000.000
    assert (
        client.put(
            "/api/settings/periods/2026/11",
            json={
                "monthly_budget": 2_000_000,
                "default_daily_budget": 70_000,
                "savings_percentage": 80,
                "reward_percentage": 10,
                "next_month_buffer_percentage": 10,
                "maximum_reward": 100_000,
            },
        ).status_code
        == 200
    )

    cats = client.get("/api/meta").json()["categories"]
    c_makan = cats[0]["id"]

    # Belanja operasional Rp200.000 dari BCA -> saldo total 7.800.000, sisa budget operasional 1.800.000
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 200_000,
                "category_id": c_makan,
                "account_id": bca["id"],
                "description": "Belanja harian",
            },
        ).status_code
        == 200
    )

    # Buat Pos Terkunci Rp1.500.000 disimpan di SeaBank
    create_lp = client.post(
        "/api/locked-pockets?year=2026&month=11&as_of_date=2026-11-12",
        json={
            "name": "Bayar Kos",
            "pocket_type": "routine_obligation",
            "allocated_amount": 1_500_000,
            "source_account_id": seabank["id"],
            "notes": "Kos bulanan",
        },
    )
    assert create_lp.status_code == 200
    pocket = create_lp.json()["item"]
    assert pocket["account_id"] == seabank["id"]

    # Pastikan Kas 3 Lapis identik di Dashboard, Budget Planner, Pos Terkunci, dan Dompet
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-12").json()
    plan = client.get("/api/budget-planner?year=2026&month=11&as_of_date=2026-11-12").json()
    lps = client.get("/api/locked-pockets?year=2026&month=11&as_of_date=2026-11-12").json()
    wal = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-12").json()

    expected_cl = {
        "total_saldo_kas": 7_800_000,
        "sisa_budget_operasional": 1_800_000,
        "sisa_pos_terkunci": 1_500_000,
        "dana_bebas_murni": 4_500_000,
        "is_cash_deficit": False,
    }
    for payload in (dash, plan, lps, wal):
        cl = payload["cash_three_layers"]
        for k, v in expected_cl.items():
            assert cl[k] == v
        assert cl["total_saldo_kas"] == (
            cl["sisa_budget_operasional"] + cl["sisa_pos_terkunci"] + cl["dana_bebas_murni"]
        )

    # Kartu dompet SeaBank menampilkan Terkunci Rp1.500.000 | Bebas Rp1.500.000
    wal_seabank = next(a for a in wal["accounts"] if a["id"] == seabank["id"])
    assert wal_seabank["locked_amount"] == 1_500_000
    assert wal_seabank["free_amount"] == 1_500_000
    dash_seabank = next(a for a in dash["ledger_summary"]["accounts"] if a["id"] == seabank["id"])
    assert dash_seabank["locked_amount"] == 1_500_000
    assert dash_seabank["free_amount"] == 1_500_000

    # Aksi 'Pakai' Pos Terkunci Rp600.000: memotong saldo SeaBank + sisa Pos Terkunci, 0% memengaruhi budget harian!
    before_budget_rem_today = dash["hero"]["remaining_today"]
    use_res = client.post(
        f"/api/locked-pockets/{pocket['id']}/use?year=2026&month=11&as_of_date=2026-11-12",
        json={
            "transaction_date": "2026-11-12",
            "amount": 600_000,
            "account_id": seabank["id"],
            "category_id": c_makan,
            "description": "DP sewa kos",
        },
    )
    assert use_res.status_code == 200
    assert use_res.json()["item"]["remaining_amount"] == 900_000
    assert use_res.json()["cash_three_layers"]["dana_bebas_murni"] == 4_500_000
    assert use_res.json()["cash_three_layers"]["sisa_pos_terkunci"] == 900_000

    dash_after_use = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-12").json()
    assert dash_after_use["hero"]["remaining_today"] == before_budget_rem_today
    assert dash_after_use["monthly_summary"]["core_budget_expense"] == 200_000
    seabank_after_use = next(a for a in dash_after_use["ledger_summary"]["accounts"] if a["id"] == seabank["id"])
    assert seabank_after_use["current_balance"] == 2_400_000
    assert seabank_after_use["locked_amount"] == 900_000
    assert seabank_after_use["free_amount"] == 1_500_000

    # Aksi 'Lepas ke Dana Bebas': 1-klik menutup pos & mengembalikan Rp900.000 ke Dana Bebas Murni
    rel_res = client.post(
        f"/api/locked-pockets/{pocket['id']}/release?year=2026&month=11&as_of_date=2026-11-12"
    )
    assert rel_res.status_code == 200
    assert rel_res.json()["released_amount"] == 900_000
    assert rel_res.json()["item"]["is_active"] is False
    assert rel_res.json()["item"]["remaining_amount"] == 0
    cl_after_release = rel_res.json()["cash_three_layers"]
    assert cl_after_release["sisa_pos_terkunci"] == 0
    assert cl_after_release["dana_bebas_murni"] == 5_400_000

    # Uji status Defisit Kas jika Pos Terkunci melebihi Dana Bebas Murni
    deficit_lp = client.post(
        "/api/locked-pockets?year=2026&month=11&as_of_date=2026-11-12",
        json={
            "name": "Target Ekstra Besar",
            "pocket_type": "savings_buffer",
            "allocated_amount": 6_000_000,
        },
    )
    assert deficit_lp.status_code == 200
    cl_def = deficit_lp.json()["cash_three_layers"]
    assert cl_def["is_cash_deficit"] is True
    assert cl_def["dana_bebas_murni"] == -600_000


def test_account_mutations_drawer_and_unified_transactions_transfer_rollback(s2_client) -> None:
    """Endpoint mutasi per rekening + Transfer di Riwayat Transaksi + filter baru + 0% budget impact + edit/hapus rollback 2 dompet."""
    client, _ = s2_client

    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": 4_000_000},
    ).json()["account"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "savings", "initial_balance": 1_000_000},
    ).json()["account"]
    cats = client.get("/api/meta").json()["categories"]
    c_makan = cats[0]["id"]

    assert (
        client.put(
            "/api/settings/periods/2026/11",
            json={
                "monthly_budget": 2_000_000,
                "default_daily_budget": 66_000,
            },
        ).status_code
        == 200
    )

    # 1. Pemasukan Rp2.000.000 ke BCA
    assert (
        client.post(
            "/api/wallets/incomes",
            json={
                "account_id": bca["id"],
                "entry_date": "2026-11-01",
                "amount": 2_000_000,
                "source": "Gaji",
                "notes": "Gaji awal bulan",
            },
        ).status_code
        == 200
    )

    # 2. Pengeluaran harian Rp100.000 dari BCA
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-05",
                "amount": 100_000,
                "category_id": c_makan,
                "account_id": bca["id"],
                "description": "Makan siang tim",
            },
        ).status_code
        == 200
    )

    # 3. Transfer Rp1.500.000 dari BCA -> SeaBank dengan biaya admin Rp2.500
    tr_create = client.post(
        "/api/wallets/transfers",
        json={
            "from_account_id": bca["id"],
            "to_account_id": seabank["id"],
            "transfer_date": "2026-11-08",
            "amount": 1_500_000,
            "fee_amount": 2_500,
            "notes": "Top up tabungan SeaBank",
        },
    )
    assert tr_create.status_code == 200
    transfer_id = tr_create.json()["transfer"]["id"]

    # Verifikasi saldo setelah transfer
    w_now = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    bal_bca = next(a for a in w_now["accounts"] if a["id"] == bca["id"])["current_balance"]
    bal_sea = next(a for a in w_now["accounts"] if a["id"] == seabank["id"])["current_balance"]
    assert bal_bca == 4_397_500
    assert bal_sea == 2_500_000

    # Verifikasi Mutasi Drawer BCA bergaya m-Banking
    mut_bca = client.get(f"/api/wallets/accounts/{bca['id']}/mutations?year=2026&month=11&as_of_date=2026-11-10")
    assert mut_bca.status_code == 200
    mut_data = mut_bca.json()
    kinds_bca = [m["kind"] for m in mut_data["mutations"]]
    assert "income" in kinds_bca
    assert "expense" in kinds_bca
    assert "transfer" in kinds_bca
    assert mut_data["mutations"][0]["running_balance"] == 4_397_500

    mut_only_tr = client.get(
        f"/api/wallets/accounts/{seabank['id']}/mutations?year=2026&month=11&mutation_type=transfer"
    ).json()
    assert len(mut_only_tr["mutations"]) == 1
    assert mut_only_tr["mutations"][0]["delta_amount"] == 1_500_000

    # Verifikasi Unified Timeline di Transaksi -> Riwayat
    tx_all = client.get("/api/transactions?year=2026&month=11&as_of_date=2026-11-10").json()
    entry_kinds = [it["entry_kind"] for it in tx_all["items"]]
    assert "transfer" in entry_kinds
    assert "income" in entry_kinds
    assert "budget" in entry_kinds

    # 0% Pokok Transfer masuk ke Budget Harian / Total Uang Keluar!
    assert tx_all["totals"]["core_budget_expense"] == 102_500
    assert tx_all["totals"]["total_cash_outflow"] == 102_500
    assert tx_all["totals"]["transfer_total"] == 1_500_000
    assert tx_all["totals"]["income_total"] == 2_000_000

    tr_item = next(it for it in tx_all["items"] if it["entry_kind"] == "transfer")
    assert tr_item["route_label"] == "BCA -> SeaBank"
    assert tr_item["badge_label"] == "Transfer"

    # Uji filter jenis & pencarian Transfer di Riwayat
    tx_tr_only = client.get("/api/transactions?year=2026&month=11&kind=transfer").json()
    assert len(tx_tr_only["items"]) == 1
    assert tx_tr_only["items"][0]["entity_id"] == transfer_id

    tx_search = client.get("/api/transactions?year=2026&month=11&search=SeaBank").json()
    assert any(it["entity_kind" if "entity_kind" in it else "entry_kind"] == "transfer" for it in tx_search["items"])

    # Edit Transfer langsung dari Riwayat -> Rp500.000 tanpa admin fee: kedua saldo dompet & biaya admin terupdate otomatis!
    tr_upd = client.put(
        f"/api/wallets/transfers/{transfer_id}",
        json={
            "from_account_id": bca["id"],
            "to_account_id": seabank["id"],
            "transfer_date": "2026-11-08",
            "amount": 500_000,
            "fee_amount": 0,
            "notes": "Revisi top up",
        },
    )
    assert tr_upd.status_code == 200
    w_edited = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    assert next(a for a in w_edited["accounts"] if a["id"] == bca["id"])["current_balance"] == 5_400_000
    assert next(a for a in w_edited["accounts"] if a["id"] == seabank["id"])["current_balance"] == 1_500_000
    tx_after_edit = client.get("/api/transactions?year=2026&month=11&as_of_date=2026-11-10").json()
    assert tx_after_edit["totals"]["core_budget_expense"] == 100_000

    # Hapus Transfer langsung dari Riwayat -> kedua saldo dompet kembali ke sebelum transfer
    tr_del = client.delete(f"/api/wallets/transfers/{transfer_id}")
    assert tr_del.status_code == 200
    w_deleted = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-10").json()
    assert next(a for a in w_deleted["accounts"] if a["id"] == bca["id"])["current_balance"] == 5_900_000
    assert next(a for a in w_deleted["accounts"] if a["id"] == seabank["id"])["current_balance"] == 1_000_000
