"""Pengujian komprehensif fix kategori terhapus dan mesin periode berantai lintas bulan."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    REASON_TABS_MAP,
    TAB_BUDGET_ALLOC,
    TAB_REIMBURSEMENTS,
    TAB_SETTINGS,
    TAB_SPLIT_BILLS,
    pull_from_sheets,
    push_to_sheets,
)
from tests.test_google_sheets_sync import FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_chained_periods.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc, db_file


def test_deleted_categories_do_not_resurrect_after_sheets_sync(
    client: tuple[TestClient, Path],
    tmp_path: Path,
) -> None:
    """Kategori terhapus ikut bersih di Alokasi_Budget dan tidak hidup lagi saat pull."""
    tc, db_file = client
    assert REASON_TABS_MAP["delete_category"] == (
        TAB_SETTINGS,
        TAB_BUDGET_ALLOC,
        TAB_REIMBURSEMENTS,
        TAB_SPLIT_BILLS,
    )

    def ensure_cat(name: str, scope: str = "daily") -> dict:
        cats = tc.get("/api/settings").json()["categories"]
        existing = next((c for c in cats if c["name"].lower() == name.lower()), None)
        if existing:
            return existing
        res = tc.post("/api/settings/categories", json={"name": name, "budget_scope": scope})
        assert res.status_code == 200, res.text
        return res.json()["category"]

    makan = ensure_cat("Makan & Minum", "daily")
    hiburan = ensure_cat("Hiburan & Gaya Hidup", "daily")
    reward = ensure_cat("Reward Pribadi", "special")

    plan_res = tc.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": makan["id"], "percentage": 60},
                {"category_id": hiburan["id"], "percentage": 40},
                {"category_id": reward["id"], "percentage": 0, "allocated_amount": 250_000},
            ],
        },
    )
    assert plan_res.status_code == 200, plan_res.text

    # Push kondisi awal sebelum hapus agar tab Alokasi_Budget di Sheets memuat baris lama
    svc = BudgetControlService.from_sqlite(db_file)
    wb = FakeSpreadsheet()
    push_to_sheets(svc, spreadsheet=wb, as_of_date=date(2026, 12, 10))
    old_alloc_rows = [list(r) for r in wb.worksheet(TAB_BUDGET_ALLOC).rows]

    # Hapus kedua kategori melalui API
    del_hiburan = tc.delete(f"/api/settings/categories/{hiburan['id']}")
    assert del_hiburan.status_code == 200, del_hiburan.text
    del_reward = tc.delete(f"/api/settings/categories/{reward['id']}")
    assert del_reward.status_code == 200, del_reward.text

    # Pastikan tidak ada baris budget_allocations yatim tersisa di SQLite
    with sqlite3.connect(db_file) as conn:
        orphans = conn.execute(
            "SELECT COUNT(*) FROM budget_allocations WHERE category_id IN (?, ?)",
            (hiburan["id"], reward["id"]),
        ).fetchone()[0]
    assert orphans == 0

    # 1) Push dengan mapping tab delete_category -> Alokasi_Budget ikut dibersihkan
    push_to_sheets(
        svc,
        spreadsheet=wb,
        as_of_date=date(2026, 12, 10),
        tabs=REASON_TABS_MAP["delete_category"],
    )
    alloc_text = "\n".join(" ".join(str(c) for c in r) for r in wb.worksheet(TAB_BUDGET_ALLOC).rows)
    assert "Hiburan & Gaya Hidup" not in alloc_text
    assert "Reward Pribadi" not in alloc_text

    # 2) Simulasi defensif: tab Alokasi_Budget masih berisi baris usang, tapi Pengaturan sudah bersih
    wb.worksheet(TAB_BUDGET_ALLOC).rows = old_alloc_rows
    db_fresh = tmp_path / "fresh_after_delete.db"
    initialize_database(db_fresh, seed_defaults=True)
    svc_fresh = BudgetControlService.from_sqlite(db_fresh)
    pull_from_sheets(svc_fresh, spreadsheet=wb)

    restored_names = {c.name for c in svc_fresh.list_categories(active_only=False)}
    assert "Makan & Minum" in restored_names
    assert "Hiburan & Gaya Hidup" not in restored_names
    assert "Reward Pribadi" not in restored_names


def test_chained_cross_month_period_end_to_end(client: tuple[TestClient, Path]) -> None:
    """Periode berantai 2026-12 dipotong otomatis saat mulai 2026-12-26..2027-01-24 lintas tahun."""
    tc, _ = client
    bca = tc.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    cats = tc.get("/api/settings").json()["categories"]
    makan = cats[0]

    # Tambah kategori Budget Khusus agar ikut teruji saat copy_previous_plan
    special_res = tc.post("/api/settings/categories", json={"name": "Liburan Akhir Tahun", "budget_scope": "special"})
    assert special_res.status_code == 200, special_res.text
    special_cat = special_res.json()["category"]

    setup_res = tc.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "effective_start_date": "2026-12-03",
            "update_effective_start_date": True,
            "effective_end_date": "2026-12-31",
            "update_effective_end_date": True,
            "category_allocations": [
                {"category_id": makan["id"], "percentage": 100},
                {"category_id": special_cat["id"], "percentage": 0, "allocated_amount": 500_000},
            ],
        },
    )
    assert setup_res.status_code == 200, setup_res.text

    # Mulai periode baru lintas tahun 26 Des 2026 - 24 Jan 2027
    start_res = tc.post(
        "/api/periods/start-new",
        json={
            "start_date": "2026-12-26",
            "end_date": "2027-01-24",
            "monthly_budget": 3_000_000,
            "copy_previous_plan": True,
        },
    )
    assert start_res.status_code == 200, start_res.text
    started = start_res.json()
    assert started["year"] == 2027
    assert started["month"] == 1
    assert started["value"] == "2027-01"
    assert started["start_date"] == "2026-12-26"
    assert started["end_date"] == "2027-01-24"
    assert started["active_days"] == 30
    assert started["trimmed_previous_period"] is not None
    assert started["trimmed_previous_period"]["year"] == 2026
    assert started["trimmed_previous_period"]["month"] == 12
    assert started["trimmed_previous_period"]["end_date"] == "2026-12-25"
    assert started["trimmed_previous_period"]["active_days"] == 23

    # /api/meta pada 2026-12-26 otomatis memilih periode baru (2027-01)
    meta = tc.get("/api/meta?as_of_date=2026-12-26").json()
    assert meta["default_period"]["value"] == "2027-01"
    assert meta["default_period"]["is_cross_month"] is True
    assert meta["default_period"]["start_date"] == "2026-12-26"
    assert meta["default_period"]["end_date"] == "2027-01-24"

    # Alokasi kategori harian & khusus tersalin ke periode baru
    new_planner = tc.get("/api/budget-planner?year=2027&month=1&as_of_date=2026-12-27").json()
    assert new_planner["is_cross_month"] is True
    assert new_planner["active_days_in_month"] == 30
    alloc_by_id = {r["category_id"]: r for r in new_planner["category_allocations"]}
    assert alloc_by_id[makan["id"]]["percentage"] == 100
    assert alloc_by_id[special_cat["id"]]["allocated_amount"] == 500_000

    # Catat transaksi di 3 tanggal berbeda
    for tx_date, amt, desc in [
        ("2026-12-20", 40_000, "Makan periode lama"),
        ("2026-12-27", 55_000, "Makan Desember periode baru"),
        ("2027-01-10", 65_000, "Makan Januari periode baru"),
    ]:
        r = tc.post(
            "/api/transactions",
            json={
                "transaction_date": tx_date,
                "amount": amt,
                "category_id": makan["id"],
                "account_id": bca["id"],
                "description": desc,
            },
        )
        assert r.status_code == 200, r.text

    # Periode baru memuat 27 Des & 10 Jan, tanpa bocor 20 Des
    dash_new = tc.get("/api/dashboard?year=2027&month=1&as_of_date=2027-01-15").json()
    assert dash_new["monthly_summary"]["is_cross_month"] is True
    assert dash_new["monthly_summary"]["core_budget_expense"] == 120_000

    cal_new = tc.get("/api/calendar?year=2027&month=1&as_of_date=2027-01-15").json()
    assert cal_new["is_cross_month"] is True
    assert cal_new["period_start"] == "2026-12-26"
    assert cal_new["period_end"] == "2027-01-24"
    assert cal_new["active_days_count"] == 30
    assert len(cal_new["active_days_list"]) == 30
    active_dates = [c["date"] for c in cal_new["active_days_list"]]
    assert active_dates[0] == "2026-12-26"
    assert active_dates[-1] == "2027-01-24"
    assert all(c["status_code"] != "cutoff" for c in cal_new["active_days_list"])
    badge_by_date = {c["date"]: c["show_month_badge"] for c in cal_new["active_days_list"]}
    assert badge_by_date["2026-12-26"] is True
    assert badge_by_date["2027-01-01"] is True

    day_dec27 = tc.get("/api/calendar/day?date=2026-12-27&year=2027&month=1&as_of_date=2027-01-15").json()
    assert [t["description"] for t in day_dec27["expenses"]] == ["Makan Desember periode baru"]

    tx_new = tc.get("/api/transactions?year=2027&month=1").json()
    new_descs = {it["description"] for it in tx_new["items"]}
    assert "Makan Desember periode baru" in new_descs
    assert "Makan Januari periode baru" in new_descs
    assert "Makan periode lama" not in new_descs

    # Periode lama (2026-12) tidak bocor transaksi 27 Des / 10 Jan
    dash_old = tc.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-27").json()
    assert dash_old["monthly_summary"]["effective_end_date"] == "2026-12-25"
    assert dash_old["monthly_summary"]["core_budget_expense"] == 40_000
    tx_old = tc.get("/api/transactions?year=2026&month=12").json()
    old_descs = {it["description"] for it in tx_old["items"]}
    assert old_descs == {"Makan periode lama"}
    day_old_dec27 = tc.get("/api/calendar/day?date=2026-12-27&year=2026&month=12&as_of_date=2026-12-27").json()
    assert day_old_dec27["expenses"] == []

    # Override harian lintas bulan pada 2026-12-28 berhasil disimpan di slot 2027-01
    ov_res = tc.put(
        "/api/calendar/overrides",
        json={
            "year": 2027,
            "month": 1,
            "dates": ["2026-12-28"],
            "custom_amount": 180_000,
            "notes": "Liburan keluarga",
        },
    )
    assert ov_res.status_code == 200, ov_res.text
    cal_after_ov = tc.get("/api/calendar?year=2027&month=1&as_of_date=2027-01-15").json()
    dec28_cell = next(c for c in cal_after_ov["active_days_list"] if c["date"] == "2026-12-28")
    assert dec28_cell["is_custom_override"] is True
    assert dec28_cell["daily_base_budget"] == 180_000


def test_overlap_rejection_shift_end_date_and_default_cycle_end(
    client: tuple[TestClient, Path],
) -> None:
    """Tolak rentang bertumpuk, izinkan geser tanggal akhir, dan hitung end_date otomatis."""
    tc, _ = client
    p1 = tc.put(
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
    assert p1.status_code == 200, p1.text

    p2 = tc.post(
        "/api/periods/start-new",
        json={
            "start_date": "2026-12-26",
            "end_date": "2027-01-24",
            "monthly_budget": 3_000_000,
        },
    )
    assert p2.status_code == 200, p2.text

    # Bentrok lewat budget-planner (2027-01 mencoba mulai 2026-12-24 saat 2026-12 berakhir 2026-12-25)
    overlap_planner = tc.put(
        "/api/budget-planner/2027/1",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "effective_start_date": "2026-12-24",
            "update_effective_start_date": True,
            "effective_end_date": "2027-01-24",
            "update_effective_end_date": True,
        },
    )
    assert overlap_planner.status_code == 422

    # Bentrok lewat budget-periods (2026-12 mencoba diperpanjang ke 2026-12-28)
    overlap_period = tc.put(
        "/api/settings/periods/2026/12",
        json={
            "monthly_budget": 2_300_000,
            "default_daily_budget": 100_000,
            "effective_start_date": "2026-12-03",
            "update_effective_start_date": True,
            "effective_end_date": "2026-12-28",
            "update_effective_end_date": True,
        },
    )
    assert overlap_period.status_code == 422

    # Geser effective_end_date dari 2027-01-24 ke 2027-01-27 (30 -> 33 hari aktif)
    shift_res = tc.put(
        "/api/budget-planner/2027/1",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_300_000,
            "effective_start_date": "2026-12-26",
            "update_effective_start_date": True,
            "effective_end_date": "2027-01-27",
            "update_effective_end_date": True,
        },
    )
    assert shift_res.status_code == 200, shift_res.text
    shifted = shift_res.json()
    assert shifted["active_days_in_month"] == 33
    assert shifted["effective_end_date"] == "2027-01-27"
    assert shifted["period"]["default_daily_budget"] == 100_000

    # start-new tanpa end_date otomatis menghitung ~1 bulan ke depan minus 1 hari
    auto_end_res = tc.post(
        "/api/periods/start-new",
        json={"start_date": "2027-01-28", "monthly_budget": 3_000_000},
    )
    assert auto_end_res.status_code == 200, auto_end_res.text
    assert auto_end_res.json()["end_date"] == "2027-02-27"


def test_cross_month_period_google_sheets_roundtrip(
    client: tuple[TestClient, Path],
    tmp_path: Path,
) -> None:
    """Push dan pull Google Sheets menjaga periode lintas bulan dan override harian secara utuh."""
    tc, db_file = client
    assert tc.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 2_300_000,
            "effective_start_date": "2026-12-03",
            "update_effective_start_date": True,
            "effective_end_date": "2026-12-31",
            "update_effective_end_date": True,
        },
    ).status_code == 200
    assert tc.post(
        "/api/periods/start-new",
        json={
            "start_date": "2026-12-26",
            "end_date": "2027-01-24",
            "monthly_budget": 3_000_000,
        },
    ).status_code == 200
    assert tc.put(
        "/api/calendar/overrides",
        json={
            "year": 2027,
            "month": 1,
            "dates": ["2026-12-28"],
            "custom_amount": 175_000,
            "notes": "Override lintas tahun",
        },
    ).status_code == 200

    svc1 = BudgetControlService.from_sqlite(db_file)
    wb = FakeSpreadsheet()
    push_to_sheets(svc1, spreadsheet=wb, as_of_date=date(2026, 12, 28))

    db2 = tmp_path / "roundtrip_cross_month.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    pull_from_sheets(svc2, spreadsheet=wb)

    dec = svc2.get_budget_period(2026, 12)
    jan = svc2.get_budget_period(2027, 1)
    assert dec is not None
    assert dec.effective_start_date == date(2026, 12, 3)
    assert dec.effective_end_date == date(2026, 12, 25)
    assert jan is not None
    assert jan.effective_start_date == date(2026, 12, 26)
    assert jan.effective_end_date == date(2027, 1, 24)

    overrides = svc2.list_daily_overrides(2027, 1)
    assert any(
        ov.target_date == date(2026, 12, 28) and ov.custom_amount == 175_000
        for ov in overrides
    )
