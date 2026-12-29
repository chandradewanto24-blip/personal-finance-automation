"""Pengujian regresi PR #20: 9 bug analitik/privasi, Sudah Benar, Semua Periode, dan 2 visual baru."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from models.domain import Category, Transaction
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    REASON_TABS_MAP,
    TAB_SETTINGS,
    _build_sheet_payloads,
    _parse_dismissed_hints_json,
)
from services.stats_engine import (
    build_all_periods_analytics,
    compute_behavior_summary,
    compute_category_map_and_top_transactions,
    compute_daily_discipline,
    compute_money_flow,
)
from web.main import create_app

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_UI_TERMS: tuple[str, ...] = (
    "ewma",
    "spc",
    "iqr",
    "z-score",
    "zscore",
    "pareto",
    "poka-yoke",
    "pokayoke",
    "saving rate",
    "burn-up",
    "burnup",
    "outlier",
    "rollover",
    "realisasi",
    "alokasi",
    "cutoff",
    "pos terkunci",
    "\u2014",
    "\u2013",
)


def _iter_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        found.append((path, obj))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_iter_strings(item, f"{path}[{idx}]"))
    elif isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(_iter_strings(value, f"{path}.{key}"))
    return found


def _assert_clean_copy(payload: Any, context: str) -> None:
    violations: list[str] = []
    for path, text in _iter_strings(payload):
        lower = text.lower()
        for term in FORBIDDEN_UI_TERMS:
            if term in lower:
                violations.append(f"{context} {path} memuat '{term}': {text!r}")
    assert not violations, "Ditemukan istilah terlarang:\n" + "\n".join(violations)


def _make_cat(cat_id: int, name: str, scope: str = "daily") -> Category:
    return Category(
        id=cat_id,
        name=name,
        transaction_type="expense",
        is_active=True,
        budget_scope=scope,
    )


def _make_tx(
    tx_id: int,
    tx_date: date,
    amount: int | float,
    cat_id: int,
    cat_name: str,
    *,
    desc: str = "Test",
    is_reward: bool = False,
) -> Transaction:
    return Transaction(
        id=tx_id,
        transaction_date=tx_date,
        amount=amount,
        transaction_type="expense",
        category_id=cat_id,
        category_name=cat_name,
        account_id=1,
        account_name="BCA",
        description=desc,
        is_reward=is_reward,
        is_complete=True,
    )


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pr20_test.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        svc = BudgetControlService.from_env()
        yield tc, svc


def test_mom_delta_pct_uses_daily_rate_and_requires_7_days() -> None:
    cats = [_make_cat(1, "Makan")]
    cur_tx = [_make_tx(1, date(2026, 12, 7), 700_000, 1, "Makan")]
    prev_tx = [_make_tx(2, date(2026, 11, 15), 3_000_000, 1, "Makan")]

    # Laju sama: 100rb/hari (7 hari) vs 100rb/hari (30 hari) -> 0.0%
    cmap_same, _ = compute_category_map_and_top_transactions(
        active_expenses=cur_tx,
        prev_expenses=prev_tx,
        categories=cats,
        allocations=[],
        monthly_budget=3_000_000,
        elapsed_days=7,
        prev_active_days=30,
    )
    assert cmap_same["daily_categories"][0]["mom_delta_pct"] == 0.0

    # Periode berjalan < 7 hari -> None
    cmap_early, _ = compute_category_map_and_top_transactions(
        active_expenses=cur_tx,
        prev_expenses=prev_tx,
        categories=cats,
        allocations=[],
        monthly_budget=3_000_000,
        elapsed_days=6,
        prev_active_days=30,
    )
    assert cmap_early["daily_categories"][0]["mom_delta_pct"] is None

    # Lintas bulan durasi berbeda: 23 hari vs 31 hari dengan laju 100rb/hari -> 0.0%
    cur_23 = [_make_tx(3, date(2026, 2, 10), 2_300_000, 1, "Makan")]
    prev_31 = [_make_tx(4, date(2026, 1, 10), 3_100_000, 1, "Makan")]
    cmap_diff, _ = compute_category_map_and_top_transactions(
        active_expenses=cur_23,
        prev_expenses=prev_31,
        categories=cats,
        allocations=[],
        monthly_budget=3_000_000,
        elapsed_days=23,
        prev_active_days=31,
    )
    assert cmap_diff["daily_categories"][0]["mom_delta_pct"] == 0.0


def test_top_concentration_summary_formats_five_and_four_categories() -> None:
    cats = [
        _make_cat(1, "Kos"),
        _make_cat(2, "Date"),
        _make_cat(3, "Makanan & Minuman"),
        _make_cat(4, "Gift"),
        _make_cat(5, "Transport"),
        _make_cat(6, "Lainnya"),
    ]
    # 5 kategori pertama = 86% (20+19+17+16+14 = 86), ke-6 = 14%
    txs_five = [
        _make_tx(1, date(2026, 12, 1), 200_000, 1, "Kos"),
        _make_tx(2, date(2026, 12, 2), 190_000, 2, "Date"),
        _make_tx(3, date(2026, 12, 3), 170_000, 3, "Makanan & Minuman"),
        _make_tx(4, date(2026, 12, 4), 160_000, 4, "Gift"),
        _make_tx(5, date(2026, 12, 5), 140_000, 5, "Transport"),
        _make_tx(6, date(2026, 12, 6), 140_000, 6, "Lainnya"),
    ]
    cmap_five, _ = compute_category_map_and_top_transactions(
        active_expenses=txs_five,
        prev_expenses=[],
        categories=cats,
        allocations=[],
        monthly_budget=1_000_000,
    )
    assert (
        cmap_five["top_concentration_summary"]
        == "5 kategori teratas (Kos, Date, Makanan & Minuman, dan 2 lainnya) menyerap 86% pengeluaran."
    )

    txs_four = [
        _make_tx(1, date(2026, 12, 1), 300_000, 1, "Kos"),
        _make_tx(2, date(2026, 12, 2), 250_000, 2, "Date"),
        _make_tx(3, date(2026, 12, 3), 160_000, 3, "Makanan & Minuman"),
        _make_tx(4, date(2026, 12, 4), 140_000, 4, "Gift"),
        _make_tx(5, date(2026, 12, 5), 75_000, 5, "Transport"),
        _make_tx(6, date(2026, 12, 6), 75_000, 6, "Lainnya"),
    ]
    cmap_four, _ = compute_category_map_and_top_transactions(
        active_expenses=txs_four,
        prev_expenses=[],
        categories=cats,
        allocations=[],
        monthly_budget=1_000_000,
    )
    assert "dan " not in cmap_four["top_concentration_summary"].split("(")[1].split(")")[0]
    assert "4 kategori teratas (Kos, Date, Makanan & Minuman, Gift) menyerap 85% pengeluaran." == cmap_four["top_concentration_summary"]


def test_money_flow_discipline_behavior_and_all_periods_engine() -> None:
    # Normal surplus
    flow_ok = compute_money_flow(10_000_000, 3_000_000, 2_000_000)
    assert flow_ok["has_income"] is True
    assert flow_ok["is_deficit"] is False
    assert flow_ok["saved_amount"] == 5_000_000
    assert flow_ok["deficit_bar_pct"] == 0.0
    assert round(flow_ok["daily_bar_pct"] + flow_ok["non_daily_bar_pct"] + flow_ok["saved_bar_pct"], 1) == 100.0

    # 0 income must NOT be marked deficit
    flow_no_inc = compute_money_flow(0, 300_000, 100_000)
    assert flow_no_inc["has_income"] is False
    assert flow_no_inc["is_deficit"] is False
    assert flow_no_inc["saved_pct"] is None
    assert flow_no_inc["deficit_bar_pct"] == 0.0
    assert flow_no_inc["daily_bar_pct"] == 75.0
    assert flow_no_inc["non_daily_bar_pct"] == 25.0

    # True deficit
    flow_def = compute_money_flow(2_000_000, 1_800_000, 1_200_000)
    assert flow_def["is_deficit"] is True
    assert flow_def["deficit_amount"] == 1_000_000
    assert flow_def["deficit_bar_pct"] > 0
    assert round(flow_def["daily_bar_pct"] + flow_def["non_daily_bar_pct"] + flow_def["deficit_bar_pct"], 1) == 100.0

    # Discipline
    disc = compute_daily_discipline(
        [
            {"date": "2026-12-01", "day_label": "1 Des", "daily_spent": 0, "is_future": False},
            {"date": "2026-12-02", "day_label": "2 Des", "daily_spent": 50_000, "is_future": False},
            {"date": "2026-12-03", "day_label": "3 Des", "daily_spent": 150_000, "is_future": False},
            {"date": "2026-12-04", "day_label": "4 Des", "daily_spent": 0, "is_future": True},
        ],
        daily_base_budget=100_000,
    )
    assert disc["zero_spend_days"] == 1
    assert disc["safe_days"] == 1
    assert disc["over_days"] == 1
    assert disc["elapsed_days"] == 3

    # Behavior top_mover
    beh = compute_behavior_summary(
        {
            "daily_spent": 700_000,
            "non_daily_spent": 300_000,
            "daily_pct": 70.0,
            "non_daily_pct": 30.0,
            "daily_categories": [
                {"category_id": 1, "category_name": "Makan", "tx_count": 3, "spent": 400_000, "mom_delta_pct": -15.0},
                {"category_id": 2, "category_name": "Kopi", "tx_count": 4, "spent": 300_000, "mom_delta_pct": 42.0},
            ],
        },
        elapsed_days=7,
    )
    assert beh["top_mover"]["category_name"] == "Kopi"
    assert beh["top_mover"]["direction"] == "up"
    assert beh["scope_split"]["daily_pct"] == 70.0

    # All periods engine
    cats = [_make_cat(1, "Makan"), _make_cat(2, "Kos", "special")]
    entries = [
        {
            "year": 2026,
            "month": i,
            "period_label": f"Periode {i}",
            "income_total": 1_000_000,
            "daily_spent": 400_000,
            "non_daily_spent": 200_000,
            "safe_days": 10,
            "zero_spend_days": 2,
            "over_days": 1,
            "elapsed_days": 13,
        }
        for i in range(1, 6)
    ]
    all_res = build_all_periods_analytics(
        period_entries=entries,
        all_expenses=[
            _make_tx(1, date(2026, 5, 1), 400_000, 1, "Makan"),
            _make_tx(2, date(2026, 5, 2), 200_000, 2, "Kos"),
        ],
        categories=cats,
        weekday_samples=[(date(2026, 5, 1), Decimal("50000"))],
        date_range_label="1 Jan 2026 sampai 31 Mei 2026",
    )
    assert all_res["period_count"] == 5
    assert len(all_res["period_trends"]) == 5
    assert all_res["money_flow"]["income_total"] == 5_000_000
    assert all_res["discipline_summary"]["elapsed_days"] == 65
    _assert_clean_copy(all_res, "build_all_periods_analytics")


def test_data_check_hints_dismiss_api_and_sheets_sync(api_client) -> None:
    tc, svc = api_client
    today = date(2026, 12, 20)
    acc = svc.create_account(name="BCA", account_type="bank", initial_balance=5_000_000)
    cat_lain = next(
        (c for c in svc.list_categories(active_only=False) if c.name.lower() == "lainnya"),
        None,
    )
    if cat_lain is None:
        cat_lain = svc.create_category("Lainnya")
    svc.save_budget_period(
        year=2026,
        month=12,
        monthly_budget=3_000_000,
        default_daily_budget=100_000,
        effective_start_date=date(2026, 12, 1),
        effective_end_date=date(2026, 12, 31),
    )
    # Create duplicate + heavy Lainnya
    svc.record_expense(
        transaction_date=date(2026, 12, 18),
        amount=80_000,
        category_id=cat_lain.id,
        account_id=acc.id,
        description="Kopi Kembar",
    )
    svc.record_expense(
        transaction_date=date(2026, 12, 18),
        amount=80_000,
        category_id=cat_lain.id,
        account_id=acc.id,
        description="Kopi Kembar",
    )

    dash1 = tc.get(f"/api/dashboard?year=2026&month=12&as_of_date={today.isoformat()}")
    assert dash1.status_code == 200
    hints1 = dash1.json()["data_check_hints"]
    assert hints1
    for h in hints1:
        assert h.get("hint_key")

    dup_hint = next(h for h in hints1 if h["code"] == "possible_duplicate")
    key_to_dismiss = dup_hint["hint_key"]
    assert key_to_dismiss.startswith("possible_duplicate:2026-12:2026-12-18:80000:")

    # Dismiss via API
    d_res = tc.post("/api/analytics/data-checks/dismiss", json={"hint_key": key_to_dismiss})
    assert d_res.status_code == 200
    assert d_res.json()["ok"] is True

    # Gone in both /api/dashboard and /api/analytics/categories
    dash2 = tc.get(f"/api/dashboard?year=2026&month=12&as_of_date={today.isoformat()}").json()
    assert all(h["hint_key"] != key_to_dismiss for h in dash2["data_check_hints"])

    an2 = tc.get(f"/api/analytics/categories?year=2026&month=12&as_of_date={today.isoformat()}").json()
    assert all(h["hint_key"] != key_to_dismiss for h in an2["data_check_hints"])

    # Sheets sync mapping & TAB_SETTINGS payload export & parser
    assert REASON_TABS_MAP["dismiss_data_check_hint"] == (TAB_SETTINGS,)
    payloads = _build_sheet_payloads(svc, as_of_date=today, tabs=(TAB_SETTINGS,))
    settings_rows = payloads[TAB_SETTINGS]
    exported = next(
        (r[1] for r in settings_rows if len(r) >= 2 and r[0] == "dismissed_data_check_hints"),
        None,
    )
    assert exported is not None
    assert key_to_dismiss in json.loads(exported)

    # Union merge logic preserves both local & sheets keys
    sheets_keys = _parse_dismissed_hints_json(json.dumps(["stale_reconcile:2026-11:acc:1", key_to_dismiss]))
    local_keys = svc.get_dismissed_data_check_hints()
    merged = list(dict.fromkeys([*sheets_keys, *local_keys]))[-200:]
    assert "stale_reconcile:2026-11:acc:1" in merged
    assert key_to_dismiss in merged


def test_all_periods_endpoint_category_scope_all_and_tx_date_filter(api_client) -> None:
    tc, svc = api_client
    acc = svc.create_account(name="Mandiri", account_type="bank", initial_balance=10_000_000)
    cat_makan = next(
        (c for c in svc.list_categories(active_only=False) if "makan" in c.name.lower()),
        None,
    ) or svc.create_category("Makan")

    # Seed 5 saved periods (more than the 4-period default limit)
    for m in range(7, 12):
        svc.save_budget_period(
            year=2026,
            month=m,
            monthly_budget=1_500_000,
            default_daily_budget=50_000,
            effective_start_date=date(2026, m, 1),
            effective_end_date=date(2026, m, 28),
        )
        svc.record_income(
            account_id=acc.id,
            entry_date=date(2026, m, 2),
            amount=2_000_000,
            source="Gaji",
        )
        svc.record_expense(
            transaction_date=date(2026, m, 10),
            amount=300_000,
            category_id=cat_makan.id,
            account_id=acc.id,
            description=f"Makan bulan {m}",
        )
    # Close July 2026 to verify closed-period protection in scope=all
    svc.close_budget_period(2026, 7, confirmed=True, as_of_date=date(2026, 11, 20))

    # Add an extra transaction on a different date in Nov 2026
    svc.record_expense(
        transaction_date=date(2026, 11, 15),
        amount=45_000,
        category_id=cat_makan.id,
        account_id=acc.id,
        description="Snack 15 Nov",
    )

    all_res = tc.get("/api/analytics/all-periods?as_of_date=2026-11-20")
    assert all_res.status_code == 200
    all_json = all_res.json()
    assert all_json["period_count"] == 5
    assert len(all_json["period_trends"]) == 5
    assert all_json["money_flow"]["income_total"] == 10_000_000
    assert all_json["money_flow"]["daily_spent"] == 1_545_000
    _assert_clean_copy(all_json, "/api/analytics/all-periods")

    # Category detail scope=all aggregates across all 5 periods
    cd_res = tc.get(
        f"/api/categories/{cat_makan.id}/detail?year=2026&month=11&scope=all&as_of_date=2026-11-20"
    )
    assert cd_res.status_code == 200
    cd_json = cd_res.json()
    assert cd_json["scope"] == "all"
    assert cd_json["tx_count"] == 6
    assert cd_json["total_spent"] == 1_545_000

    # GET /api/transactions?scope=all returns cross-period items and guards closed July period
    tx_all = tc.get("/api/transactions?year=2026&month=11&scope=all&kind=expense")
    assert tx_all.status_code == 200
    items_all = tx_all.json()["items"]
    assert len(items_all) == 6
    july_item = next(it for it in items_all if it["transaction_date"] == "2026-07-10")
    assert july_item["editable"] is False
    assert july_item["deletable"] is False

    # GET /api/transactions with exact date_from/date_to filter
    tx_date = tc.get(
        "/api/transactions?year=2026&month=11&scope=period&date_from=2026-11-15&date_to=2026-11-15&kind=expense"
    )
    assert tx_date.status_code == 200
    date_items = tx_date.json()["items"]
    assert len(date_items) == 1
    assert date_items[0]["description"] == "Snack 15 Nov"

    # Inverted date range returns 400
    bad_range = tc.get("/api/transactions?date_from=2026-11-20&date_to=2026-11-10")
    assert bad_range.status_code == 400

    # Planner returns period_status / can_close / can_reopen
    pl_july = tc.get("/api/budget-planner?year=2026&month=7&as_of_date=2026-11-20")
    assert pl_july.status_code == 200
    assert pl_july.json()["period_status"] == "past"
    assert pl_july.json()["can_reopen"] is True
    assert pl_july.json()["can_close"] is False


def test_frontend_static_contracts_pr20() -> None:
    dashboard_js = (ROOT / "web/static/js/views/dashboard.js").read_text(encoding="utf-8")
    charts_js = (ROOT / "web/static/js/charts.js").read_text(encoding="utf-8")
    utils_js = (ROOT / "web/static/js/utils.js").read_text(encoding="utf-8")
    budget_planner_js = (ROOT / "web/static/js/components/budgetPlanner.js").read_text(encoding="utf-8")
    transactions_js = (ROOT / "web/static/js/views/transactions.js").read_text(encoding="utf-8")

    # 1 & 2. No duplicate top_concentration_summary or projection_message in charts.js
    assert "insufficientMsg" not in charts_js
    assert "showSummaryNote = false" in charts_js
    assert "projection_message" not in charts_js
    assert "Minimal 4 hari berjalan" in dashboard_js
    assert "Minimal 3 hari berjalan" not in dashboard_js

    # 3. Dynamic clientWidth on all 4 Analitik charts, ResizeObserver cleanup, no static W = 460/680
    assert not re.search(r"\bconst\s+W\s*=\s*(?:460|680)\b", charts_js)
    assert charts_js.count("bindChartResize(container, draw)") >= 4
    assert "container.clientWidth" in charts_js
    assert "isConnected" in charts_js

    # 4. Dedicated top lane + Normal rect badge in daily pattern chart
    assert "nonDailyLaneY" in charts_js
    assert 'fill-opacity="0.92"' in charts_js

    # 7. No .slice(0, 12) on period labels; uses 2-line tspan
    assert ".slice(0, 12)" not in charts_js
    assert "<tspan" in charts_js

    # 8. Privacy mask in openDrawer & 6 dynamic components, zero MutationObserver anywhere in modified JS
    assert "applyPrivacyMask(panel)" in utils_js
    assert "typeof mountResult.then" in utils_js
    for rel_path in (
        "web/static/js/utils.js",
        "web/static/js/components/budgetPlanner.js",
        "web/static/js/components/categoryDrawer.js",
        "web/static/js/components/accountMutationsDrawer.js",
        "web/static/js/components/debtLedger.js",
        "web/static/js/components/recurringSection.js",
        "web/static/js/components/editors.js",
        "web/static/js/views/dashboard.js",
        "web/static/js/views/transactions.js",
        "web/static/js/charts.js",
    ):
        text = (ROOT / rel_path).read_text(encoding="utf-8")
        assert "applyPrivacyMask" in text or rel_path.endswith("charts.js"), f"applyPrivacyMask hilang di {rel_path}"
        assert "MutationObserver" not in text, f"MutationObserver dilarang di {rel_path}"
        assert "\u2014" not in text and "\u2013" not in text, f"Em/en-dash ditemukan di {rel_path}"

    # 9, 10, 11, 12. UI hooks
    assert "Sudah Benar" in dashboard_js
    assert "data-check-dismiss" in dashboard_js
    assert "data-an-scope" in dashboard_js
    assert "renderMoneyFlowBar" in dashboard_js
    assert "renderDailyDisciplineStrip" in dashboard_js
    assert "data-tx-scope" in transactions_js
    assert "tx-date-filter-chip" in transactions_js
    assert "dash-close-period-card" not in dashboard_js
    assert "close-period-section" in budget_planner_js
    assert "btn-close-period" in budget_planner_js
    assert "btn-reopen-period" in budget_planner_js

    # Ensure zero banned jargon in new CSS/JS text & verify HIG font range (12-28px)
    components_css = (ROOT / "web/static/css/components.css").read_text(encoding="utf-8")
    pr20_css = components_css.split("/* PR #20:", 1)[1]
    assert "px" not in re.sub(r"font-size:\s*var\(--fs-[a-z]+\)", "", pr20_css) or all(
        12 <= float(val) <= 28 for val in re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px", pr20_css)
    )
    assert "max-height: 290px;" in components_css
