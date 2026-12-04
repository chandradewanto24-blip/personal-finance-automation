"""Pengujian menyeluruh sinkronisasi dua arah Google Sheets, fallback SQLite, dan webhook Apps Script."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from services.budget_service import BudgetControlService
from web.main import create_app


class FakeWorksheet:
    """Mock deterministik worksheet gspread di memori untuk pengujian offline 100% akurat."""

    def __init__(self, title: str) -> None:
        self.title = title
        self.rows: list[list[Any]] = []

    def clear(self) -> None:
        self.rows = []

    def update(self, values_or_range: Any, range_or_values: Any = None, **_kwargs: Any) -> None:
        if isinstance(values_or_range, list):
            data = values_or_range
        else:
            data = range_or_values
        self.rows = [list(r) for r in (data or [])]

    def get_all_values(self) -> list[list[str]]:
        return [[str(c) for c in row] for row in self.rows]


class FakeSpreadsheet:
    """Mock spreadsheet gspread yang mendukung 5 tab dinamis."""

    def __init__(self, initial_tabs: dict[str, list[list[Any]]] | None = None) -> None:
        self.worksheets_map: dict[str, FakeWorksheet] = {}
        for title, rows in (initial_tabs or {}).items():
            ws = FakeWorksheet(title)
            ws.rows = [list(r) for r in rows]
            self.worksheets_map[title] = ws

    def worksheet(self, title: str) -> FakeWorksheet:
        if title not in self.worksheets_map:
            raise KeyError(f"Worksheet '{title}' tidak ditemukan.")
        return self.worksheets_map[title]

    def add_worksheet(self, title: str, rows: int = 200, cols: int = 20) -> FakeWorksheet:
        ws = FakeWorksheet(title)
        self.worksheets_map[title] = ws
        return ws


DUMMY_SA_JSON = json.dumps(
    {
        "type": "service_account",
        "project_id": "demo-finance-project",
        "client_email": "finance-bot@demo-finance-project.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\\nMOCKKEY\\n-----END PRIVATE KEY-----\\n",
    }
)


@pytest.fixture(autouse=True)
def _reset_sync_state(monkeypatch: pytest.MonkeyPatch):
    gsync.reset_runtime_sync_state()
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("SYNC_SECRET", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    yield
    gsync.reset_runtime_sync_state()


def test_extract_google_sheet_id_accepts_raw_id_and_full_urls() -> None:
    """GOOGLE_SHEET_ID menerima ID polos maupun URL lengkap Google Sheets."""
    raw_id = "1AbCdEfGhIjKlMnOpQrStUvWxYz_1234567890"
    assert gsync.extract_google_sheet_id(raw_id) == raw_id
    assert (
        gsync.extract_google_sheet_id(
            f"https://docs.google.com/spreadsheets/d/{raw_id}/edit?gid=0#gid=0"
        )
        == raw_id
    )
    assert (
        gsync.extract_google_sheet_id(
            f"https://docs.google.com/spreadsheets/d/{raw_id}/view"
        )
        == raw_id
    )
    assert gsync.extract_google_sheet_id("") is None
    assert gsync.extract_google_sheet_id("https://example.com/bukan-sheets") is None


def test_fallback_mode_without_google_sheet_id_runs_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tanpa GOOGLE_SHEET_ID, aplikasi berjalan mulus di SQLite lokal tanpa error."""
    db_file = tmp_path / "fallback_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        status = client.get("/api/sync/status").json()
        assert status["configured"] is False
        assert status["badge_label"] == "SQLite Lokal"
        assert "onEditSync" in status["apps_script_code"]
        assert "\u2014" not in status["apps_script_code"]
        assert "\u2013" not in status["apps_script_code"]

        # Mutasi web tetap jalan lancar tanpa error sinkronisasi
        acc = client.post(
            "/api/wallets/accounts",
            json={"name": "Kas Tunai", "account_type": "cash", "initial_balance": 250000},
        )
        assert acc.status_code == 200

        # Klik Sinkronkan Sekarang saat belum dipasang memberi 422 yang ramah
        sync_resp = client.post("/api/sync/now", json={"direction": "pull"})
        assert sync_resp.status_code == 422
        assert "GOOGLE_SHEET_ID" in sync_resp.json()["detail"]


