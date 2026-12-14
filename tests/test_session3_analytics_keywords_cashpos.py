"""Unit & Integration Tests untuk Sesi 3:
- Posisi Kas 3 Lapis (Stacked Bar %, Pos Terkunci Progress, Saldo Efektif, Net Cashflow, Cash Runway, Proyeksi Saldo EOM 2 Skenario)
- Ganti Kategori 1-Klik (`PATCH /api/transactions/{id}/category`) + CRUD Kamus Keyword + Integrasi Parser Catat Cepat 1 Baris + Sheets Roundtrip
- Analitik Kategori Interaktif + Perbandingan Antar Bulan (MoM) + Drill-Down Detail Kategori
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def s3_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "session3_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client, db_file


def test_dashboard_cash_three_layers_runway_net_cashflow_and_2_scenario_projection(s3_client) -> None:
    """Memverifikasi perhitungan Kas 3 Lapis, Saldo Efektif, Cash Runway, Net Cashflow, dan Proyeksi Saldo Nyata EOM."""
    client, _ = s3_client

    # 1. Buat Dompet BCA (saldo awal 0 -> akan diisi via pemasukan) & Kategori
    acc_res = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA Test", "account_type": "bank", "initial_balance": 3_200_000},
    )
    assert acc_res.status_code == 200
    acc_id = acc_res.json()["account"]["id"]

    # 2. Catat Pemasukan bulan Nov 2026 sebesar Rp4.000.000 (saldo jadi Rp7.200.000 sebelum belanja)
    inc_res = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": acc_id,
            "entry_date": "2026-11-01",
            "amount": 4_000_000,
            "source": "Gaji Bulanan",
            "notes": "Gaji November",
        },
    )
    assert inc_res.status_code == 200

    # 3. Atur Target Budget Nov 2026: Rp3.000.000 (Rp100.000/hari, 30 hari)
    p_res = client.put(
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
    )
    assert p_res.status_code == 200

    meta = client.get("/api/meta").json()
    food_cat = next(c for c in meta["categories"] if c["name"] == "Makanan & Minuman")

    # 4. Catat pengeluaran operasional Rp1.500.000 sampai tanggal 10 (burn rate = 1.5jt / 10 = Rp150.000/hari)
    tx_res = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-10",
            "amount": 1_500_000,
            "category_id": food_cat["id"],
            "description": "Makan & groceries awal bulan",
            "account_id": acc_id,
        },
    )
    assert tx_res.status_code == 200

    # 5. Buat Pos Terkunci Rp1.000.000 lalu pakai Rp200.000 (sisa pos = Rp800.000)
    lp_res = client.post(
        "/api/locked-pockets",
        json={
            "name": "Tagihan Listrik & Internet",
            "pocket_type": "savings_buffer",
            "allocated_amount": 1_000_000,
            "account_id": acc_id,
        },
    )
    assert lp_res.status_code == 200
    pocket_id = lp_res.json()["item"]["id"]

    use_lp = client.post(
        f"/api/locked-pockets/{pocket_id}/use",
        json={
            "transaction_date": "2026-11-08",
            "amount": 200_000,
            "category_id": food_cat["id"],
            "description": "Bayar WiFi",
            "account_id": acc_id,
        },
    )
    assert use_lp.status_code == 200

    # 6. Catat Piutang Rp600.000 & Utang Rp100.000 (net +Rp500.000 -> Saldo Efektif = Saldo Kas + 500rb)
    # Catat via endpoint talangan tanpa memotong saldo operasional tambahan: talangan manual tanpa account_id
    r_piutang = client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-11-05",
            "counterparty": "Budi",
            "description": "Talangan makan kantor",
            "total_amount": 600_000,
            "personal_share": 0,
            "reimbursable_amount": 600_000,
        },
    )
    assert r_piutang.status_code == 200

    r_utang = client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-06",
            "counterparty": "Ani",
            "description": "Titipan patungan kado",
            "total_amount": 100_000,
            "personal_share": 0,
            "reimbursable_amount": 100_000,
        },
    )
    assert r_utang.status_code == 200

    # Saldo BCA akhir = 3.200.000 + 4.000.000 - 1.500.000 - 200.000 = 5.500.000
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
    cl = dash["cash_three_layers"]

    assert cl["total_saldo_kas"] == 5_500_000
    assert cl["sisa_budget_operasional"] == 1_500_000
    assert cl["sisa_pos_terkunci"] == 800_000
    assert cl["dana_bebas_murni"] == 3_200_000
    assert cl["is_cash_deficit"] is False
    assert cl["sisa_budget_pct"] + cl["sisa_pos_terkunci_pct"] + cl["dana_bebas_pct"] == pytest.approx(100.0, abs=0.2)

    # Progress Pos Terkunci aktif
    assert cl["active_locked_pockets_count"] == 1
    assert len(cl["locked_pockets_summary"]) == 1
    assert cl["locked_pockets_summary"][0]["target_amount"] == 1_000_000
    assert cl["locked_pockets_summary"][0]["used_amount"] == 200_000
    assert cl["locked_pockets_summary"][0]["remaining_amount"] == 800_000

    # Saldo Efektif (+Piutang / -Utang)
    assert cl["piutang_aktif"] == 600_000
    assert cl["utang_aktif"] == 100_000
    assert cl["piutang_utang_bersih"] == 500_000
    assert cl["saldo_efektif"] == 6_000_000

    # Net Cashflow (Masuk 4jt vs Keluar Riil 1.5jt + 200rb = 1.7jt -> Surplus +2.3jt)
    nc = cl["net_cashflow"]
    assert nc["total_masuk"] == 4_000_000
    assert nc["total_keluar_riil"] == 1_700_000
    assert nc["net_amount"] == 2_300_000
    assert nc["status"] == "surplus"

    # Cash Runway (Kas cair 5.5jt / burn rate 150rb = 36.7 hari vs base budget 100rb = 55.0 hari)
    cr = cl["cash_runway"]
    assert cr["burn_rate_daily"] == 150_000
    assert cr["base_daily_budget"] == 100_000
    assert cr["days_on_burn_rate"] == pytest.approx(36.7, abs=0.2)
    assert cr["days_on_base_budget"] == pytest.approx(55.0, abs=0.2)

    # Proyeksi Saldo Akhir Bulan 2 Skenario (remaining_days = 20)
    # Skenario 1 (Patuh Sisa Budget): 5.500.000 - 1.500.000 = 4.000.000
    # Skenario 2 (Lanjut Burn Rate 150rb x 20 hari = 3jt): 5.500.000 - 3.000.000 = 2.500.000
    cp = cl["cash_projection"]
    assert cp["remaining_days"] == 20
    assert cp["projected_end_patuh_budget"] == 4_000_000
    assert cp["projected_end_burn_rate"] == 2_500_000
    assert cp["delta_patuh_vs_burn"] == 1_500_000


def test_one_click_category_patch_kamus_keyword_parser_and_sheets_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Menguji ganti kategori 1-klik, saran keyword, prioritas Kamus Keyword pada parser, & roundtrip Google Sheets."""
    gsync.reset_runtime_sync_state()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1TestSession3KamusKeyword_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db1 = tmp_path / "s3_node1.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db1))

    with TestClient(create_app()) as c1:
        acc_res = c1.post(
            "/api/wallets/accounts",
            json={"name": "GoPay Test", "account_type": "ewallet", "initial_balance": 1_000_000},
        )
        assert acc_res.status_code == 200
        acc_id = acc_res.json()["account"]["id"]

        meta = c1.get("/api/meta").json()
        cats = {c["name"]: c["id"] for c in meta["categories"]}
        lainnya_id = cats["Lainnya"]
        makan_id = cats["Makanan & Minuman"]
        transport_id = cats["Transportasi"]

        # 1. Buat transaksi yang awalnya masuk kategori Lainnya
        tx_res = c1.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-11",
                "amount": 32_000,
                "category_id": lainnya_id,
                "description": "XyzMerchant Boba Brown Sugar",
                "account_id": acc_id,
            },
        )
        assert tx_res.status_code == 200
        tx_id = tx_res.json()["transaction"]["id"]

        # 2. Ganti kategori 1-klik ke Makanan & Minuman -> dapatkan suggested_keyword
        patch_res = c1.patch(
            f"/api/transactions/{tx_id}/category",
            json={"category_id": makan_id},
        )
        assert patch_res.status_code == 200
        patch_data = patch_res.json()
        assert patch_data["category_id"] == makan_id
        assert patch_data["category_name"] == "Makanan & Minuman"
        assert patch_data["suggested_keyword"] == "xyzmerchant"

        # Mutasi rekening harus memunculkan category_id & category_name terbaru untuk inline dropdown
        mut_res = c1.get(f"/api/wallets/accounts/{acc_id}/mutations?year=2026&month=11").json()
        tx_events = [m for m in mut_res["mutations"] if m["entity_type"] == "transaction"]
        assert len(tx_events) == 1
        assert tx_events[0]["category_id"] == makan_id
        assert tx_events[0]["category_name"] == "Makanan & Minuman"

        # 3. Simpan aturan ke Kamus Keyword
        kw_res = c1.post(
            "/api/settings/keywords",
            json={"keyword": "xyzmerchant", "category_id": makan_id},
        )
        assert kw_res.status_code == 200

        # Uji prioritas Kamus Keyword override heuristik bawaan ("bensin" normalnya Transportasi, ubah ke Makan)
        assert (
            c1.post(
                "/api/settings/keywords",
                json={"keyword": "kopi spesial", "category_id": transport_id},
            ).status_code
            == 200
        )

        # 4. Verifikasi parser Catat Cepat 1 Baris memprioritaskan Kamus Keyword
        parsed1 = c1.post(
            "/api/quick-input/parse",
            json={"text": "xyzmerchant caramel 28rb", "reference_date": "2026-11-12"},
        ).json()
        assert parsed1["category_id"] == makan_id
        assert parsed1["category_name"] == "Makanan & Minuman"

        parsed_override = c1.post(
            "/api/quick-input/parse",
            json={"text": "kopi spesial 40rb", "reference_date": "2026-11-12"},
        ).json()
        assert parsed_override["category_id"] == transport_id

        # 5. Sinkronisasi Push ke Sheets dan Pull di DB baru
        push_res = gsync.push_to_sheets(gsync.BudgetControlService.from_sqlite(db1), reason="category_keywords")
        assert push_res["synced"] is True

    db2 = tmp_path / "s3_node2.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db2))
    gsync.reset_runtime_sync_state()

    with TestClient(create_app()) as c2:
        pull_res = c2.post("/api/sync/now", json={"direction": "pull"})
        assert pull_res.status_code == 200

        settings2 = c2.get("/api/settings").json()
        kw_map = {k["keyword"]: k for k in settings2["category_keywords"]}
        assert "xyzmerchant" in kw_map
        assert kw_map["xyzmerchant"]["category_name"] == "Makanan & Minuman"

        # Hapus aturan keyword dan verifikasi terhapus
        del_res = c2.delete(f"/api/settings/keywords/{kw_map['xyzmerchant']['id']}")
        assert del_res.status_code == 200
        list_after = c2.get("/api/settings/keywords").json()["keywords"]
        assert all(k["keyword"] != "xyzmerchant" for k in list_after)


