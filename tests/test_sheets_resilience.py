"""Tes simulasi kegagalan nyata dan ketahanan data sinkronisasi Google Sheets (Tahap 2B)."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
import web.deps as web_deps
from database.bootstrap import ensure_clean_database_ready
from services.budget_service import BudgetControlService
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet, FakeWorksheet
from web.main import create_app


@pytest.fixture(autouse=True)
def _clean_resilience_env(monkeypatch: pytest.MonkeyPatch):
    gsync.reset_runtime_sync_state()
    for var in (
        "APP_ENV",
        "APP_PIN",
        "APP_SECRET_KEY",
        "DATABASE_URL",
        "GOOGLE_SHEET_ID",
        "GOOGLE_SERVICE_ACCOUNT_JSON",
        "SYNC_SECRET",
        "SHEETS_SYNC_DEBOUNCE_SECONDS",
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    gsync.reset_runtime_sync_state()


def _seed_local_snapshot(db_path: Path) -> dict[str, Any]:
    ensure_clean_database_ready(db_path)
    svc = BudgetControlService.from_sqlite(db_path)
    svc.save_budget_period(
        year=2026,
        month=11,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        savings_percentage=80,
        reward_percentage=10,
        next_month_buffer_percentage=10,
        maximum_reward=100_000,
    )
    bca = svc.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    gopay = svc.create_account(name="GoPay", account_type="ewallet", initial_balance=200_000)
    assert bca.id is not None and gopay.id is not None

    cats = svc.list_categories(active_only=True)
    makan_id = next(c.id for c in cats if "Makanan" in c.name)

    svc.record_income(
        account_id=bca.id,
        entry_date=date(2026, 11, 1),
        amount=1_500_000,
        source="Gaji Bulanan",
        notes="Gaji Nov",
    )
    svc.record_expense(
        transaction_date=date(2026, 11, 2),
        amount=75_000,
        category_id=makan_id,
        account_id=bca.id,
        description="Makan siang lokal",
    )
    svc.record_transfer(
        from_account_id=bca.id,
        to_account_id=gopay.id,
        transfer_date=date(2026, 11, 3),
        amount=300_000,
        fee_amount=2_500,
        notes="Top up GoPay",
    )
    return _snapshot_db_state(db_path)


def _snapshot_db_state(db_path: Path) -> dict[str, Any]:
    svc = BudgetControlService.from_sqlite(db_path)
    accounts = [
        (a.name, a.account_type, a.initial_balance, a.current_balance, a.is_active)
        for a in sorted(svc.list_accounts(active_only=False), key=lambda x: x.name)
    ]
    txs = [
        (t.transaction_date.isoformat(), t.amount, t.description, t.account_name)
        for t in svc.transaction_repo.list_by_date_range(date(2000, 1, 1), date(2100, 12, 31))
    ]
    periods = [
        (p.year, p.month, p.monthly_budget, p.default_daily_budget)
        for p in sorted(svc.list_budget_periods(), key=lambda x: (x.year, x.month))
    ]
    return {"accounts": accounts, "transactions": txs, "periods": periods}


def test_pull_from_sheets_rollback_restores_local_db_on_mid_pull_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_file = tmp_path / "rollback_test_sandbox.db"
    before = _seed_local_snapshot(db_file)

    fake_wb = FakeSpreadsheet(
        {
            gsync.TAB_SETTINGS: [
                gsync.SETTINGS_PERIOD_HEADERS,
                [11, 2026, 9_000_000, 300_000, 100_000, 80, 10, 10, "Terbuka", 100, 0, 0],
            ],
            gsync.TAB_ACCOUNTS: [
                gsync.ACCOUNT_HEADERS,
                ["Bank Baru Sheets", "Rekening Bank", 1_000_000, 1_000_000, "Aktif"],
            ],
            gsync.TAB_TRANSACTIONS: [
                gsync.TRANSACTION_HEADERS,
                [
                    "2026-11-10",
                    "Pengeluaran",
                    "Makanan & Minuman",
                    "Transaksi pemicu gagal",
                    50_000,
                    "Bank Baru Sheets",
                    "",
                    0,
                    "Tidak",
                    "",
                ],
            ],
        }
    )

    clear_called = {"count": 0}
    orig_clear = gsync._clear_sqlite_operational_tables

    def _spy_clear(path: Path) -> None:
        clear_called["count"] += 1
        orig_clear(path)

    def _boom_after_clear(self, *args, **kwargs):
        raise RuntimeError("simulasi crash tengah pull")

    monkeypatch.setattr(gsync, "_clear_sqlite_operational_tables", _spy_clear)
    monkeypatch.setattr(BudgetControlService, "create_account", _boom_after_clear)

    with caplog.at_level(logging.ERROR):
        res = gsync.pull_from_sheets(
            db_path=db_file,
            spreadsheet=fake_wb,
            refresh_derived_tabs=False,
        )

    assert clear_called["count"] == 1
    assert res["synced"] is False
    assert res["rolled_back"] is True
    assert "dikembalikan utuh" in res["message"].lower()
    assert "\u2014" not in res["message"]
    assert "\u2013" not in res["message"]
    assert any(rec.levelno >= logging.ERROR for rec in caplog.records)

    after = _snapshot_db_state(db_file)
    assert after == before
    assert list(tmp_path.glob("*pull_backup*")) == []


def test_pull_from_sheets_success_removes_backup_file(tmp_path: Path) -> None:
    db_file = tmp_path / "pull_clean_backup_sandbox.db"
    _seed_local_snapshot(db_file)

    fake_wb = FakeSpreadsheet(
        {
            gsync.TAB_SETTINGS: [
                gsync.SETTINGS_PERIOD_HEADERS,
                [11, 2026, 4_000_000, 130_000, 100_000, 80, 10, 10, "Terbuka", 100, 0, 0],
            ],
            gsync.TAB_ACCOUNTS: [
                gsync.ACCOUNT_HEADERS,
                ["Bank Mandiri", "Rekening Bank", 2_000_000, 2_000_000, "Aktif"],
            ],
            gsync.TAB_TRANSACTIONS: [gsync.TRANSACTION_HEADERS],
        }
    )

    res = gsync.pull_from_sheets(
        db_path=db_file,
        spreadsheet=fake_wb,
        refresh_derived_tabs=False,
    )
    assert res["synced"] is True
    assert list(tmp_path.glob("*pull_backup*")) == []


def test_push_network_failure_preserves_existing_sheet_data_and_logs_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_file = tmp_path / "push_fail_sandbox.db"
    _seed_local_snapshot(db_file)

    original_accounts = [
        gsync.ACCOUNT_HEADERS,
        ["Akun Lama 1", "Rekening Bank", "1000000", "1000000", "Aktif"],
        ["Akun Lama 2", "E-Wallet", "500000", "500000", "Aktif"],
    ]
    original_txs = [
        gsync.TRANSACTION_HEADERS,
        ["2026-11-01", "Pengeluaran", "Makanan & Minuman", "Data lama aman", "25000", "Akun Lama 1", "", "0", "Tidak", ""],
    ]
    fake_wb = FakeSpreadsheet(
        {
            gsync.TAB_ACCOUNTS: original_accounts,
            gsync.TAB_TRANSACTIONS: original_txs,
        }
    )

    def _fail_batch_update(_body: dict[str, Any]) -> dict[str, Any]:
        raise ConnectionError("simulasi rate limit 429")

    monkeypatch.setattr(fake_wb, "values_batch_update", _fail_batch_update)

    svc = BudgetControlService.from_sqlite(db_file)
    with caplog.at_level(logging.ERROR):
        res = gsync.push_to_sheets(
            svc,
            spreadsheet=fake_wb,
            tabs=(gsync.TAB_ACCOUNTS, gsync.TAB_TRANSACTIONS),
            reason="manual_push",
        )

    assert res["synced"] is False
    assert fake_wb.batch_clear_calls == []
    assert fake_wb.worksheet(gsync.TAB_ACCOUNTS).get_all_values() == original_accounts
    assert fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values() == original_txs
    assert any(rec.levelno >= logging.ERROR for rec in caplog.records)
    assert "429" in caplog.text

    # Uji juga fallback worksheet.update() saat gagal jaringan
    ws = FakeWorksheet(gsync.TAB_ACCOUNTS)
    ws.rows = [list(r) for r in original_accounts]

    def _fail_ws_update(*_args: Any, **_kwargs: Any) -> None:
        raise ConnectionError("simulasi putus jaringan")

    monkeypatch.setattr(ws, "update", _fail_ws_update)
    with pytest.raises(ConnectionError):
        gsync._write_worksheet_rows(ws, [gsync.ACCOUNT_HEADERS])
    assert ws.clear_calls == 0
    assert ws.get_all_values() == original_accounts


def test_background_worker_logs_error_when_push_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_file = tmp_path / "worker_fail_sandbox.db"
    _seed_local_snapshot(db_file)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1WorkerFailSheet_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    def _boom_open(_cfg: Any) -> Any:
        raise ConnectionError("simulasi gagal koneksi background")

    monkeypatch.setattr(gsync, "_open_spreadsheet", _boom_open)

    with gsync._QUEUE_LOCK:
        gsync._QUEUE_STATE["pending_tabs"].add(gsync.TAB_ACCOUNTS)
        gsync._QUEUE_STATE["pending_reasons"].append("create_account")
        gsync._QUEUE_STATE["pending_db_path"] = db_file
        gsync._QUEUE_STATE["pending_writes"] = 1

    with caplog.at_level(logging.ERROR):
        result = gsync._execute_queued_sync(force=True)

    assert result is not None and result["synced"] is False
    assert any(rec.levelno >= logging.ERROR for rec in caplog.records)


def test_shrinking_rows_clears_ghost_rows_after_batch_update() -> None:
    fake_wb = FakeSpreadsheet()

    five_rows = [
        ["H1", "H2"],
        ["R1", "10"],
        ["R2", "20"],
        ["R3", "30"],
        ["R4", "40"],
    ]
    gsync._write_tabs_batch(fake_wb, {gsync.TAB_TRANSACTIONS: five_rows}, (gsync.TAB_TRANSACTIONS,))
    assert len(fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values()) == 5

    two_rows = [
        ["H1", "H2"],
        ["BARU", "99"],
    ]
    gsync._write_tabs_batch(fake_wb, {gsync.TAB_TRANSACTIONS: two_rows}, (gsync.TAB_TRANSACTIONS,))
    assert fake_wb.operation_log[-2:] == ["batch_update", "batch_clear"]
    assert fake_wb.batch_clear_ranges[-1] == [f"'{gsync.TAB_TRANSACTIONS}'!A3:Z"]
    assert fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values() == two_rows

    # Tab benar-benar kosong -> rentang clear adalah A1:Z
    gsync._write_tabs_batch(fake_wb, {gsync.TAB_TRANSACTIONS: []}, (gsync.TAB_TRANSACTIONS,))
    assert fake_wb.batch_clear_ranges[-1] == [f"'{gsync.TAB_TRANSACTIONS}'!A1:Z"]
    assert fake_wb.worksheet(gsync.TAB_TRANSACTIONS).get_all_values() == []

    # Fallback _write_worksheet_rows saat baris menyusut dari 5 ke 2
    ws = FakeWorksheet(gsync.TAB_TRANSACTIONS)
    gsync._write_worksheet_rows(ws, five_rows)
    assert len(ws.get_all_values()) == 5
    gsync._write_worksheet_rows(ws, two_rows)
    assert ws.get_all_values() == two_rows


def test_production_mode_blocks_reset_and_demo_sheets_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "prod_guard_sandbox.db"
    _seed_local_snapshot(db_file)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1ProdGuardSheet_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    svc = BudgetControlService.from_sqlite(db_file)

    assert gsync.trigger_sheets_sync_after_write(svc, reason="reset_zero") is None
    assert gsync.trigger_sheets_sync_after_write(svc, reason="load_demo") is None
    assert web_deps.trigger_sheets_sync_after_write(svc, reason="reset_zero") is None
    assert web_deps.trigger_sheets_sync_after_write(svc, reason="load_demo") is None
    assert not gsync._is_sync_queue_active()

    r_reset = gsync.push_to_sheets(svc, spreadsheet=fake_wb, reason="reset_zero")
    r_demo = gsync.push_to_sheets(svc, spreadsheet=fake_wb, reason="load_demo")
    assert r_reset["synced"] is False and r_reset["blocked"] is True
    assert r_demo["synced"] is False and r_demo["blocked"] is True
    assert fake_wb.batch_update_calls == []
    assert fake_wb.batch_clear_calls == []


def test_concurrent_write_and_webhook_pull_serialized_without_deadlock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "concurrency_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1ConcurrencySheet_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setenv("SYNC_SECRET", "concurrency-secret-123")
    monkeypatch.setenv("SHEETS_SYNC_DEBOUNCE_SECONDS", "5.0")

    fake_wb = FakeSpreadsheet(
        {
            gsync.TAB_SETTINGS: [
                gsync.SETTINGS_PERIOD_HEADERS,
                [11, 2026, 3_000_000, 100_000, 100_000, 80, 10, 10, "Terbuka", 100, 0, 0],
            ],
            gsync.TAB_ACCOUNTS: [
                gsync.ACCOUNT_HEADERS,
                ["Bank BCA", "Rekening Bank", 1_000_000, 1_000_000, "Aktif"],
            ],
            gsync.TAB_TRANSACTIONS: [gsync.TRANSACTION_HEADERS],
        }
    )
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    events: dict[str, float] = {}
    entered_write = threading.Event()
    orig_record_expense = BudgetControlService.record_expense
    orig_clear = gsync._clear_sqlite_operational_tables

    def _delayed_record_expense(self, *args, **kwargs):
        events["write_start"] = time.monotonic()
        entered_write.set()
        time.sleep(0.15)
        result = orig_record_expense(self, *args, **kwargs)
        events["write_end"] = time.monotonic()
        return result

    def _tracked_clear(path: Path) -> None:
        events["clear_ts"] = time.monotonic()
        orig_clear(path)

    with TestClient(create_app()) as client:
        cats = client.get("/api/meta").json()["categories"]
        makan_id = cats[0]["id"]
        acc_id = client.get("/api/wallets").json()["accounts"][0]["id"]

        monkeypatch.setattr(BudgetControlService, "record_expense", _delayed_record_expense)
        monkeypatch.setattr(gsync, "_clear_sqlite_operational_tables", _tracked_clear)

        def _do_write():
            return client.post(
                "/api/transactions",
                json={
                    "transaction_date": "2026-11-05",
                    "amount": 25_000,
                    "category_id": makan_id,
                    "account_id": acc_id,
                    "description": "Transaksi konkuren",
                },
            )

        def _do_webhook():
            entered_write.wait(timeout=2.0)
            return client.post(
                "/api/sync/sheets-webhook",
                headers={"X-Sync-Secret": "concurrency-secret-123"},
                json={"sheet_name": "Transaksi"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_write = pool.submit(_do_write)
            f_hook = pool.submit(_do_webhook)
            r_write = f_write.result(timeout=10.0)
            r_hook = f_hook.result(timeout=10.0)

        assert r_write.status_code == 200, r_write.text
        assert r_hook.status_code == 200, r_hook.text
        assert "clear_ts" in events
        assert not (events["write_start"] <= events["clear_ts"] < events["write_end"])


def test_concurrent_web_write_does_not_deadlock_with_slow_push(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "slow_push_concurrency.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.setenv("GOOGLE_SHEET_ID", "1SlowPushSheet_2026")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)

    fake_wb = FakeSpreadsheet()
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda _cfg: fake_wb)

    with TestClient(create_app()) as client:
        fake_wb.write_delay_seconds = 0.3
        svc = BudgetControlService.from_sqlite(db_file)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_push = pool.submit(
                gsync.push_to_sheets,
                svc,
                spreadsheet=fake_wb,
                reason="manual_push",
                tabs=(gsync.TAB_ACCOUNTS,),
            )
            time.sleep(0.05)
            f_write = pool.submit(
                client.post,
                "/api/wallets/accounts",
                json={"name": "SeaBank Cepat", "account_type": "savings", "initial_balance": 500_000},
            )
            r_write = f_write.result(timeout=10.0)
            r_push = f_push.result(timeout=10.0)

        assert r_write.status_code == 200
        assert r_push["synced"] is True
