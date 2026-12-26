"""Tes regresi PR #18: hapus kategori permanen lintas tab Sheets, ringkasan dashboard baru, dan pemindai CSS/UI."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    REASON_TABS_MAP,
    SECTION_META_MARKER,
    TAB_BUDGET_ALLOC,
    TAB_REIMBURSEMENTS,
    TAB_SETTINGS,
    TAB_SPLIT_BILLS,
    TAB_TRANSACTIONS,
    pull_from_sheets,
    push_to_sheets,
)
from tests.test_google_sheets_sync import FakeSpreadsheet
from web.main import create_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_pr18_audit_polish.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc, db_file


def _find_or_create_category(tc: TestClient, name: str, scope: str = "daily") -> dict:
    cats = tc.get("/api/settings").json()["categories"]
    existing = next((c for c in cats if c["name"].lower() == name.lower()), None)
    if existing is not None:
        return existing
    res = tc.post("/api/settings/categories", json={"name": name, "budget_scope": scope})
    assert res.status_code == 200, res.text
    return res.json()["category"]


def _extract_meta_value(rows: list[list[object]], key: str) -> str | None:
    in_meta = False
    for row in rows:
        first = str(row[0]).strip() if row else ""
        if first == SECTION_META_MARKER:
            in_meta = True
            continue
        if in_meta:
            if not first:
                break
            if first == "Kunci":
                continue
            if first == key:
                return str(row[1]) if len(row) > 1 else ""
    return None


def test_permanent_delete_category_blocks_resurrection_across_all_tabs(
    client: tuple[TestClient, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tc, db_file = client
    assert REASON_TABS_MAP["delete_category"] == (
        TAB_SETTINGS,
        TAB_BUDGET_ALLOC,
        TAB_REIMBURSEMENTS,
        TAB_SPLIT_BILLS,
    )

    makan = _find_or_create_category(tc, "Makan & Minum", "daily")
    hiburan = _find_or_create_category(tc, "Hiburan & Gaya Hidup", "daily")
    bca = tc.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 2_000_000},
    ).json()["account"]

    plan_res = tc.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": makan["id"], "percentage": 70},
                {"category_id": hiburan["id"], "percentage": 30},
            ],
        },
    )
    assert plan_res.status_code == 200, plan_res.text

    kw_res = tc.post(
        "/api/settings/keywords",
        json={"keyword": "bioskop", "category_id": hiburan["id"]},
    )
    assert kw_res.status_code == 200, kw_res.text

    rec_res = tc.post(
        "/api/recurring",
        json={
            "name": "Langganan Hiburan",
            "tx_type": "pengeluaran",
            "amount": 50_000,
            "category_id": hiburan["id"],
            "account_id": bca["id"],
            "due_day": 15,
        },
    )
    assert rec_res.status_code == 201, rec_res.text

    # Push awal agar semua section Sheets menyimpan referensi lama sebelum penghapusan
    svc = BudgetControlService.from_sqlite(db_file)
    wb = FakeSpreadsheet()
    push_to_sheets(svc, spreadsheet=wb, as_of_date=date(2026, 12, 10))
    old_alloc_rows = [list(r) for r in wb.worksheet(TAB_BUDGET_ALLOC).rows]
    old_settings_rows = [list(r) for r in wb.worksheet(TAB_SETTINGS).rows]

    # Pastikan delete_category memanggil flush_pending_sheets_sync(timeout=8.0)
    flush_calls: list[float] = []

    def fake_flush(timeout: float = 5.0) -> bool:
        flush_calls.append(timeout)
        return True

    monkeypatch.setattr("web.routers.settings.flush_pending_sheets_sync", fake_flush)
    del_res = tc.delete(f"/api/settings/categories/{hiburan['id']}")
    assert del_res.status_code == 200, del_res.text
    assert flush_calls == [8.0]

    # Daftar hitam tersimpan di SQLite dan diekspor ke TAB_SETTINGS Sheets
    assert "hiburan & gaya hidup" in svc.get_deleted_categories()
    push_to_sheets(
        svc,
        spreadsheet=wb,
        as_of_date=date(2026, 12, 10),
        tabs=REASON_TABS_MAP["delete_category"],
    )
    raw_deleted_meta = _extract_meta_value(wb.worksheet(TAB_SETTINGS).rows, "deleted_categories")
    assert raw_deleted_meta is not None
    assert "hiburan & gaya hidup" in json.loads(raw_deleted_meta)

    # Simulasi defensif: seluruh tab Sheets masih memuat referensi usang "Hiburan & Gaya Hidup"
    stale_settings_rows = [list(r) for r in old_settings_rows]
    replaced_meta = False
    for row in stale_settings_rows:
        if row and str(row[0]).strip() == "deleted_categories":
            row[1] = json.dumps(["hiburan & gaya hidup"], ensure_ascii=False)
            replaced_meta = True
    if not replaced_meta:
        in_meta = False
        inserted = False
        new_rows: list[list[object]] = []
        for row in stale_settings_rows:
            new_rows.append(row)
            if row and str(row[0]).strip() == SECTION_META_MARKER:
                in_meta = True
                continue
            if in_meta and row and str(row[0]).strip() == "Kunci" and not inserted:
                new_rows.append(["deleted_categories", json.dumps(["hiburan & gaya hidup"], ensure_ascii=False)])
                inserted = True
        stale_settings_rows = new_rows

    wb.worksheet(TAB_SETTINGS).rows = stale_settings_rows
    wb.worksheet(TAB_BUDGET_ALLOC).rows = old_alloc_rows
    wb.worksheet(TAB_REIMBURSEMENTS).rows.append(
        [
            "2026-12-05",
            "Piutang",
            "Budi",
            "Talangan nonton",
            "Hiburan & Gaya Hidup",
            200000,
            100000,
            100000,
            2,
            "Bank BCA",
            "Belum Lunas",
            "",
            "",
            0,
            "",
            "",
            "",
            "[]",
        ]
    )
    wb.worksheet(TAB_SPLIT_BILLS).rows.append(
        [
            "2026-12-06",
            "Bioskop XXI",
            "Hiburan & Gaya Hidup",
            "self",
            "Saya",
            "Bank BCA",
            "equal",
            0,
            0,
            0,
            0,
            150000,
            75000,
            json.dumps([{"name": "Budi", "share_amount": 75000}]),
            json.dumps([]),
            "",
            "Nonton bareng",
            "SB-DELCAT-1",
        ]
    )
    wb.worksheet(TAB_TRANSACTIONS).rows.append(
        [
            "2026-12-07",
            "Pengeluaran",
            "Hiburan & Gaya Hidup",
            "Tiket film lama",
            75000,
            "Bank BCA",
            "",
            0,
            "Tidak",
            "",
        ]
    )

    # 1) DB lama: seed ulang + pull dari Sheets -> tetap 0 kemunculan
    initialize_database(db_file, seed_defaults=True)
    pull_from_sheets(svc, spreadsheet=wb, as_of_date=date(2026, 12, 10))
    existing_names_lower = [c.name.strip().lower() for c in svc.list_categories(active_only=False)]
    assert "hiburan & gaya hidup" not in existing_names_lower
    assert "makan & minum" in existing_names_lower

    # 2) DB baru: seed default + pull dari Sheets yang masih memuat deleted_categories + referensi usang -> tetap 0
    fresh_db = tmp_path / "fresh_pr18.db"
    initialize_database(fresh_db, seed_defaults=True)
    svc_fresh = BudgetControlService.from_sqlite(fresh_db)
    pull_from_sheets(svc_fresh, spreadsheet=wb, as_of_date=date(2026, 12, 10))
    fresh_names_lower = [c.name.strip().lower() for c in svc_fresh.list_categories(active_only=False)]
    assert "hiburan & gaya hidup" not in fresh_names_lower
    assert "makan & minum" in fresh_names_lower

    # 3) Pembuatan ulang secara sengaja oleh pengguna tetap diizinkan dan menghapus dari daftar hitam
    recreated = svc.create_category("Hiburan & Gaya Hidup")
    assert recreated.name == "Hiburan & Gaya Hidup"
    assert "hiburan & gaya hidup" not in svc.get_deleted_categories()


def test_dashboard_period_balance_summary_and_income_payloads(
    client: tuple[TestClient, Path],
) -> None:
    tc, _ = client
    makan = _find_or_create_category(tc, "Makan & Minum", "daily")
    liburan = _find_or_create_category(tc, "Liburan Khusus", "special")
    bca = tc.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]

    # Skenario 1: Aman & Surplus (Desember 2026, as_of_date = 2026-12-16 -> sisa 16 hari inklusif)
    plan_dec = tc.put(
        "/api/budget-planner/2026/12",
        json={
            "funding_mode": "manual",
            "monthly_budget": 3_000_000,
            "category_allocations": [
                {"category_id": makan["id"], "percentage": 100},
                {"category_id": liburan["id"], "percentage": 0, "allocated_amount": 500_000},
            ],
        },
    )
    assert plan_dec.status_code == 200, plan_dec.text

    for payload in (
        {"entry_date": "2026-12-01", "source": "Gaji", "amount": 4_000_000, "account_id": bca["id"], "notes": "Gaji utama"},
        {"entry_date": "2026-12-05", "source": "Bonus", "amount": 1_000_000, "account_id": bca["id"], "notes": "Bonus proyek"},
        {"entry_date": "2026-12-10", "source": "Gaji", "amount": 500_000, "account_id": bca["id"], "notes": "Tunjangan"},
    ):
        r = tc.post("/api/wallets/incomes", json=payload)
        assert r.status_code == 200, r.text

    r_daily = tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-10",
            "amount": 600_000,
            "category_id": makan["id"],
            "account_id": bca["id"],
            "description": "Belanja makan",
        },
    )
    assert r_daily.status_code == 200, r_daily.text

    r_special = tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-12",
            "amount": 200_000,
            "category_id": liburan["id"],
            "account_id": bca["id"],
            "description": "Tiket kereta",
        },
    )
    assert r_special.status_code == 200, r_special.text

    dash_dec = tc.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-16").json()
    pbs = dash_dec["period_balance_summary"]
    assert pbs["daily_budget_total"] == 3_000_000
    assert pbs["daily_budget_spent"] == 600_000
    assert pbs["daily_budget_remaining"] == 2_400_000
    assert pbs["daily_budget_status"] == "safe"
    assert pbs["remaining_days"] == 16
    assert pbs["safe_daily_remaining"] == 150_000
    assert pbs["net_cashflow"] == 4_700_000
    assert pbs["net_cashflow_status"] == "surplus"
    assert pbs["total_wallet_balance"] == dash_dec["ledger_summary"]["liquid_balance"]
    assert pbs["total_wallet_balance"] == 9_700_000
    assert pbs["non_daily_remaining_total"] == 300_000
    assert pbs["free_unallocated_cash"] == 7_000_000
    for key in (
        "daily_budget_total_formatted",
        "daily_budget_spent_formatted",
        "daily_budget_remaining_formatted",
        "safe_daily_remaining_formatted",
        "net_cashflow_formatted",
        "total_wallet_balance_formatted",
        "non_daily_remaining_total_formatted",
        "free_unallocated_cash_formatted",
    ):
        assert isinstance(pbs[key], str) and "Rp" in pbs[key]

    by_src = dash_dec["income_by_source"]
    assert len(by_src) == 2
    assert by_src[0]["source"] == "Gaji"
    assert by_src[0]["total"] == 4_500_000
    assert by_src[0]["count"] == 2
    assert by_src[0]["pct"] == 81.8
    assert by_src[1]["source"] == "Bonus"
    assert by_src[1]["total"] == 1_000_000
    assert by_src[1]["count"] == 1
    assert by_src[1]["pct"] == 18.2

    incomes_dec = dash_dec["period_incomes"]
    assert [it["entry_date"] for it in incomes_dec] == ["2026-12-10", "2026-12-05", "2026-12-01"]

    # Skenario 2: Lewat batas & Defisit (November 2026, as_of_date = 2026-11-26 -> sisa 5 hari inklusif)
    plan_nov = tc.put(
        "/api/budget-planner/2026/11",
        json={
            "funding_mode": "manual",
            "monthly_budget": 1_000_000,
            "category_allocations": [{"category_id": makan["id"], "percentage": 100}],
        },
    )
    assert plan_nov.status_code == 200, plan_nov.text
    assert (
        tc.post(
            "/api/wallets/incomes",
            json={"entry_date": "2026-11-02", "source": "Freelance", "amount": 500_000, "account_id": bca["id"]},
        ).status_code
        == 200
    )
    assert (
        tc.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-11-10",
                "amount": 1_200_000,
                "category_id": makan["id"],
                "account_id": bca["id"],
                "description": "Belanja berlebih",
            },
        ).status_code
        == 200
    )

    dash_nov = tc.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-26").json()
    pbs_nov = dash_nov["period_balance_summary"]
    assert pbs_nov["daily_budget_remaining"] == -200_000
    assert pbs_nov["daily_budget_status"] == "over"
    assert pbs_nov["remaining_days"] == 5
    assert pbs_nov["safe_daily_remaining"] == 0
    assert pbs_nov["net_cashflow"] == -700_000
    assert pbs_nov["net_cashflow_status"] == "deficit"


def test_css_and_ui_integrity_scanner() -> None:
    static_root = ROOT / "web" / "static"
    tokens_text = (static_root / "css" / "tokens.css").read_text(encoding="utf-8")
    defined_tokens = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", tokens_text))
    assert defined_tokens, "tokens.css harus memuat definisi custom properties"

    undefined_refs: list[str] = []
    for path in sorted(static_root.rglob("*")):
        if path.suffix not in {".css", ".js", ".html"}:
            continue
        text = path.read_text(encoding="utf-8")
        assert "\u2013" not in text, f"En-dash ditemukan di {path.relative_to(ROOT)}"
        assert "\u2014" not in text, f"Em-dash ditemukan di {path.relative_to(ROOT)}"
        for idx, line in enumerate(text.splitlines(), 1):
            for match in re.finditer(r"var\((--[a-zA-Z0-9_-]+)", line):
                token_name = match.group(1)
                if token_name not in defined_tokens:
                    undefined_refs.append(f"{path.relative_to(ROOT)}:{idx}: {token_name}")

    assert not undefined_refs, f"Token CSS tidak terdefinisi ditemukan: {undefined_refs}"

    for router_rel in ("web/routers/dashboard.py", "web/routers/settings.py"):
        router_text = (ROOT / router_rel).read_text(encoding="utf-8")
        assert "\u2013" not in router_text, f"En-dash ditemukan di {router_rel}"
        assert "\u2014" not in router_text, f"Em-dash ditemukan di {router_rel}"

    components_css = (static_root / "css" / "components.css").read_text(encoding="utf-8")
    wealth_hero_match = re.search(r"\.wealth-hero\s*\{([^}]*)\}", components_css)
    assert wealth_hero_match is not None, "Blok .wealth-hero tidak ditemukan di components.css"
    wealth_hero_block = wealth_hero_match.group(1)
    assert "color: #ffffff" not in wealth_hero_block.lower()
    assert "background: var(--bg-surface)" in wealth_hero_block

    wealth_js = (static_root / "js" / "views" / "wealth.js").read_text(encoding="utf-8")
    assert "rgba(255,255,255" not in wealth_js.replace(" ", "")

    layout_css = (static_root / "css" / "layout.css").read_text(encoding="utf-8")
    assert re.search(
        r"\.icon-btn\.mobile-only-btn\s*,\s*\.mobile-only-btn\s*\{\s*display:\s*none\s*!important;\s*\}",
        layout_css,
    ), ".mobile-only-btn wajib disembunyikan dengan display: none !important di desktop"
    mobile_media_match = re.search(r"@media\s*\(max-width:\s*1023px\)\s*\{([\s\S]*)", layout_css)
    assert mobile_media_match is not None
    assert re.search(
        r"\.icon-btn\.mobile-only-btn\s*,\s*\.mobile-only-btn\s*\{\s*display:\s*inline-flex\s*!important;\s*\}",
        mobile_media_match.group(1),
    ), ".mobile-only-btn wajib muncul dengan display: inline-flex !important di mobile"

    index_html = (static_root / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-privacy-toggle"' in index_html
    assert 'aria-pressed="false"' in index_html

    utils_js = (static_root / "js" / "utils.js").read_text(encoding="utf-8")
    for helper in ("export function isPrivacyMode", "export function togglePrivacyMode", "export function applyPrivacyMask"):
        assert helper in utils_js, f"Helper {helper} tidak ditemukan di utils.js"

    drawer_js = (static_root / "js" / "components" / "accountMutationsDrawer.js").read_text(encoding="utf-8")
    assert "Pos Terkunci" not in drawer_js

    dashboard_js = (static_root / "js" / "views" / "dashboard.js").read_text(encoding="utf-8")
    for marker in ("data-dash-lens", "Sisa Belanja Periode Ini", "Uang Bebas", "Total Saldo", "Buka halaman penuh"):
        assert marker in dashboard_js, f"Marker {marker} hilang di dashboard.js"

    planner_js = (static_root / "js" / "components" / "budgetPlanner.js").read_text(encoding="utf-8")
    assert "Uang Bebas" in planner_js
