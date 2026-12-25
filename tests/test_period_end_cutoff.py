"""Pengujian cutoff tanggal akhir periode (effective_end_date)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from models.validators import ValidationError
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    SETTINGS_PERIOD_HEADERS,
    TAB_SETTINGS,
    _build_sheet_payloads,
    _parse_settings_sheet,
    pull_from_sheets,
    push_to_sheets,
)
from tests.test_google_sheets_sync import FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_period_end_cutoff.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


@pytest.fixture()
def service(tmp_path: Path) -> BudgetControlService:
    db_file = tmp_path / "test_period_end_cutoff_svc.db"
    return BudgetControlService.from_sqlite(db_file)


def test_period_cutoff_window_active_days_rollover_and_wallet_deduction(client: TestClient) -> None:
    """Periode 3-25 Des 2026: 23 hari aktif, tgl 1-2 & 26-31 cutoff, belanja tgl 27 tetap potong dompet."""
    save_res = client.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 2_300_000,
            "effective_start_date": "2026-12-03",
            "update_effective_start_date": True,
            "effective_end_date": "2026-12-25",
            "update_effective_end_date": True,
        },
    )
    assert save_res.status_code == 200, save_res.text
    planner = save_res.json()
    assert planner["active_days_in_month"] == 23
    assert planner["effective_start_date"] == "2026-12-03"
    assert planner["effective_end_date"] == "2026-12-25"
    assert planner["period"]["default_daily_budget"] == 100_000

    # Buat akun dompet dan kategori
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000},
    ).json()["account"]
    cats = client.get("/api/settings").json()["categories"]
    makan_id = cats[0]["id"]

    # Belanja normal di dalam jendela aktif (tanggal 4 Desember)
    tx_in = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-04",
            "amount": 50_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Makan siang aktif",
        },
    )
    assert tx_in.status_code == 200, tx_in.text

    # Snapshot tepat akhir periode aktif (25 Desember)
    dash_before = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-25").json()
    assert dash_before["monthly_summary"]["effective_start_date"] == "2026-12-03"
    assert dash_before["monthly_summary"]["effective_end_date"] == "2026-12-25"
    assert dash_before["monthly_summary"]["active_days_in_month"] == 23
    assert dash_before["monthly_summary"]["elapsed_days"] == 23
    assert dash_before["monthly_summary"]["remaining_days"] == 0
    assert dash_before["monthly_summary"]["core_budget_expense"] == 50_000
    rollover_at_end = dash_before["monthly_summary"]["accumulated_rollover"]
    avg_daily_at_end = dash_before["monthly_summary"]["average_daily_spending"]
    assert rollover_at_end == 2_250_000

    # Pengeluaran setelah cutoff akhir (tanggal 27 Desember)
    tx_after = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-27",
            "amount": 200_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Belanja pasca cutoff",
        },
    )
    assert tx_after.status_code == 200, tx_after.text

    # Snapshot pada 28 Desember: rollover, pengeluaran budget, dan rata-rata harian tidak terganggu
    dash_after = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-28").json()
    assert dash_after["monthly_summary"]["elapsed_days"] == 23
    assert dash_after["monthly_summary"]["core_budget_expense"] == 50_000
    assert dash_after["monthly_summary"]["accumulated_rollover"] == rollover_at_end
    assert dash_after["monthly_summary"]["average_daily_spending"] == avg_daily_at_end
    assert dash_after["hero"]["status_label"] == "Setelah Selesai / Di-cutoff"

    # Saldo dompet tetap terpotong (1.000.000 - 50.000 - 200.000 = 750.000)
    wallets = client.get("/api/wallets").json()["accounts"]
    bca_after = next(a for a in wallets if a["id"] == bca["id"])
    assert bca_after["current_balance"] == 750_000

    # Kalender menandai tgl 1-2 dan 26-31 sebagai cutoff dengan jatah harian 0
    cal = client.get("/api/calendar?year=2026&month=12&as_of_date=2026-12-28").json()
    assert cal["effective_start_date"] == "2026-12-03"
    assert cal["effective_end_date"] == "2026-12-25"
    cells = {c["day"]: c for week in cal["weeks"] for c in week if c is not None}
    for d in (1, 2):
        assert cells[d]["status_code"] == "cutoff"
        assert cells[d]["is_before_cutoff"] is True
        assert cells[d]["is_after_cutoff"] is False
        assert cells[d]["daily_base_budget"] == 0
    for d in range(3, 26):
        assert cells[d]["status_code"] != "cutoff"
        assert cells[d]["daily_base_budget"] == 100_000
    for d in range(26, 32):
        assert cells[d]["status_code"] == "cutoff"
        assert cells[d]["is_before_cutoff"] is False
        assert cells[d]["is_after_cutoff"] is True
        assert cells[d]["daily_base_budget"] == 0
        assert cells[d]["roll_text"] == "Setelah selesai"

    # Transaksi tanggal 27 tetap muncul saat tanggal diklik di Kalender
    day27 = client.get("/api/calendar/day?date=2026-12-27&year=2026&month=12&as_of_date=2026-12-28").json()
    assert day27["day_summary"]["is_after_cutoff"] is True
    assert day27["day_summary"]["daily_base_budget"] == 0
    assert len(day27["expenses"]) == 1
    assert day27["expenses"][0]["amount"] == 200_000
    assert day27["expenses"][0]["description"] == "Belanja pasca cutoff"

    # Tidak boleh mengatur override harian pada tanggal setelah cutoff akhir
    ov_res = client.put(
        "/api/calendar/overrides",
        json={"year": 2026, "month": 12, "dates": ["2026-12-27"], "custom_amount": 50_000},
    )
    assert ov_res.status_code == 422


def test_effective_end_date_validation(service: BudgetControlService, client: TestClient) -> None:
    """Menolak effective_end_date < effective_start_date atau di luar bulan/tahun periode."""
    with pytest.raises(ValidationError):
        service.save_budget_period(
            year=2026,
            month=12,
            monthly_budget=2_000_000,
            default_daily_budget=100_000,
            effective_start_date=date(2026, 12, 15),
            effective_end_date=date(2026, 12, 10),
        )

    with pytest.raises(ValidationError):
        service.save_budget_period(
            year=2026,
            month=12,
            monthly_budget=2_000_000,
            default_daily_budget=100_000,
            effective_start_date=date(2026, 12, 1),
            effective_end_date=date(2027, 2, 15),
        )

    bad_order = client.put(
        "/api/settings/periods/2026/12",
        json={
            "monthly_budget": 2_000_000,
            "default_daily_budget": 100_000,
            "effective_start_date": "2026-12-20",
            "effective_end_date": "2026-12-10",
            "update_effective_start_date": True,
            "update_effective_end_date": True,
        },
    )
    assert bad_order.status_code == 422

    bad_month = client.put(
        "/api/settings/periods/2026/12",
        json={
            "monthly_budget": 2_000_000,
            "default_daily_budget": 100_000,
            "effective_end_date": "2026-11-28",
            "update_effective_end_date": True,
        },
    )
    assert bad_month.status_code == 422


def test_google_sheets_roundtrip_effective_end_date_and_legacy_sheet(
    service: BudgetControlService,
    tmp_path: Path,
) -> None:
    """Roundtrip Google Sheets menyimpan & memulihkan Cutoff Akhir serta aman bila kolom kosong/lama."""
    service.save_budget_period(
        year=2026,
        month=12,
        monthly_budget=2_300_000,
        default_daily_budget=100_000,
        effective_start_date=date(2026, 12, 3),
        effective_end_date=date(2026, 12, 25),
    )

    payloads = _build_sheet_payloads(service, as_of_date=date(2026, 12, 10), tabs=(TAB_SETTINGS,))
    settings_rows = payloads[TAB_SETTINGS]
    assert settings_rows[0] == SETTINGS_PERIOD_HEADERS
    assert SETTINGS_PERIOD_HEADERS[-1] == "Cutoff Akhir"

    dec_row = next(r for r in settings_rows[1:] if r and r[0] == 12 and r[1] == 2026)
    assert dec_row[13] == "2026-12-03"
    assert dec_row[14] == "2026-12-25"

    settings_rows_str = [[str(c) for c in r] for r in settings_rows]
    parsed_periods, _, _ = _parse_settings_sheet(settings_rows_str)
    dec_parsed = next(p for p in parsed_periods if p["year"] == 2026 and p["month"] == 12)
    assert dec_parsed["effective_start_date"] == date(2026, 12, 3)
    assert dec_parsed["effective_end_date"] == date(2026, 12, 25)

    # Full push -> pull roundtrip ke DB SQLite kedua yang kosong
    fake_wb = FakeSpreadsheet()
    push_to_sheets(service, spreadsheet=fake_wb, as_of_date=date(2026, 12, 10))
    db2 = tmp_path / "db2_roundtrip.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    pull_from_sheets(svc2, spreadsheet=fake_wb)
    restored = svc2.get_budget_period(2026, 12)
    assert restored is not None
    assert restored.effective_start_date == date(2026, 12, 3)
    assert restored.effective_end_date == date(2026, 12, 25)

    # Sheet lama tanpa kolom Cutoff Akhir (14 kolom) atau sel kosong -> default None
    legacy_rows = [
        SETTINGS_PERIOD_HEADERS[:-1],
        [
            11,
            2026,
            3_000_000,
            100_000,
            100_000,
            80,
            10,
            10,
            "Terbuka",
            100,
            0,
            0,
            "manual",
            "2026-11-05",
        ],
        [
            10,
            2026,
            3_000_000,
            100_000,
            100_000,
            80,
            10,
            10,
            "Terbuka",
            100,
            0,
            0,
            "manual",
            "2026-10-01",
            "",
        ],
    ]
    legacy_rows_str = [[str(c) for c in r] for r in legacy_rows]
    legacy_parsed, _, _ = _parse_settings_sheet(legacy_rows_str)
    by_ym = {(p["year"], p["month"]): p for p in legacy_parsed}
    assert by_ym[(2026, 11)]["effective_end_date"] is None
    assert by_ym[(2026, 10)]["effective_end_date"] is None
