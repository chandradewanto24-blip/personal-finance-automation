"""Pengujian menyeluruh Web FastAPI, Cold-Boot Bersih 0, 5 Menu CRUD, Ekspor Excel 6 Sheet, & Kebersihan Kode."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from web.excel_export import SHEET_NAMES
from web.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def web_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """TestClient FastAPI dengan file SQLite sementara yang benar-benar bersih."""
    db_file = tmp_path / "web_sandbox_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    app = create_app()
    with TestClient(app) as client:
        yield client, db_file


def test_healthz_and_spa_index_served(web_client) -> None:
    """Endpoint /healthz merespons 200 OK dan root / menyajikan shell SPA HTML."""
    client, _ = web_client
    h = client.get("/healthz")
    assert h.status_code == 200
    assert h.json() == {"status": "ok", "backend": "sqlite"}

    home = client.get("/")
    assert home.status_code == 200
    assert "text/html" in home.headers["content-type"]
    assert "Catatan Keuangan" in home.text
    assert 'data-menu="dashboard"' in home.text
    assert 'data-menu="budget"' in home.text
    assert 'data-menu="transactions"' in home.text
    assert 'data-menu="wallets"' in home.text
    assert 'data-menu="settings"' in home.text


def test_cold_boot_starts_clean_zero_and_persists_across_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cold-boot pertama kali langsung bersih 0 (Rp0, sandbox_mode='clean') dan tetap kosong saat restart."""
    db_file = tmp_path / "clean_cold_boot_sandbox.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client1:
        meta = client1.get("/api/meta").json()
        assert meta["storage"]["sandbox_mode"] == "clean"
        assert meta["accounts"] == []
        assert len(meta["categories"]) == 9

        dash = client1.get("/api/dashboard").json()
        assert dash["is_trial_zero"] is True
        assert dash["period_exists"] is False
        assert dash["hero"]["remaining_today"] == 0
        assert dash["hero"]["remaining_today_formatted"] == "Rp0"
        assert dash["monthly_summary"]["monthly_budget"] == 0
        assert dash["ledger_summary"]["total_net_worth"] == 0

    # Restart aplikasi tidak boleh mengisi data demo secara diam-diam
    with TestClient(create_app()) as client2:
        dash2 = client2.get("/api/dashboard").json()
        assert dash2["is_trial_zero"] is True
        assert dash2["hero"]["remaining_today"] == 0
        assert dash2["ledger_summary"]["total_net_worth"] == 0


