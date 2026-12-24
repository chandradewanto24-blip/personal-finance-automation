"""Pengujian tipe kategori Budget Khusus vs Harian, Planner daily pool, Sheets sync, & UI bersih."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    SECTION_CATEGORIES_MARKER,
    TAB_SETTINGS,
    _build_sheet_payloads,
    _parse_settings_sheet,
)
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "budget_scope_sandbox.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_special_category_cuts_wallet_and_allocation_but_not_daily_rollover(client: TestClient) -> None:
    """Pengeluaran kategori special (Relationship) memotong dompet & realisasi alokasi tanpa memotong jatah harian."""
    # Buat dompet awal Rp2.000.000
    acc_resp = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA Utama", "account_type": "bank", "initial_balance": 2_000_000},
    )
    assert acc_resp.status_code == 200, acc_resp.text
    acc_id = acc_resp.json()["account"]["id"]

    # Buat kategori Budget Khusus "Relationship"
    cat_resp = client.post(
        "/api/settings/categories",
        json={"name": "Relationship", "budget_scope": "special"},
    )
    assert cat_resp.status_code == 200, cat_resp.text
    rel_cat = cat_resp.json()["category"]
    assert rel_cat["budget_scope"] == "special"
    assert rel_cat["budget_scope_label"] == "Budget Khusus"
    rel_cat_id = rel_cat["id"]

    # Ambil kategori harian default
    meta_cats = client.get("/api/meta").json()["categories"]
    daily_cat = next(c for c in meta_cats if c["id"] != rel_cat_id)
    assert daily_cat["budget_scope"] == "daily"
    daily_cat_id = daily_cat["id"]

    # Atur planner bulan 11/2026 (30 hari): Budget Harian Rp4.500.000 (100% harian) + Budget Khusus Relationship Rp500.000
    plan_resp = client.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 4_500_000,
            "category_allocations": [
                {"category_id": rel_cat_id, "percentage": 0, "allocated_amount": 500_000},
                {"category_id": daily_cat_id, "percentage": 100},
            ],
        },
    )
    assert plan_resp.status_code == 200, plan_resp.text
    # default_daily_budget murni dari Budget Harian: 4.500.000 / 30 = 150.000 (tidak dipotong Budget Khusus)
    plan_data = plan_resp.json()
    assert plan_data["period"]["default_daily_budget"] == 150_000
    assert plan_data["special_allocated_total"] == 500_000
    assert plan_data["daily_pool_amount"] == 4_500_000
    assert plan_data["total_allocated_pct"] == 100

    # Catat pengeluaran Relationship Rp460.397 pada 10 Nov 2026
    tx_resp = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-10",
            "amount": 460_397,
            "category_id": rel_cat_id,
            "account_id": acc_id,
            "description": "Makan malam anniversary",
            "is_reward": False,
        },
    )
    assert tx_resp.status_code == 200, tx_resp.text
    assert tx_resp.json()["transaction"]["category_budget_scope"] == "special"

    # Tambah 1 pemasukan agar filter kind=income & kind=expense teruji
    inc_resp = client.post(
        "/api/wallets/incomes",
        json={
            "entry_date": "2026-11-05",
            "amount": 1_000_000,
            "source": "Bonus",
            "account_id": acc_id,
            "notes": "Bonus uji",
        },
    )
    assert inc_resp.status_code == 200, inc_resp.text

    # 1. Saldo dompet berkurang tepat Rp460.397 (2.000.000 + 1.000.000 - 460.397 = 2.539.603)
    wallets = client.get("/api/wallets", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    bca = next(a for a in wallets["accounts"] if a["id"] == acc_id)
    assert bca["current_balance"] == 2_539_603

    # 2. Dashboard: jatah harian & rollover tidak terpotong, realisasi Relationship = Rp460.397 (sisa Rp39.603)
    dash = client.get("/api/dashboard", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    assert dash["hero"]["actual_today"] == 0
    assert dash["special_budget_summary"]["allocated_total"] == 500_000
    assert dash["special_budget_summary"]["spent_total"] == 460_397
    assert dash["special_budget_summary"]["remaining_total"] == 39_603
    rel_dash = next(c for c in dash["unified_categories"] if c["category_id"] == rel_cat_id)
    assert rel_dash["budget_scope"] == "special"
    assert rel_dash["spent_amount"] == 460_397
    assert rel_dash["remaining_amount"] == 39_603

    # Viewing bulan lalu (as_of_date di bulan berikutnya) tetap menghitung pengeluaran special Nov 2026
    dash_past = client.get("/api/dashboard", params={"year": 2026, "month": 11, "as_of_date": "2026-12-05"}).json()
    assert dash_past["special_budget_summary"]["spent_total"] == 460_397
    assert dash_past["special_budget_summary"]["remaining_total"] == 39_603

    # 3. Kalender: 10 Nov tidak terpotong oleh pengeluaran special
    cal = client.get("/api/calendar", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    all_cells = [cell for week in cal["weeks"] for cell in week if cell is not None]
    day_10 = next(d for d in all_cells if d["date"] == "2026-11-10")
    assert day_10["actual_today"] == 0
    assert day_10["daily_base_budget"] == 150_000
    assert day_10["closing_rollover"] == 1_500_000  # 10 hari * Rp150.000 utuh

    # 4. Detail kategori & Budget Planner tetap menghitung realisasi Rp460.397
    planner = client.get("/api/budget-planner", params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"}).json()
    rel_plan = next(c for c in planner["category_allocations"] if c["category_id"] == rel_cat_id)
    assert rel_plan["budget_scope"] == "special"
    assert rel_plan["spent_amount"] == 460_397
    assert rel_plan["remaining_amount"] == 39_603

    cat_detail = client.get(
        f"/api/categories/{rel_cat_id}/detail",
        params={"year": 2026, "month": 11, "as_of_date": "2026-11-10"},
    ).json()
    assert cat_detail["operational_spent"] == 460_397

    # 5. Filter Transaksi: special, expense, dan income
    tx_special = client.get(
        "/api/transactions",
        params={"year": 2026, "month": 11, "as_of_date": "2026-11-10", "kind": "special"},
    ).json()
    assert len(tx_special["items"]) == 1
    assert tx_special["items"][0]["entry_kind"] == "special"
    assert tx_special["items"][0]["amount"] == 460_397

    tx_expense = client.get(
        "/api/transactions",
        params={"year": 2026, "month": 11, "as_of_date": "2026-11-10", "kind": "expense"},
    ).json()
    assert len(tx_expense["items"]) == 1

    tx_income = client.get(
        "/api/transactions",
        params={"year": 2026, "month": 11, "as_of_date": "2026-11-10", "kind": "income"},
    ).json()
    assert len(tx_income["items"]) == 1
    assert tx_income["items"][0]["amount"] == 1_000_000

    # 6. Toggle budget_scope via PUT /api/settings/categories/{id} (partial update)
    upd_resp = client.put(
        f"/api/settings/categories/{rel_cat_id}",
        json={"budget_scope": "daily"},
    )
    assert upd_resp.status_code == 200, upd_resp.text
    assert upd_resp.json()["category"]["budget_scope"] == "daily"
    assert upd_resp.json()["category"]["name"] == "Relationship"
    assert upd_resp.json()["category"]["is_active"] is True

    upd_back = client.put(
        f"/api/settings/categories/{rel_cat_id}",
        json={"budget_scope": "special"},
    )
    assert upd_back.status_code == 200, upd_back.text
    assert upd_back.json()["category"]["budget_scope"] == "special"
    assert upd_back.json()["category"]["is_active"] is True


def test_budget_planner_daily_pool_and_special_ignores_pre_cutoff_and_reward(service: BudgetControlService) -> None:
    """Budget Planner menghitung daily pool hanya dari kategori daily & identik bila semua daily."""
    cats = service.list_categories(active_only=True)
    cat_a = cats[0]
    cat_b = cats[1]
    assert cat_a.id is not None and cat_b.id is not None

    # Kasus 1: Semua kategori daily -> Rp3.000.000 / 30 hari = Rp100.000
    service.save_budget_planner(
        year=2026,
        month=11,
        funding_mode="manual",
        monthly_budget=3_000_000,
        category_allocations=[
            {"category_id": int(cat_a.id), "percentage": 60},
            {"category_id": int(cat_b.id), "percentage": 40},
        ],
    )
    p_all_daily = service.get_budget_planner_state(2026, 11, as_of_date=date(2026, 11, 20))
    assert p_all_daily["period"].default_daily_budget == 100_000
    assert p_all_daily["special_allocated_total"] == 0
    assert p_all_daily["daily_pool_amount"] == 3_000_000

    # Kasus 2: Tambah kategori special dengan alokasi nominal Rp600.000 di luar Budget Harian Rp3.600.000
    rel = service.create_category("Relationship", budget_scope="special")
    assert rel.id is not None
    service.save_budget_planner(
        year=2026,
        month=11,
        funding_mode="manual",
        monthly_budget=3_600_000,
        effective_start_date=date(2026, 11, 1),
        category_allocations=[
            {"category_id": int(cat_a.id), "percentage": 60},
            {"category_id": int(cat_b.id), "percentage": 40},
            {"category_id": int(rel.id), "percentage": 0, "allocated_amount": 600_000},
        ],
    )
    p_mixed = service.get_budget_planner_state(2026, 11, as_of_date=date(2026, 11, 20))
    assert p_mixed["special_allocated_total"] == 600_000
    assert p_mixed["daily_pool_amount"] == 3_600_000
    assert p_mixed["period"].default_daily_budget == 120_000
    assert p_mixed["total_allocated_pct"] == 100

    # Realisasi kategori special mengabaikan pra-cutoff tetapi tetap menghitung is_reward=True
    service.save_budget_planner(
        year=2026,
        month=11,
        funding_mode="manual",
        monthly_budget=3_600_000,
        effective_start_date=date(2026, 11, 10),
    )
    service.record_expense(
        transaction_date=date(2026, 11, 5),
        amount=100_000,
        category_id=int(rel.id),
        description="Pra cutoff",
    )
    service.record_expense(
        transaction_date=date(2026, 11, 12),
        amount=50_000,
        category_id=int(rel.id),
        description="Pakai reward",
        is_reward=True,
    )
    service.record_expense(
        transaction_date=date(2026, 11, 15),
        amount=200_000,
        category_id=int(rel.id),
        description="Aktif valid",
    )

    p_after = service.get_budget_planner_state(2026, 11, as_of_date=date(2026, 11, 20))
    rel_row = next(r for r in p_after["category_allocations"] if r["category_id"] == int(rel.id))
    assert rel_row["spent_amount"] == 250_000


def test_migration_011_adds_budget_scope_to_legacy_db(tmp_path: Path) -> None:
    """Migrasi 011 menambahkan kolom budget_scope='daily' secara aman pada DB SQLite lama."""
    legacy_db = tmp_path / "legacy_before_011.db"
    initialize_database(legacy_db, seed_defaults=True)

    # Simulasikan tabel categories lama tanpa kolom budget_scope dan hapus jejak migrasi 011
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("DELETE FROM schema_migrations WHERE version = '011';")
        conn.execute(
            """
            CREATE TABLE categories_legacy (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                transaction_type TEXT NOT NULL DEFAULT 'expense',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO categories_legacy (id, name, transaction_type, is_active, created_at, updated_at) "
            "SELECT id, name, transaction_type, is_active, created_at, updated_at FROM categories;"
        )
        conn.execute("DROP TABLE categories;")
        conn.execute("ALTER TABLE categories_legacy RENAME TO categories;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.commit()

    # Jalankan ulang initialize_database -> migrasi 011 harus berjalan idempoten
    initialize_database(legacy_db, seed_defaults=False)
    initialize_database(legacy_db, seed_defaults=False)

    svc = BudgetControlService.from_sqlite(legacy_db)
    cats = svc.list_categories(active_only=False)
    assert len(cats) > 0
    assert all(c.budget_scope == "daily" for c in cats)


def test_google_sheets_sync_roundtrip_budget_scope_and_legacy_default(service: BudgetControlService) -> None:
    """Export/import Google Sheets menjaga kolom Tipe Budget dan aman untuk sheet lama 2 kolom."""
    service.create_category("Relationship", budget_scope="special")
    payloads = _build_sheet_payloads(service, as_of_date=date(2026, 11, 10), tabs=(TAB_SETTINGS,))
    settings_rows = payloads[TAB_SETTINGS]

    assert ["Nama Kategori", "Status", "Tipe Budget"] in settings_rows
    rel_row = next(r for r in settings_rows if r and r[0] == "Relationship")
    assert rel_row[2] == "Khusus"
    daily_row = next(r for r in settings_rows if r and r[0] == "Makanan & Minuman")
    assert daily_row[2] == "Harian"

    _, parsed_cats, _ = _parse_settings_sheet(settings_rows)
    by_name = {c["name"]: c for c in parsed_cats}
    assert by_name["Relationship"]["budget_scope"] == "special"
    assert by_name["Makanan & Minuman"]["budget_scope"] == "daily"

    # Sheet lama hanya 2 kolom atau kolom 3 kosong -> default "daily"
    legacy_rows = [
        [SECTION_CATEGORIES_MARKER],
        ["Nama Kategori", "Status"],
        ["Transport", "Aktif"],
        ["Hiburan", "Aktif", ""],
        ["Kencan", "Aktif", "Khusus"],
        ["Bonus", "Aktif", "Budget Khusus"],
    ]
    _, legacy_cats, _ = _parse_settings_sheet(legacy_rows)
    legacy_map = {c["name"]: c["budget_scope"] for c in legacy_cats}
    assert legacy_map == {
        "Transport": "daily",
        "Hiburan": "daily",
        "Kencan": "special",
        "Bonus": "special",
    }


def test_clean_ux_markers_and_zero_em_en_dashes() -> None:
    """Pastikan seluruh file UI & backend bebas em-dash/en-dash dan mengikuti penyederhanaan UX."""
    root = Path(__file__).resolve().parents[1]
    targets = [
        "web/static/index.html",
        "web/static/css/components.css",
        "web/static/js/app.js",
        "web/static/js/views/dashboard.js",
        "web/static/js/views/budget.js",
        "web/static/js/views/calendar.js",
        "web/static/js/views/transactions.js",
        "web/static/js/views/wallets.js",
        "web/static/js/views/wealth.js",
        "web/static/js/views/settings.js",
        "web/static/js/components/budgetPlanner.js",
        "web/static/js/components/editors.js",
        "web/static/js/components/quickAddModal.js",
        "web/static/js/components/quickInput.js",
        "web/static/js/components/recurringSection.js",
        "web/static/js/components/debtLedger.js",
        "web/static/js/components/accountMutationsDrawer.js",
        "services/budget_engine.py",
        "services/budget_service.py",
        "services/google_sheets_sync.py",
        "web/routers/dashboard.py",
        "web/routers/planner.py",
        "web/routers/settings.py",
        "web/routers/transactions.py",
        "web/deps.py",
        "web/schemas.py",
    ]
    for rel in targets:
        text = (root / rel).read_text(encoding="utf-8")
        assert "\u2013" not in text, f"En-dash ditemukan di {rel}"
        assert "\u2014" not in text, f"Em-dash ditemukan di {rel}"

    dash_js = (root / "web/static/js/views/dashboard.js").read_text(encoding="utf-8")
    assert "dash-summary-grid" in dash_js
    assert "Kas 3 Lapis" not in dash_js
    assert "Evaluasi Reward" not in dash_js
    assert "Salurkan Tabungan" not in dash_js
    assert "Indikator Kinerja Budget" not in dash_js
    assert "Analitik & Reward" not in dash_js

    budget_js = (root / "web/static/js/views/budget.js").read_text(encoding="utf-8")
    assert "Kalender Harian" in budget_js
    assert "Atur Budget" in budget_js
    assert "Pos Terkunci" not in budget_js

    wallets_js = (root / "web/static/js/views/wallets.js").read_text(encoding="utf-8")
    assert "Kas 3 Lapis" not in wallets_js
    assert 'data-wfilter="reward"' not in wallets_js

    wealth_js = (root / "web/static/js/views/wealth.js").read_text(encoding="utf-8")
    index_html = (root / "web/static/index.html").read_text(encoding="utf-8")
    assert "tab-wealth-checkup" not in wealth_js
    assert "nav-wealth-checkup" not in index_html

    settings_js = (root / "web/static/js/views/settings.js").read_text(encoding="utf-8")
    assert "btn-set-goto-budget-planner" in settings_js
    assert "settings-period-form" not in settings_js
