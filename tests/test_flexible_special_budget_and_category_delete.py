"""Pengujian Budget Khusus fleksibel (is_reward), decoupling slider harian, dan persistensi hapus kategori."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    SECTION_CATEGORY_KEYWORDS_MARKER,
    TAB_SETTINGS,
    pull_from_sheets,
    push_to_sheets,
)
from web.main import create_app


class _FakeWorksheet:
    def __init__(self, title: str, rows: list[list[Any]] | None = None) -> None:
        self.title = title
        self._rows: list[list[Any]] = [list(r) for r in (rows or [])]
        self.row_count = max(100, len(self._rows) + 10)
        self.col_count = 30

    def get_all_values(self) -> list[list[Any]]:
        return [["" if cell is None else str(cell) for cell in row] for row in self._rows]

    def clear(self) -> None:
        self._rows = []

    def update(self, *args: Any, **kwargs: Any) -> None:
        values = kwargs.get("values")
        if values is None and args:
            values = args[1] if isinstance(args[0], str) and len(args) > 1 else args[0]
        if values is None:
            values = []
        self._rows = [list(r) for r in values]
        self.row_count = max(self.row_count, len(self._rows) + 10)

    def append_rows(self, values: list[list[Any]], **_: Any) -> None:
        self._rows.extend(list(r) for r in values)

    def resize(self, rows: int | None = None, cols: int | None = None) -> None:
        if rows:
            self.row_count = rows
        if cols:
            self.col_count = cols

    def freeze(self, **_: Any) -> None:
        return None

    def format(self, *_: Any, **__: Any) -> None:
        return None


class _FakeSpreadsheet:
    def __init__(self) -> None:
        self.id = "fake-flex-sheet"
        self.title = "Personal Finance Flexible Test Sheet"
        self.url = "https://docs.google.com/spreadsheets/d/fake-flex-sheet/edit"
        self._sheets: dict[str, _FakeWorksheet] = {}

    def worksheet(self, title: str) -> _FakeWorksheet:
        if title not in self._sheets:
            raise KeyError(f"Worksheet {title} not found")
        return self._sheets[title]

    def add_worksheet(self, title: str, rows: int = 100, cols: int = 20) -> _FakeWorksheet:
        ws = _FakeWorksheet(title)
        ws.resize(rows=rows, cols=cols)
        self._sheets[title] = ws
        return ws

    def worksheets(self) -> list[_FakeWorksheet]:
        return list(self._sheets.values())


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "flex_budget_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_is_reward_transaction_updates_wallet_calendar_day_dashboard_and_planner(
    client: TestClient,
) -> None:
    """Transaksi Rp460.397 kategori Relationship dicentang is_reward=True tetap masuk detail Kalender & kategori."""
    acc_resp = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA Flex", "account_type": "bank", "initial_balance": 2_000_000},
    )
    assert acc_resp.status_code == 200, acc_resp.text
    acc_id = acc_resp.json()["account"]["id"]

    # Kategori Relationship dibuat dengan tipe harian, lalu transaksi dicentang is_reward=True
    cat_resp = client.post(
        "/api/settings/categories",
        json={"name": "Relationship", "budget_scope": "daily"},
    )
    assert cat_resp.status_code == 200, cat_resp.text
    rel_id = cat_resp.json()["category"]["id"]

    plan_resp = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [{"category_id": rel_id, "percentage": 100}],
        },
    )
    assert plan_resp.status_code == 200, plan_resp.text
    assert plan_resp.json()["period"]["default_daily_budget"] == 100_000

    tx_resp = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-10",
            "amount": 460_397,
            "category_id": rel_id,
            "account_id": acc_id,
            "description": "Kado anniversary",
            "is_reward": True,
        },
    )
    assert tx_resp.status_code == 200, tx_resp.text

    # 1. Saldo dompet berkurang Rp460.397
    wallets = client.get("/api/wallets", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    bca = next(a for a in wallets["accounts"] if a["id"] == acc_id)
    assert bca["current_balance"] == 1_539_603

    # 2. Kalender tidak merah dan jatah harian / rollover tidak terpotong
    cal = client.get("/api/calendar", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    all_cells = [cell for week in cal["weeks"] for cell in week if cell is not None]
    day_10 = next(c for c in all_cells if c["date"] == "2026-11-10")
    assert day_10["actual_today"] == 0
    assert day_10["status_code"] != "over"
    assert day_10["closing_rollover"] == 1_000_000

    # 3. Detail hari Kalender menampilkan transaksi dengan penanda Budget Khusus
    day_detail = client.get(
        "/api/calendar/day",
        params={"date": "2026-11-10", "year": 2026, "month": 11, "as_of_date": "2026-11-10"},
    ).json()
    assert len(day_detail["expenses"]) == 1
    exp_item = day_detail["expenses"][0]
    assert exp_item["amount"] == 460_397
    assert exp_item["is_reward"] is True
    assert exp_item["is_special_budget"] is True
    assert exp_item["special_budget_label"] == "Budget Khusus"
    assert day_detail["day_summary"]["special_budget_spending_today"] == 460_397

    # 4. Dashboard tetap menampilkan realisasi Relationship & ringkasan kartu Budget Khusus
    dash = client.get("/api/dashboard", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    assert dash["hero"]["actual_today"] == 0
    assert dash["special_budget_summary"]["spent_total"] == 460_397
    rel_dash = next(c for c in dash["unified_categories"] if c["category_id"] == rel_id)
    assert rel_dash["spent_amount"] == 460_397

    # 5. Budget Planner & Detail Kategori tetap menghitung realisasi Rp460.397
    planner = client.get("/api/budget-planner", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    assert planner["special_spent_total"] == 460_397
    rel_plan = next(c for c in planner["category_allocations"] if c["category_id"] == rel_id)
    assert rel_plan["spent_amount"] == 460_397

    cat_detail = client.get(
        f"/api/categories/{rel_id}/detail",
        params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"},
    ).json()
    assert cat_detail["operational_spent"] == 460_397
    assert len(cat_detail["transactions"]) == 1
    assert cat_detail["transactions"][0]["is_special_budget"] is True
    assert cat_detail["transactions"][0]["special_budget_label"] == "Budget Khusus"


def test_budget_planner_daily_slider_and_flexible_special_nominal(client: TestClient) -> None:
    """Slider 100% hanya menghitung kategori daily; special disimpan nominal bebas (500rb atau 0)."""
    meta_cats = client.get("/api/meta").json()["categories"]
    daily_a = meta_cats[0]["id"]
    daily_b = meta_cats[1]["id"]

    rel_resp = client.post(
        "/api/settings/categories",
        json={"name": "Relationship", "budget_scope": "special"},
    )
    assert rel_resp.status_code == 200, rel_resp.text
    rel_id = rel_resp.json()["category"]["id"]

    # Daily 60% + 40% = 100%, special Rp500.000 tidak memotong default_daily_budget
    save_500 = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": daily_a, "percentage": 60},
                {"category_id": daily_b, "percentage": 40},
                {"category_id": rel_id, "percentage": 0, "allocated_amount": 500_000},
            ],
        },
    )
    assert save_500.status_code == 200, save_500.text
    data_500 = save_500.json()
    assert data_500["total_allocated_pct"] == 100
    assert data_500["special_allocated_total"] == 500_000
    assert data_500["daily_pool_amount"] == 3_000_000
    assert data_500["period"]["default_daily_budget"] == 100_000

    reloaded = client.get("/api/budget-planner", params={"year": 2026, "month": 11}).json()
    rel_row = next(c for c in reloaded["category_allocations"] if c["category_id"] == rel_id)
    assert rel_row["percentage"] == 0
    assert rel_row["allocated_amount"] == 500_000

    # Special Rp0 (fleksibel tanpa pagu kaku)
    save_0 = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": daily_a, "percentage": 60},
                {"category_id": daily_b, "percentage": 40},
                {"category_id": rel_id, "percentage": 0, "allocated_amount": 0},
            ],
        },
    )
    assert save_0.status_code == 200, save_0.text
    data_0 = save_0.json()
    assert data_0["special_allocated_total"] == 0
    assert data_0["period"]["default_daily_budget"] == 100_000
    rel_row_0 = next(c for c in data_0["category_allocations"] if c["category_id"] == rel_id)
    assert rel_row_0["allocated_amount"] == 0

    # Daily > 100% tetap ditolak
    over_resp = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": daily_a, "percentage": 60},
                {"category_id": daily_b, "percentage": 50},
            ],
        },
    )
    assert over_resp.status_code in (400, 422)


def test_delete_default_categories_persists_across_reinit_pull_and_soft_deleted_tx(
    tmp_path: Path,
) -> None:
    """Kategori default yang dihapus tidak muncul lagi saat re-init, pull Sheets, maupun bila ada tx soft-deleted."""
    db1 = tmp_path / "cat_del_1.db"
    initialize_database(db1, seed_defaults=True)
    svc1 = BudgetControlService.from_sqlite(db1)

    cats_initial = {c.name: c for c in svc1.list_categories(active_only=False)}
    assert "Hiburan & Gaya Hidup" in cats_initial
    assert "Reward Pribadi" in cats_initial

    assert svc1.delete_category(int(cats_initial["Hiburan & Gaya Hidup"].id)) is True
    assert svc1.delete_category(int(cats_initial["Reward Pribadi"].id)) is True

    # Re-init dengan seed_defaults=True tidak boleh memasukkan ulang kategori yang sudah dihapus
    initialize_database(db1, seed_defaults=True)
    names_after_reinit = {c.name for c in svc1.list_categories(active_only=False)}
    assert "Hiburan & Gaya Hidup" not in names_after_reinit
    assert "Reward Pribadi" not in names_after_reinit

    # Simulasi Google Sheets push lalu tambahkan keyword yatim ke Hiburan & Gaya Hidup
    fake_wb = _FakeSpreadsheet()
    push_to_sheets(svc1, spreadsheet=fake_wb)
    settings_ws = fake_wb.worksheet(TAB_SETTINGS)
    rows = settings_ws.get_all_values()
    if not any(r and r[0] == SECTION_CATEGORY_KEYWORDS_MARKER for r in rows):
        rows.append([])
        rows.append([SECTION_CATEGORY_KEYWORDS_MARKER])
        rows.append(["Keyword", "Kategori"])
    rows.append(["bioskop", "Hiburan & Gaya Hidup"])
    settings_ws.update(values=rows)

    # DB kedua mulai dengan kategori default lengkap -> pull_from_sheets menghapus kategori yang tidak ada di Sheets
    db2 = tmp_path / "cat_del_2.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    assert "Hiburan & Gaya Hidup" in {c.name for c in svc2.list_categories(active_only=False)}
    assert "Reward Pribadi" in {c.name for c in svc2.list_categories(active_only=False)}

    pull_from_sheets(svc2, spreadsheet=fake_wb)
    names_after_pull = {c.name for c in svc2.list_categories(active_only=False)}
    assert "Hiburan & Gaya Hidup" not in names_after_pull
    assert "Reward Pribadi" not in names_after_pull

    # Hapus kategori yang hanya pernah dipakai transaksi soft-deleted
    tmp_cat = svc2.create_category("Uji Soft Delete")
    assert tmp_cat.id is not None
    tx = svc2.record_expense(
        transaction_date=date(2026, 11, 10),
        amount=25_000,
        category_id=int(tmp_cat.id),
        description="Transaksi sementara",
    )
    assert tx.id is not None
    svc2.soft_delete_transaction(int(tx.id))
    assert svc2.category_repo.count_usage(int(tmp_cat.id)) == 0
    assert svc2.delete_category(int(tmp_cat.id)) is True

    deleted_txs = svc2.list_month_transactions(2026, 11, include_deleted=True)
    soft_tx = next(t for t in deleted_txs if t.id == tx.id)
    assert soft_tx.deleted_at is not None
    assert soft_tx.category_id is None
