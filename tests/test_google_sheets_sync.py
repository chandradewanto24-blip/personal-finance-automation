"""Pengujian menyeluruh sinkronisasi dua arah Google Sheets, fallback SQLite, dan webhook Apps Script."""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
from web.main import create_app


def _extract_tab_from_a1(range_str: str) -> str:
    head = range_str.split("!", 1)[0].strip()
    if head.startswith("'") and head.endswith("'") and len(head) >= 2:
        return head[1:-1]
    return head


def _extract_start_row_from_a1(range_str: str) -> int:
    import re

    cell_part = range_str.split("!", 1)[1].strip() if "!" in range_str else range_str.strip()
    match = re.search(r"[A-Za-z]+(\d+)", cell_part)
    if not match:
        return 1
    try:
        return max(1, int(match.group(1)))
    except ValueError:
        return 1


class FakeWorksheet:
    """Mock deterministik worksheet gspread di memori untuk pengujian offline 100% akurat."""

    def __init__(self, title: str) -> None:
        self.title = title
        self.rows: list[list[Any]] = []
        self.update_calls: int = 0
        self.clear_calls: int = 0

    def clear(self) -> None:
        self.clear_calls += 1
        self.rows = []

    def clear_from_row(self, start_row: int) -> None:
        self.clear_calls += 1
        cutoff = max(0, int(start_row) - 1)
        self.rows = self.rows[:cutoff]

    def batch_clear(self, ranges: list[str]) -> None:
        for rng in ranges:
            self.clear_from_row(_extract_start_row_from_a1(str(rng)))

    def overlay_rows(self, new_rows: list[list[Any]], start_row: int = 1) -> None:
        idx0 = max(0, int(start_row) - 1)
        incoming = [list(r) for r in (new_rows or [])]
        if not incoming:
            return
        if len(self.rows) < idx0:
            self.rows.extend([[] for _ in range(idx0 - len(self.rows))])
        for offset, row in enumerate(incoming):
            target_idx = idx0 + offset
            if target_idx < len(self.rows):
                self.rows[target_idx] = row
            else:
                self.rows.append(row)

    def update(self, values_or_range: Any, range_or_values: Any = None, **_kwargs: Any) -> None:
        if isinstance(values_or_range, list):
            data = values_or_range
            rng = str(range_or_values or "A1")
        else:
            rng = str(values_or_range or "A1")
            data = range_or_values
        self.overlay_rows(data or [], start_row=_extract_start_row_from_a1(rng))
        self.update_calls += 1

    def get_all_values(self) -> list[list[str]]:
        return [[str(c) for c in row] for row in self.rows]