def test_category_analytics_mom_trends_and_drilldown_detail(s3_client) -> None:
    """Menguji endpoint Analitik Kategori, perbandingan MoM (tanpa/dengan data bulan lalu), tren, dan drill-down kategori."""
    client, _ = s3_client

    acc_res = client.post(
        "/api/wallets/accounts",
        json={"name": "Mandiri Test", "account_type": "bank", "initial_balance": 10_000_000},
    )
    acc_id = acc_res.json()["account"]["id"]

    meta = client.get("/api/meta").json()
    cats = {c["name"]: c["id"] for c in meta["categories"]}
    makan_id = cats["Makanan & Minuman"]
    transport_id = cats["Transportasi"]

    # Periode Nov 2026: Budget Rp3.000.000 + Alokasi Makan 30% (900rb) & Transport 20% (600rb)
    assert (
        client.put(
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

    assert (
        client.put(
            "/api/budget-planner/2026/11",
            json={
                "monthly_budget": 3_000_000,
                "default_daily_budget": 100_000,
                "savings_percentage": 80,
                "reward_percentage": 10,
                "next_month_buffer_percentage": 10,
                "funding_mode": "manual",
                "funding_sources": [],
                "category_allocations": [
                    {"category_id": makan_id, "percentage": 30},
                    {"category_id": transport_id, "percentage": 20},
                    {"category_id": cats["Lainnya"], "percentage": 50},
                ],
            },
        ).status_code
        == 200
    )

    # Catat pengeluaran bulan Nov saja dulu (Oktober masih kosong -> cek graceful missing prev month)
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-04",
                "amount": 500_000,
                "category_id": makan_id,
                "description": "Makan awal bulan",
                "account_id": acc_id,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-12",
                "amount": 550_000,
                "category_id": makan_id,
                "description": "Resto keluarga",
                "account_id": acc_id,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 500_000,
                "category_id": transport_id,
                "description": "BBM & Tol",
                "account_id": acc_id,
            },
        ).status_code
        == 200
    )

    no_prev = client.get("/api/analytics/categories?year=2026&month=11&as_of_date=2026-11-15").json()
    assert no_prev["mom_summary"]["has_prev_month_data"] is False
    assert no_prev["mom_summary"]["delta_pct"] is None
    assert no_prev["total_spent"] == 1_550_000

    # Sekarang tambah transaksi di Oktober 2026 untuk uji perbandingan MoM
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-10-15",
                "amount": 1_000_000,
                "category_id": makan_id,
                "description": "Makan Oktober",
                "account_id": acc_id,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-10-18",
                "amount": 1_000_000,
                "category_id": transport_id,
                "description": "Servis kendaraan Oktober",
                "account_id": acc_id,
            },
        ).status_code
        == 200
    )

    with_prev = client.get("/api/analytics/categories?year=2026&month=11&as_of_date=2026-11-15").json()
    mom = with_prev["mom_summary"]
    assert mom["has_prev_month_data"] is True
    assert mom["prev_total"] == 2_000_000
    assert mom["current_total"] == 1_550_000
    assert mom["delta_amount"] == -450_000
    assert mom["delta_pct"] == pytest.approx(-22.5, abs=0.1)
    assert mom["direction"] == "down"

    # Cek ranking & insights per kategori
    cats_analytics = {c["category_id"]: c for c in with_prev["categories"]}
    makan_row = cats_analytics[makan_id]
    assert makan_row["total_spent"] == 1_050_000
    assert makan_row["allocated_amount"] == 900_000
    assert makan_row["allocation_status"] == "over_limit"
    assert makan_row["tx_count"] == 2
    assert makan_row["avg_amount"] == 525_000
    assert makan_row["max_amount"] == 550_000
    assert makan_row["mom_delta"] == 50_000
    assert makan_row["mom_direction"] == "up"

    transport_row = cats_analytics[transport_id]
    assert transport_row["total_spent"] == 500_000
    assert transport_row["allocated_amount"] == 600_000
    assert transport_row["allocation_status"] == "near_limit"  # 500k / 600k = 83.3%

    assert len(with_prev["weekly_trends"]) == 5
    assert len(with_prev["monthly_trends"]) == 4

    # Uji endpoint Drill-Down Rincian Kategori
    detail = client.get(f"/api/categories/{makan_id}/detail?year=2026&month=11&as_of_date=2026-11-15").json()
    assert detail["category"]["id"] == makan_id
    assert detail["operational_spent"] == 1_050_000
    assert detail["allocated_amount"] == 900_000
    assert detail["pct_of_target"] == pytest.approx(116.7, abs=0.2)
    assert len(detail["transactions"]) == 2
    assert detail["transactions"][0]["description"] == "Resto keluarga"