def test_load_demo_then_reset_zero_stays_empty_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Isi Data Contoh memuat 4 bulan & 6 akun, lalu Reset ke 0 mengosongkan permanen walau restart."""
    db_file = tmp_path / "reset_demo_sandbox.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        load_res = client.post("/api/settings/load-demo", json={"reference_date": "2026-11-29"})
        assert load_res.status_code == 200
        meta_demo = client.get("/api/meta?as_of_date=2026-11-29").json()
        assert meta_demo["storage"]["sandbox_mode"] == "demo"
        assert len(meta_demo["accounts"]) == 6
        assert len(meta_demo["periods"]) == 4

        # Reset ke 0
        reset_res = client.post("/api/settings/reset-zero")
        assert reset_res.status_code == 200
        assert reset_res.json()["result"]["sandbox_mode"] == "clean"

    # Restart penuh harus tetap kosong 0
    with TestClient(create_app()) as client_after:
        meta_clean = client_after.get("/api/meta").json()
        assert meta_clean["storage"]["sandbox_mode"] == "clean"
        assert meta_clean["accounts"] == []
        dash_clean = client_after.get("/api/dashboard").json()
        assert dash_clean["period_exists"] is False
        assert dash_clean["hero"]["remaining_today"] == 0
        assert dash_clean["ledger_summary"]["total_net_worth"] == 0


def test_end_to_end_5_menus_crud_and_ledger_consistency(web_client) -> None:
    """Seluruh alur CRUD di 5 menu (Target, Dompet, Transaksi, Kalender, Pengaturan) berjalan utuh."""
    client, _ = web_client
    ref = "2026-11-15"

    # 1. Pengaturan: simpan Target Budget November 2026
    save_bp = client.put(
        "/api/settings/periods/2026/11",
        json={
            "monthly_budget": "3.000.000",
            "default_daily_budget": "100.000",
            "savings_percentage": 80,
            "reward_percentage": 10,
            "next_month_buffer_percentage": 10,
            "maximum_reward": 100000,
            "rollover_release_percentage": 100,
            "max_daily_rollover_cap": 0,
            "protected_savings_buffer": 0,
        },
    )
    assert save_bp.status_code == 200
    assert save_bp.json()["period"]["monthly_budget"] == 3_000_000

    # 2. Dompet: tambah 2 akun, edit akun, catat pemasukan, transfer + admin, cocokkan saldo
    acc1 = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": "5.000.000"},
    )
    assert acc1.status_code == 200
    bca_id = acc1.json()["account"]["id"]

    acc2 = client.post(
        "/api/wallets/accounts",
        json={"name": "GoPay", "account_type": "ewallet", "initial_balance": 200000},
    )
    assert acc2.status_code == 200
    gopay_id = acc2.json()["account"]["id"]

    acc_tmp = client.post(
        "/api/wallets/accounts",
        json={"name": "Dompet Uji Hapus", "account_type": "cash", "initial_balance": 50000},
    )
    tmp_id = acc_tmp.json()["account"]["id"]
    upd_tmp = client.put(
        f"/api/wallets/accounts/{tmp_id}",
        json={"name": "Dompet Uji Edit", "account_type": "cash", "initial_balance": 75000, "is_active": True},
    )
    assert upd_tmp.status_code == 200
    assert upd_tmp.json()["account"]["current_balance"] == 75_000
    del_tmp = client.delete(f"/api/wallets/accounts/{tmp_id}")
    assert del_tmp.status_code == 200

    inc = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": bca_id,
            "entry_date": ref,
            "amount": "2.000.000",
            "source": "Gaji Bulanan",
            "notes": "Gaji paruh bulan",
        },
    )
    assert inc.status_code == 200
    inc_id = inc.json()["income"]["id"]

    tr = client.post(
        "/api/wallets/transfers",
        json={
            "from_account_id": bca_id,
            "to_account_id": gopay_id,
            "transfer_date": ref,
            "amount": 300000,
            "fee_amount": 2500,
            "notes": "Top up GoPay",
        },
    )
    assert tr.status_code == 200

    # 3. Transaksi: Catat Cepat parse + commit, Manual create, Edit, Soft Delete, Restore
    parsed = client.post(
        "/api/quick-input/parse",
        json={"text": "makan siang 35rb bca", "reference_date": ref},
    )
    assert parsed.status_code == 200
    p_data = parsed.json()
    assert p_data["kind"] == "expense"
    assert p_data["amount"] == 35_000
    assert p_data["account_id"] == bca_id

    committed = client.post(
        "/api/quick-input/commit",
        json={
            "kind": "expense",
            "entry_date": p_data["entry_date"],
            "amount": p_data["amount"],
            "description": p_data["description"],
            "category_id": p_data["category_id"],
            "account_id": p_data["account_id"],
            "is_reward": False,
        },
    )
    assert committed.status_code == 200
    tx_id = committed.json()["record"]["id"]

    # Edit transaksi
    edited = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": ref,
            "amount": "45.000",
            "category_id": p_data["category_id"],
            "account_id": bca_id,
            "description": "Makan siang + es teh",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert edited.status_code == 200
    assert edited.json()["transaction"]["amount"] == 45_000

    # Hapus lalu Pulihkan
    del_tx = client.delete(f"/api/transactions/{tx_id}")
    assert del_tx.status_code == 200
    rest_tx = client.post(f"/api/transactions/{tx_id}/restore")
    assert rest_tx.status_code == 200

    # 4. Kalender: cek grid & detail tanggal
    cal = client.get(f"/api/calendar?year=2026&month=11&as_of_date={ref}")
    assert cal.status_code == 200
    cal_json = cal.json()
    assert cal_json["period_exists"] is True
    assert len(cal_json["weekdays"]) == 7

    day = client.get(f"/api/calendar/day?date={ref}&year=2026&month=11&as_of_date={ref}")
    assert day.status_code == 200
    day_json = day.json()
    assert day_json["day_summary"]["actual_today"] == 47_500  # 45.000 + admin 2.500
    assert len(day_json["expenses"]) == 2

    # 5. CSV Sample Preview & Commit + Deduplikasi
    pv = client.post(
        "/api/transactions/csv/preview",
        data={"use_sample": "true", "account_id": str(bca_id), "reference_date": ref},
    )
    assert pv.status_code == 200
    pv_json = pv.json()
    assert pv_json["summary"]["ready_count"] == 4

    cm1 = client.post(
        "/api/transactions/csv/commit",
        json={"csv_content": pv_json["csv_content"], "account_id": bca_id},
    )
    assert cm1.status_code == 200
    assert cm1.json()["imported_expenses"] == 3
    assert cm1.json()["imported_incomes"] == 1

    # Commit ulang file yang sama -> 4 duplikat dilewati
    cm2 = client.post(
        "/api/transactions/csv/commit",
        json={"csv_content": pv_json["csv_content"], "account_id": bca_id},
    )
    assert cm2.status_code == 200
    assert cm2.json()["imported_expenses"] == 0
    assert cm2.json()["skipped_duplicates"] == 4

    # 6. Kategori CRUD
    new_cat = client.post("/api/settings/categories", json={"name": "Kopi Santai"})
    assert new_cat.status_code == 200
    cat_id = new_cat.json()["category"]["id"]
    upd_cat = client.put(f"/api/settings/categories/{cat_id}", json={"name": "Kopi & Camilan", "is_active": True})
    assert upd_cat.status_code == 200
    del_cat = client.delete(f"/api/settings/categories/{cat_id}")
    assert del_cat.status_code == 200

    # 7. Pemasukan delete + restore
    assert client.delete(f"/api/wallets/incomes/{inc_id}").status_code == 200
    assert client.post(f"/api/wallets/incomes/{inc_id}/restore").status_code == 200

    # 8. Dashboard & Analitik KPI
    dash = client.get(f"/api/dashboard?year=2026&month=11&as_of_date={ref}").json()
    assert len(dash["kpis"]) == 8
    assert dash["period_exists"] is True


def test_excel_export_6_sheets_active_and_all_scopes(web_client) -> None:
    """Ekspor Excel (.xlsx) menghasilkan tepat 6 sheet rapi baik di mode kosong maupun data contoh."""
    client, _ = web_client

    # Uji saat masih kosong 0
    empty_xlsx = client.get("/api/settings/export/excel?scope=active&year=2026&month=11&as_of_date=2026-11-15")
    assert empty_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in empty_xlsx.headers["content-type"]
    wb_empty = load_workbook(io.BytesIO(empty_xlsx.content))
    assert tuple(wb_empty.sheetnames) == SHEET_NAMES

    # Isi Data Contoh 4 bulan lalu ekspor Bulan Aktif & Semua Bulan
    assert client.post("/api/settings/load-demo", json={"reference_date": "2026-11-29"}).status_code == 200

    res_active = client.get("/api/settings/export/excel?scope=active&year=2026&month=11&as_of_date=2026-11-29")
    assert res_active.status_code == 200
    wb_active = load_workbook(io.BytesIO(res_active.content))
    assert tuple(wb_active.sheetnames) == SHEET_NAMES
    assert wb_active["Pengeluaran"].max_row > 5
    assert wb_active["Saldo Dompet"].max_row > 10

    res_all = client.get("/api/settings/export/excel?scope=all&year=2026&month=11&as_of_date=2026-11-29")
    assert res_all.status_code == 200
    wb_all = load_workbook(io.BytesIO(res_all.content))
    assert tuple(wb_all.sheetnames) == SHEET_NAMES
    # Semua bulan (4 bulan) harus punya lebih banyak baris rincian harian dibanding 1 bulan
    assert wb_all["Rincian Harian"].max_row > wb_active["Rincian Harian"].max_row
    assert wb_all["Pengeluaran"].max_row > wb_active["Pengeluaran"].max_row


def test_period_close_reopen_and_reward_disbursement_via_api(web_client) -> None:
    """Tutup/Buka periode dan pindahkan dana Tabungan & Reward bekerja lewat API sesuai aturan inti."""
    client, _ = web_client
    assert client.post("/api/settings/load-demo", json={"reference_date": "2026-11-29"}).status_code == 200

    # Periode M-1 (Oktober 2026) pada data contoh sudah tertutup & reward terbuka
    dash_oct = client.get("/api/dashboard?year=2026&month=10&as_of_date=2026-11-29").json()
    assert dash_oct["reward"]["period_closed"] is True
    assert dash_oct["reward"]["is_unlocked"] is True
    assert dash_oct["reward"]["can_disburse"] is True

    disb = client.post(
        "/api/periods/2026/10/disburse",
        json={"as_of_date": "2026-11-29"},
    )
    assert disb.status_code == 200
    assert disb.json()["savings_amount"] > 0
    assert disb.json()["reward_amount"] > 0

    # Buka kembali & tutup lagi dengan konfirmasi
    reopen = client.post("/api/periods/2026/10/reopen")
    assert reopen.status_code == 200
    assert reopen.json()["period"]["period_closed"] is False

    close_fail = client.post(
        "/api/periods/2026/10/close",
        json={"confirmed": False, "as_of_date": "2026-11-29"},
    )
    assert close_fail.status_code == 422

    close_ok = client.post(
        "/api/periods/2026/10/close",
        json={"confirmed": True, "as_of_date": "2026-11-29"},
    )
    assert close_ok.status_code == 200
    assert close_ok.json()["period"]["period_closed"] is True


def test_zero_long_dashes_in_api_ui_and_docs(web_client) -> None:
    """Tidak ada karakter em-dash atau en-dash pada respons API, file frontend, maupun dokumentasi."""
    client, _ = web_client
    client.post("/api/settings/load-demo", json={"reference_date": "2026-11-29"})

    for endpoint in (
        "/api/meta?as_of_date=2026-11-29",
        "/api/dashboard?year=2026&month=11&as_of_date=2026-11-29",
        "/api/calendar?year=2026&month=11&as_of_date=2026-11-29",
        "/api/calendar/day?date=2026-11-15&year=2026&month=11&as_of_date=2026-11-29",
        "/api/transactions?year=2026&month=11&as_of_date=2026-11-29",
        "/api/wallets?year=2026&month=11&as_of_date=2026-11-29",
        "/api/settings?year=2026&month=11&as_of_date=2026-11-29",
        "/api/sync/status",
    ):
        resp = client.get(endpoint)
        assert resp.status_code == 200
        dumped = json.dumps(resp.json(), ensure_ascii=False)
        assert "\u2014" not in dumped, f"Em-dash ditemukan di respons {endpoint}"
        assert "\u2013" not in dumped, f"En-dash ditemukan di respons {endpoint}"

    static_text_suffixes = {".html", ".css", ".js", ".svg", ".webmanifest", ".json", ".txt"}
    scan_paths = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "render.yaml",
        PROJECT_ROOT / "services" / "google_sheets_sync.py",
        *sorted((PROJECT_ROOT / "docs").glob("*.md")),
        *sorted((PROJECT_ROOT / "web").rglob("*.py")),
        *sorted(
            p
            for p in (PROJECT_ROOT / "web" / "static").rglob("*.*")
            if p.suffix.lower() in static_text_suffixes
        ),
    ]
    for path in scan_paths:
        text = path.read_text(encoding="utf-8")
        assert "\u2014" not in text, f"Em-dash ditemukan di {path.relative_to(PROJECT_ROOT)}"
        assert "\u2013" not in text, f"En-dash ditemukan di {path.relative_to(PROJECT_ROOT)}"


def test_no_legacy_streamlit_files_or_dependencies_remain() -> None:
    """Seluruh file Streamlit lama sudah bersih dan dependency Streamlit sudah dilepas."""
    for legacy in ("app.py", "pages", "components", ".streamlit", "utils/ui_theme.py"):
        assert not (PROJECT_ROOT / legacy).exists(), f"File/folder Streamlit lama masih ada: {legacy}"

    reqs = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "streamlit" not in reqs
    assert "fastapi" in reqs
    assert "uvicorn" in reqs
    assert "openpyxl" in reqs

    assert (PROJECT_ROOT / "Dockerfile").exists()
    assert (PROJECT_ROOT / "render.yaml").exists()