class FakeSpreadsheet:
    """Mock spreadsheet gspread yang mendukung 10 tab dinamis serta values_batch_update/clear."""

    def __init__(
        self,
        initial_tabs: dict[str, list[list[Any]]] | None = None,
        *,
        write_delay_seconds: float = 0.0,
    ) -> None:
        self.id = "fake-spreadsheet-id"
        self.write_delay_seconds = write_delay_seconds
        self.worksheets_map: dict[str, FakeWorksheet] = {}
        self.batch_clear_calls: list[list[str]] = []
        self.batch_clear_ranges: list[list[str]] = []
        self.batch_update_calls: list[list[str]] = []
        self.operation_log: list[str] = []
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

    def values_batch_clear(self, body: dict[str, Any]) -> dict[str, Any]:
        ranges = [str(r) for r in (body.get("ranges") or [])]
        tabs = [_extract_tab_from_a1(r) for r in ranges]
        self.batch_clear_calls.append(tabs)
        self.batch_clear_ranges.append(ranges)
        self.operation_log.append("batch_clear")
        for rng, tab in zip(ranges, tabs):
            if tab in self.worksheets_map:
                self.worksheets_map[tab].clear_from_row(_extract_start_row_from_a1(rng))
        return {"clearedRanges": ranges}

    def values_batch_update(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.write_delay_seconds > 0:
            time.sleep(self.write_delay_seconds)
        items = list(body.get("data") or [])
        tabs: list[str] = []
        for item in items:
            rng = str(item.get("range") or "A1")
            tab = _extract_tab_from_a1(rng)
            tabs.append(tab)
            ws = self.worksheets_map.get(tab) or self.add_worksheet(tab)
            ws.overlay_rows(item.get("values") or [], start_row=_extract_start_row_from_a1(rng))
        self.batch_update_calls.append(tabs)
        self.operation_log.append("batch_update")
        return {"totalUpdatedSheets": len(tabs)}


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
    monkeypatch.delenv("SHEETS_SYNC_DEBOUNCE_SECONDS", raising=False)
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
        assert status["syncing"] is False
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

        # Jalankan antrean debounce sekarang agar isi spreadsheet terverifikasi deterministik
        gsync.flush_pending_sheets_sync()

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
        gsync.flush_pending_sheets_sync()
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


def test_write_endpoint_is_non_blocking_with_slow_sheets_api_and_status_indicator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Endpoint tulis langsung kembali instan tanpa menunggu API Google Sheets yang lambat, lalu indikator kembali terhubung."""
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1NonBlockingSheet_101")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setenv("SHEETS_SYNC_DEBOUNCE_SECONDS", "0.08")

    fake_wb = FakeSpreadsheet(write_delay_seconds=0.0)
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db_file = tmp_path / "nonblocking_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        # Aktifkan simulasi latensi jaringan Google Sheets 450ms setelah startup
        fake_wb.write_delay_seconds = 0.45

        t0 = time.perf_counter()
        resp = client.post(
            "/api/wallets/accounts",
            json={"name": "Bank Jago", "account_type": "bank", "initial_balance": 1_500_000},
        )
        elapsed = time.perf_counter() - t0

        assert resp.status_code == 200
        # Harus jauh lebih cepat daripada latensi Sheets 450ms (karena non-blocking!)
        assert elapsed < 0.25

        # Segera setelah aksi tulis, status sinkronisasi menampilkan "Menyimpan ke Sheets..."
        during = client.get("/api/sync/status").json()
        assert during["configured"] is True
        assert during["syncing"] is True
        assert during["badge_label"] == "Menyimpan ke Sheets..."
        assert during["status_label"] == "Menyimpan ke Sheets..."

        # Tunggu worker latar belakang selesai tanpa memblokir event loop
        deadline = time.monotonic() + 3.0
        while gsync._is_sync_queue_active() and time.monotonic() < deadline:
            time.sleep(0.03)

        after = client.get("/api/sync/status").json()
        assert after["syncing"] is False
        assert after["badge_label"] == "Google Sheets Terhubung"
        assert after["status_label"] == "Google Sheets Terhubung"
        assert after["last_updated_tabs"] == [gsync.TAB_ACCOUNTS]

        acc_rows = fake_wb.worksheet(gsync.TAB_ACCOUNTS).get_all_values()
        assert any(row[0] == "Bank Jago" for row in acc_rows[1:])


def test_debounce_coalesces_rapid_writes_into_single_batch_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Beberapa aksi tulis beruntun dalam jendela debounce digabung jadi 1 kali values_batch_update."""
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1DebounceSheet_202")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setenv("SHEETS_SYNC_DEBOUNCE_SECONDS", "0.25")

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db_file = tmp_path / "debounce_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        fake_wb.batch_clear_calls.clear()
        fake_wb.batch_update_calls.clear()

        cats = client.get("/api/meta").json()["categories"]
        makan_id = next(c["id"] for c in cats if "Makanan" in c["name"])

        # 3 aksi tulis cepat berturut-turut
        acc_id = client.post(
            "/api/wallets/accounts",
            json={"name": "OVO", "account_type": "ewallet", "initial_balance": 500_000},
        ).json()["account"]["id"]
        tx_id = client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-05",
                "amount": 25_000,
                "category_id": makan_id,
                "account_id": acc_id,
                "description": "Kopi susu",
                "is_reward": False,
            },
        ).json()["transaction"]["id"]
        assert (
            client.put(
                f"/api/transactions/{tx_id}",
                json={
                    "transaction_date": "2026-11-05",
                    "amount": 30_000,
                    "category_id": makan_id,
                    "account_id": acc_id,
                    "description": "Kopi susu jumbo",
                    "is_reward": False,
                },
            ).status_code
            == 200
        )

        # Selama jendela debounce, belum ada batch_update yang ditembakkan
        assert len(fake_wb.batch_update_calls) == 0
        mid_status = client.get("/api/sync/status").json()
        assert mid_status["syncing"] is True
        assert mid_status["pending_writes"] == 3

        # Biarkan timer debounce berjalan otomatis di background
        deadline = time.monotonic() + 2.5
        while gsync._is_sync_queue_active() and time.monotonic() < deadline:
            time.sleep(0.02)

        # Tepat 1 kali batch_update untuk gabungan tab relevan, dan Pengaturan tidak ikut ditulis ulang!
        assert len(fake_wb.batch_update_calls) == 1
        assert len(fake_wb.batch_clear_calls) == 1
        assert fake_wb.batch_update_calls[0] == [
            gsync.TAB_SUMMARY,
            gsync.TAB_CALENDAR,
            gsync.TAB_TRANSACTIONS,
            gsync.TAB_ACCOUNTS,
        ]
        assert gsync.TAB_SETTINGS not in fake_wb.batch_update_calls[0]

        tx_rows = fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values()
        assert any("Kopi susu jumbo" in row and "30000" in row for row in tx_rows[1:])


def test_selective_tab_batch_update_only_touches_relevant_tabs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Setiap aksi tulis hanya memperbarui tab Google Sheets yang benar-benar relevan via batch_update."""
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1SelectiveTabsSheet_303")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setenv("SHEETS_SYNC_DEBOUNCE_SECONDS", "1.5")

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    db_file = tmp_path / "selective_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))

    with TestClient(create_app()) as client:
        fake_wb.batch_clear_calls.clear()
        fake_wb.batch_update_calls.clear()

        # 1. Tambah akun -> hanya tab Dompet_Akun yang diperbarui
        assert (
            client.post(
                "/api/wallets/accounts",
                json={"name": "SeaBank", "account_type": "savings", "initial_balance": 2_000_000},
            ).status_code
            == 200
        )
        gsync.flush_pending_sheets_sync()
        assert fake_wb.batch_update_calls[-1] == [gsync.TAB_ACCOUNTS]

        # 2. Tambah kategori -> hanya tab Pengaturan yang diperbarui
        assert client.post("/api/settings/categories", json={"name": "Langganan Cloud"}).status_code == 200
        gsync.flush_pending_sheets_sync()
        assert fake_wb.batch_update_calls[-1] == [gsync.TAB_SETTINGS]

        # 3. Simpan target budget -> hanya Ringkasan, Kalender_Harian, dan Pengaturan (bukan Transaksi/Dompet_Akun)
        assert (
            client.put(
                "/api/settings/periods/2026/12",
                json={
                    "monthly_budget": 3_100_000,
                    "default_daily_budget": 100_000,
                    "savings_percentage": 80,
                    "reward_percentage": 10,
                    "next_month_buffer_percentage": 10,
                    "maximum_reward": 100_000,
                },
            ).status_code
            == 200
        )
        gsync.flush_pending_sheets_sync()
        assert fake_wb.batch_update_calls[-1] == [
            gsync.TAB_SUMMARY,
            gsync.TAB_CALENDAR,
            gsync.TAB_SETTINGS,
        ]