def test_auto_create_5_tabs_and_two_way_roundtrip_without_double_counting_fee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Koneksi ke spreadsheet kosong otomatis membuat 5 tab, push perubahan web, dan pulihkan utuh setelah cold-boot."""
    sheet_url = "https://docs.google.com/spreadsheets/d/1TestSheetTwoWaySync_999/edit#gid=0"
    monkeypatch.setenv("GOOGLE_SHEET_ID", sheet_url)
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db1 = tmp_path / "node1_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db1))

    with TestClient(create_app()) as client1:
        # 5 tab otomatis dibuat saat startup pada spreadsheet kosong
        assert set(fake_wb.worksheets_map.keys()) == set(gsync.ALL_TABS)

        # Status UI menampilkan Google Sheets Terhubung
        settings_payload = client1.get("/api/settings").json()
        assert settings_payload["sync_status"]["configured"] is True
        assert settings_payload["sync_status"]["badge_label"] == "Google Sheets Terhubung"
        assert settings_payload["storage"]["badge_label"] == "Google Sheets Terhubung"

        # Buat target budget, 2 akun, pemasukan, pengeluaran, dan transfer + biaya admin
        assert (
            client1.put(
                "/api/settings/periods/2026/11",
                json={
                    "monthly_budget": 3_000_000,
                    "default_daily_budget": 100_000,
                    "savings_percentage": 80,
                    "reward_percentage": 10,
                    "next_month_buffer_percentage": 10,
                    "maximum_reward": 100_000,
                },
            ).status_code
            == 200
        )
        bca_id = client1.post(
            "/api/wallets/accounts",
            json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
        ).json()["account"]["id"]
        gopay_id = client1.post(
            "/api/wallets/accounts",
            json={"name": "GoPay", "account_type": "ewallet", "initial_balance": 100_000},
        ).json()["account"]["id"]

        assert (
            client1.post(
                "/api/wallets/incomes",
                json={
                    "account_id": bca_id,
                    "entry_date": "2026-11-01",
                    "amount": 1_000_000,
                    "source": "Gaji Bulanan",
                    "notes": "Gaji November",
                },
            ).status_code
            == 200
        )

        cats = client1.get("/api/meta").json()["categories"]
        makan_id = next(c["id"] for c in cats if "Makanan" in c["name"])
        assert (
            client1.post(
                "/api/transactions",
                json={
                    "transaction_date": "2026-11-02",
                    "amount": 40_000,
                    "category_id": makan_id,
                    "account_id": bca_id,
                    "description": "Makan siang nasi padang",
                    "is_reward": False,
                },
            ).status_code
            == 200
        )
        assert (
            client1.post(
                "/api/wallets/transfers",
                json={
                    "from_account_id": bca_id,
                    "to_account_id": gopay_id,
                    "transfer_date": "2026-11-03",
                    "amount": 200_000,
                    "fee_amount": 2_500,
                    "notes": "Top up GoPay",
                },
            ).status_code
            == 200
        )

        # Pastikan tab Transaksi di Sheets berisi tepat 3 baris (1 income, 1 expense, 1 transfer) tanpa duplikat fee
        tx_rows = fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values()
        assert len(tx_rows) == 4  # 1 header + 3 baris transaksi
        assert fake_wb.worksheet(gsync.TAB_ACCOUNTS).get_all_values()[1][0] == "Bank BCA"
        assert len(fake_wb.worksheet(gsync.TAB_CALENDAR).get_all_values()) == 31  # 1 header + 30 hari Nov

        dash_before = client1.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
        expected_core_expense = dash_before["monthly_summary"]["core_budget_expense"]
        expected_bca_bal = next(
            a["current_balance"]
            for a in dash_before["ledger_summary"]["accounts"]
            if a["name"] == "Bank BCA"
        )
        expected_gopay_bal = next(
            a["current_balance"]
            for a in dash_before["ledger_summary"]["accounts"]
            if a["name"] == "GoPay"
        )
        assert expected_core_expense == 42_500  # 40.000 makan + 2.500 biaya admin transfer
        assert expected_bca_bal == 5_000_000 + 1_000_000 - 40_000 - 200_000 - 2_500
        assert expected_gopay_bal == 100_000 + 200_000

    # Simulasi Render bangun dari tidur (file SQLite lokal benar-benar baru / kosong!)
    db2 = tmp_path / "render_wakeup_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db2))

    with TestClient(create_app()) as client2:
        dash_after = client2.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
        assert dash_after["period_exists"] is True
        assert dash_after["period"]["monthly_budget"] == 3_000_000
        assert dash_after["monthly_summary"]["core_budget_expense"] == expected_core_expense
        restored_bca = next(
            a["current_balance"]
            for a in dash_after["ledger_summary"]["accounts"]
            if a["name"] == "Bank BCA"
        )
        restored_gopay = next(
            a["current_balance"]
            for a in dash_after["ledger_summary"]["accounts"]
            if a["name"] == "GoPay"
        )
        assert restored_bca == expected_bca_bal
        assert restored_gopay == expected_gopay_bal


def test_webhook_real_time_sync_from_manual_sheet_edit_and_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Edit manual di Google Sheets memicu webhook ber-SYNC_SECRET dan langsung memperbarui web."""
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1WebhookSheet_777")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setenv("SYNC_SECRET", "rahasia-super-aman-123")

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db_file = tmp_path / "webhook_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        # 1. Token salah ditolak (401)
        bad_res = client.post(
            "/api/sync/sheets-webhook",
            headers={"X-Sync-Secret": "salah"},
            json={"sheet_name": "Transaksi"},
        )
        assert bad_res.status_code == 401

        # 2. Edit tab read-only Ringkasan diabaikan agar tidak looping
        ignored_res = client.post(
            "/api/sync/sheets-webhook",
            headers={"X-Sync-Secret": "rahasia-super-aman-123"},
            json={"sheet_name": "Ringkasan"},
        )
        assert ignored_res.status_code == 200
        assert ignored_res.json()["status"] == "ignored"

        # 3. Pengguna mengedit manual tab Pengaturan, Dompet_Akun, dan Transaksi langsung di Sheets
        fake_wb.worksheet(gsync.TAB_SETTINGS).update(
            [
                gsync.SETTINGS_PERIOD_HEADERS,
                [11, 2026, 4_500_000, 150_000, 100_000, 80, 10, 10, "Terbuka", 100, 0, 0],
                [],
                [gsync.SECTION_CATEGORIES_MARKER],
                ["Nama Kategori", "Status"],
                ["Makanan & Minuman", "Aktif"],
                ["Olahraga Pagi", "Aktif"],
            ]
        )
        fake_wb.worksheet(gsync.TAB_ACCOUNTS).update(
            [
                gsync.ACCOUNT_HEADERS,
                ["Bank Mandiri", "Rekening Bank", "3.000.000", "3.000.000", "Aktif"],
            ]
        )
        fake_wb.worksheet(gsync.TAB_TRANSACTIONS).update(
            [
                gsync.TRANSACTION_HEADERS,
                [
                    "2026-11-05",
                    "Pengeluaran",
                    "Olahraga Pagi",
                    "Sewa lapangan badminton",
                    "Rp85.000",
                    "Bank Mandiri",
                    "",
                    0,
                    "Tidak",
                ],
            ]
        )

        # 4. Apps Script memanggil webhook dengan X-Sync-Secret valid
        ok_res = client.post(
            "/api/sync/sheets-webhook",
            headers={"X-Sync-Secret": "rahasia-super-aman-123"},
            json={"sheet_name": "Transaksi", "range": "A2:I2"},
        )
        assert ok_res.status_code == 200
        assert ok_res.json()["status"] == "synced"
        assert ok_res.json()["result"]["counts"]["transactions"] == 1

        # 5. Web langsung menampilkan data baru dari edit manual Sheets!
        dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
        assert dash["period"]["monthly_budget"] == 4_500_000
        assert dash["monthly_summary"]["core_budget_expense"] == 85_000
        mandiri = next(
            a for a in dash["ledger_summary"]["accounts"] if a["name"] == "Bank Mandiri"
        )
        assert mandiri["current_balance"] == 3_000_000 - 85_000

        # 6. Reset ke 0 juga ikut mengosongkan Google Sheets dan tetap 0 setelah pull ulang
        assert client.post("/api/settings/reset-zero").status_code == 200
        assert len(fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values()) == 1  # hanya header
        assert len(fake_wb.worksheet(gsync.TAB_ACCOUNTS).get_all_values()) == 1  # hanya header

        manual_sync = client.post("/api/sync/now", json={"direction": "pull"})
        assert manual_sync.status_code == 200
        dash_zero = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-10").json()
        assert dash_zero["is_trial_zero"] is True
        assert dash_zero["ledger_summary"]["total_net_worth"] == 0


def test_webhook_rejects_when_sync_secret_env_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Webhook mengembalikan 403 bila SYNC_SECRET belum diatur di server."""
    db_file = tmp_path / "no_secret_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        res = client.post(
            "/api/sync/sheets-webhook",
            headers={"X-Sync-Secret": "apapun"},
            json={"sheet_name": "Transaksi"},
        )
        assert res.status_code == 403
