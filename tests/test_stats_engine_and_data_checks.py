"""Pengujian mesin statistika, Perlu Dicek 1-klik, filter Transaksi/Kalender, dan aturan anti-jargon."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from models.domain import BudgetAllocation, Category, Transaction
from services.budget_service import BudgetControlService
from services.stats_engine import (
    compute_category_map_and_top_transactions,
    compute_daily_series_and_projection,
    compute_period_trends,
    compute_robust_daily_stats,
    compute_weekday_pattern,
)
from web.main import create_app

FORBIDDEN_JARGON: tuple[str, ...] = (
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
    "anomali",
    "smoothing",
    "sample size",
    "ucl",
    "\u2014",
    "\u2013",
)

FORBIDDEN_WORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mad", re.compile(r"\bmad\b", re.IGNORECASE)),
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
            # Nilai teknis internal seperti key dict boleh teknis; teks string nilai wajib bebas jargon
            found.extend(_iter_strings(value, f"{path}.{key}"))
    return found


def _assert_no_forbidden_jargon(payload: Any, context: str) -> None:
    violations: list[str] = []
    for path, text in _iter_strings(payload):
        lower = text.lower()
        for term in FORBIDDEN_JARGON:
            if term in lower:
                violations.append(f"{context} {path} memuat '{term}': {text!r}")
        for term, pat in FORBIDDEN_WORD_PATTERNS:
            if pat.search(text):
                violations.append(f"{context} {path} memuat '{term}': {text!r}")
    assert not violations, "Ditemukan jargon terlarang:\n" + "\n".join(violations)


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "stats_checks_test.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc, db_file


def test_robust_daily_stats_skewed_and_zero_heavy_fallback() -> None:
    # 9 hari Rp30rb + 1 hari Rp460rb -> median Rp30rb, mean Rp73rb (berbeda > 35%), 1 hari lonjakan
    elapsed = [
        (date(2026, 12, d), Decimal("460000" if d == 10 else "30000"))
        for d in range(1, 11)
    ]
    stats = compute_robust_daily_stats(elapsed)
    assert stats["elapsed_days"] == 10
    assert stats["has_enough_data"] is True
    assert stats["median_daily"] == 30_000
    assert stats["mean_daily"] == 73_000
    assert stats["mean_median_divergent"] is True
    assert stats["spike_count"] == 1
    assert stats["spike_days"][0]["date"] == "2026-12-10"
    assert stats["spike_days"][0]["amount"] == 460_000
    assert "Belanja normal/hari" in stats["normal_spend_summary"]
    assert "1 hari belanja melonjak" in stats["spike_summary"]
    _assert_no_forbidden_jargon(stats, "robust_skewed")

    # Data dominan nol (median = 0, iqr = 0): hari normal kecil tidak dianggap lonjakan
    zero_heavy = [
        (date(2026, 12, 1), Decimal("0")),
        (date(2026, 12, 2), Decimal("0")),
        (date(2026, 12, 3), Decimal("0")),
        (date(2026, 12, 4), Decimal("0")),
        (date(2026, 12, 5), Decimal("30000")),
        (date(2026, 12, 6), Decimal("32000")),
        (date(2026, 12, 7), Decimal("28000")),
    ]
    zh_stats = compute_robust_daily_stats(zero_heavy)
    assert zh_stats["median_daily"] == 0
    assert zh_stats["spike_count"] == 0
    assert zh_stats["spike_days"] == []
    _assert_no_forbidden_jargon(zh_stats, "robust_zero_heavy")


def test_daily_series_smoothing_projection_and_under_4_days_guard() -> None:
    p_start = date(2026, 12, 1)
    p_end = date(2026, 12, 10)
    daily_map = {
        date(2026, 12, 1): Decimal("40000"),
        date(2026, 12, 2): Decimal("60000"),
        date(2026, 12, 3): Decimal("50000"),
    }
    non_daily_map = {date(2026, 12, 2): Decimal("200000")}

    # < 4 hari: proyeksi tidak dipaksakan muncul
    series_3, proj_3 = compute_daily_series_and_projection(
        period_start=p_start,
        period_end=p_end,
        elapsed_days=3,
        period_status="current",
        as_of_date=date(2026, 12, 3),
        daily_base_budget=100_000,
        total_daily_budget=1_000_000,
        daily_by_date=daily_map,
        non_daily_by_date=non_daily_map,
        spike_date_set=set(),
    )
    assert len(series_3) == 10
    assert proj_3["has_enough_data"] is False
    assert proj_3["projected_end_daily"] is None
    assert proj_3["projected_variance"] is None
    assert (
        proj_3["projection_message"]
        == "Baru 3 hari tercatat. Perkiraan muncul setelah minimal 4 hari."
    )
    assert series_3[3]["is_future"] is True
    assert series_3[3]["cumulative_daily"] is None
    _assert_no_forbidden_jargon({"series": series_3, "proj": proj_3}, "proj_under_4")

    # >= 4 hari: hitung MA-7 & EWMA alpha=0.3 secara eksak
    daily_map[date(2026, 12, 4)] = Decimal("80000")
    daily_map[date(2026, 12, 5)] = Decimal("50000")
    series_5, proj_5 = compute_daily_series_and_projection(
        period_start=p_start,
        period_end=p_end,
        elapsed_days=5,
        period_status="current",
        as_of_date=date(2026, 12, 5),
        daily_base_budget=100_000,
        total_daily_budget=1_000_000,
        daily_by_date=daily_map,
        non_daily_by_date=non_daily_map,
        spike_date_set=set(),
    )
    # Day 1 ewma=40000
    # Day 2 ewma=0.3*60000 + 0.7*40000 = 46000
    # Day 3 ewma=0.3*50000 + 0.7*46000 = 47200
    # Day 4 ewma=0.3*80000 + 0.7*47200 = 57040
    # Day 5 ewma=0.3*50000 + 0.7*57040 = 54928
    assert series_5[0]["ewma_smoothed"] == 40_000
    assert series_5[4]["ewma_smoothed"] == 54_928
    assert series_5[4]["ma7_smoothed"] == 56_000
    assert series_5[4]["cumulative_daily"] == 280_000
    assert series_5[4]["ideal_cumulative"] == 500_000
    assert series_5[1]["non_daily_spent"] == 200_000
    assert series_5[1]["total_spent"] == 260_000

    # projected = 280000 + 54928 * 5 = 554640, variance = 1000000 - 554640 = 445360
    assert proj_5["has_enough_data"] is True
    assert proj_5["projected_end_daily"] == 554_640
    assert proj_5["projected_variance"] == 445_360
    assert proj_5["safe_daily_remaining"] == 144_000
    assert proj_5["status"] == "hemat"
    assert "Perkiraan akhir periode: hemat Rp445.360." == proj_5["projection_message"]
    _assert_no_forbidden_jargon({"series": series_5, "proj": proj_5}, "proj_5")


def test_category_map_top5_weekday_pattern_and_period_trends() -> None:
    cats = [
        Category(id=1, name="Makan", budget_scope="daily"),
        Category(id=2, name="Transport", budget_scope="daily"),
        Category(id=3, name="Relationship", budget_scope="special"),
        Category(id=4, name="Hobi", budget_scope="special"),
    ]
    allocs = [
        BudgetAllocation(id=1, year=2026, month=12, category_id=1, percentage=60, allocated_amount=600_000),
        BudgetAllocation(id=2, year=2026, month=12, category_id=2, percentage=40, allocated_amount=400_000),
        BudgetAllocation(id=3, year=2026, month=12, category_id=3, percentage=0, allocated_amount=300_000),
    ]
    txs = [
        Transaction(id=1, transaction_date=date(2026, 12, 1), transaction_type="expense", amount=500_000, category_id=1, category_name="Makan", description="Belanja bulanan", account_name="BCA"),
        Transaction(id=2, transaction_date=date(2026, 12, 2), transaction_type="expense", amount=200_000, category_id=2, category_name="Transport", description="BBM", account_name="GoPay"),
        Transaction(id=3, transaction_date=date(2026, 12, 3), transaction_type="expense", amount=350_000, category_id=3, category_name="Relationship", description="Dinner", category_budget_scope="special", account_name="BCA"),
        Transaction(id=4, transaction_date=date(2026, 12, 4), transaction_type="expense", amount=150_000, category_id=4, category_name="Hobi", description="Buku", category_budget_scope="special", account_name="GoPay"),
        Transaction(id=5, transaction_date=date(2026, 12, 5), transaction_type="expense", amount=100_000, category_id=1, category_name="Makan", description="Treat", is_reward=True, account_name="GoPay"),
        Transaction(id=6, transaction_date=date(2026, 12, 6), transaction_type="expense", amount=50_000, category_id=2, category_name="Transport", description="Parkir", account_name="Tunai"),
    ]
    prev_txs = [
        Transaction(id=10, transaction_date=date(2026, 11, 5), transaction_type="expense", amount=400_000, category_id=1, category_name="Makan"),
    ]
    cat_map, top5 = compute_category_map_and_top_transactions(
        active_expenses=txs,
        prev_expenses=prev_txs,
        categories=cats,
        allocations=allocs,
        monthly_budget=1_000_000,
    )
    assert cat_map["daily_spent"] == 750_000
    assert cat_map["non_daily_spent"] == 600_000
    assert cat_map["total_spent"] == 1_350_000
    assert sum(c["spent"] for c in cat_map["daily_categories"]) == 750_000
    assert sum(c["spent"] for c in cat_map["non_daily_categories"]) == 600_000

    nd_by_name = {c["category_name"]: c for c in cat_map["non_daily_categories"]}
    assert nd_by_name["Relationship"]["status"] == "over"
    assert nd_by_name["Relationship"]["status_label"] == "Lewat Rp50.000"
    assert nd_by_name["Hobi"]["status"] == "flexible"
    assert nd_by_name["Hobi"]["status_label"] == "Tanpa batas"

    d_by_name = {c["category_name"]: c for c in cat_map["daily_categories"]}
    assert d_by_name["Makan"]["mom_delta_pct"] == 25.0

    # Konsentrasi 80%: Makan(600rb) + Relationship(350rb) + Transport(250rb) = 1.2jt / 1.35jt = 88.9%
    assert cat_map["top_concentration_count"] == 3
    assert "menyerap" in cat_map["top_concentration_summary"]
    assert len(top5) == 5
    assert top5[0]["amount"] == 500_000
    assert top5[1]["amount"] == 350_000
    assert top5[1]["is_non_daily"] is True

    # Pola hari Senin-Minggu dengan Sabtu tertinggi
    samples: list[tuple[date, Decimal]] = []
    start = date(2026, 12, 7)  # Senin
    for i in range(14):
        cur = start + timedelta(days=i)
        amt = Decimal("120000") if cur.weekday() == 5 else Decimal("40000")
        samples.append((cur, amt))
    wp, wp_summary = compute_weekday_pattern(samples, elapsed_days=14)
    assert len(wp) == 7
    sabtu = next(r for r in wp if r["weekday_label"] == "Sabtu")
    assert sabtu["is_highest"] is True
    assert sabtu["median_spent"] == 120_000
    assert "Sabtu paling tinggi" in wp_summary

    # Tren multi-periode
    trends = compute_period_trends(
        [
            {"year": 2026, "month": 10, "period_label": "Okt 2026", "income_total": 5_000_000, "daily_spent": 2_000_000, "non_daily_spent": 1_000_000},
            {"year": 2026, "month": 11, "period_label": "Nov 2026", "income_total": 3_000_000, "daily_spent": 2_500_000, "non_daily_spent": 1_000_000},
        ]
    )
    assert trends[0]["saved_pct"] == 40.0
    assert trends[0]["saved_label"] == "Tersimpan 40%"
    assert trends[1]["net_saved"] == -500_000
    assert trends[1]["saved_label"] == "Lewat pemasukan"
    _assert_no_forbidden_jargon(
        {"cat_map": cat_map, "top5": top5, "wp": wp, "wp_summary": wp_summary, "trends": trends},
        "category_weekday_trends",
    )


def test_data_check_hints_all_four_scenarios_mark_non_daily_and_anti_jargon(api_client) -> None:
    client, db_file = api_client
    svc = BudgetControlService.from_sqlite(db_file)

    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    cats = {c["name"]: c["id"] for c in client.get("/api/meta").json()["categories"]}
    makan_id = cats["Makanan & Minuman"]
    lainnya_id = cats["Lainnya"]

    client.put(
        "/api/budget-planner/2026/12",
        json={"funding_mode": "manual", "monthly_budget": 1_500_000, "default_daily_budget": 50_000},
    )

    # Data awal bersih tanpa masalah: 4 hari normal baru direkonsiliasi
    for d in (1, 2, 3, 4):
        client.post(
            "/api/transactions",
            json={
                "transaction_date": f"2026-12-{d:02d}",
                "amount": 30_000,
                "category_id": makan_id,
                "account_id": bca["id"],
                "description": f"Makan siang {d}",
            },
        )
    client.post(
        "/api/wallets/reconciliations",
        json={"account_id": bca["id"], "reconciliation_date": "2026-12-04", "actual_balance": 4_880_000},
    )
    clean_dash = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-04").json()
    assert clean_dash["data_check_hints"] == []
    assert "rich_analytics" in clean_dash
    _assert_no_forbidden_jargon(clean_dash["rich_analytics"], "clean_dash_rich")

    # Pastikan data_check_hints & rich_analytics juga hadir di /api/analytics/categories
    clean_cat_analytics = client.get("/api/analytics/categories?year=2026&month=12&as_of_date=2026-12-04").json()
    assert "rich_analytics" in clean_cat_analytics
    assert clean_cat_analytics["data_check_hints"] == []
    _assert_no_forbidden_jargon(clean_cat_analytics["rich_analytics"], "clean_cat_analytics_rich")

    # Buat 4 masalah sekaligus:
    # 1) Pengeluaran Harian besar (Rp450rb = 30% dari Rp1,5jt, > 3 * median Rp30rb)
    spike_tx_id = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-20",
            "amount": 450_000,
            "category_id": lainnya_id,
            "account_id": bca["id"],
            "description": "Servis AC mendadak",
        },
    ).json()["transaction"]["id"]

    # 2) Transaksi kembar (2x Rp45rb tanggal sama & dompet sama, bukan split bill / rutin)
    for _ in range(2):
        client.post(
            "/api/transactions",
            json={
                "transaction_date": "2026-12-18",
                "amount": 45_000,
                "category_id": lainnya_id,
                "account_id": bca["id"],
                "description": "Beli kopi",
            },
        )

    # Split bill & transaksi rutin yang nominalnya kembar TIDAK boleh dianggap duplikat
    sb_res = client.post(
        "/api/split-bills",
        json={
            "transaction_date": "2026-12-15",
            "merchant": "Kafe",
            "category_id": makan_id,
            "payer_type": "self",
            "account_id": bca["id"],
            "participants": ["Saya", "Budi"],
            "items": [{"item_name": "Kopi", "qty": 2, "unit_price": 50_000, "assignments": ["Saya", "Budi"]}],
        },
    )
    assert sb_res.status_code in (200, 201)
    client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-15",
            "amount": 50_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Makan lain hari itu",
        },
    )
    # 3) Transaksi Lainnya sudah > 25% (450rb + 90rb = 540rb dari total 760rb)
    # 4) Pada 2026-12-22, rekonsiliasi terakhir 2026-12-04 sudah 18 hari lalu (> 14 hari)
    dash = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-22").json()
    hints = dash["data_check_hints"]
    hint_codes = [h["code"] for h in hints]
    assert "daily_spike_candidate" in hint_codes
    assert "possible_duplicate" in hint_codes
    assert "uncategorized_heavy" in hint_codes
    assert "stale_reconcile" in hint_codes
    assert len(hints) <= 4

    dup_hint = next(h for h in hints if h["code"] == "possible_duplicate")
    assert dup_hint["amount"] == 45_000
    assert dup_hint["date"] == "2026-12-18"
    assert dup_hint["action_label"] == "Cek Transaksi"

    spike_hint = next(h for h in hints if h["code"] == "daily_spike_candidate")
    assert spike_hint["transaction_id"] == spike_tx_id
    assert spike_hint["action_label"] == "Pindahkan ke Non-Harian"

    _assert_no_forbidden_jargon(dash["rich_analytics"], "dirty_dash_rich")
    _assert_no_forbidden_jargon(hints, "dirty_dash_hints")

    # Pastikan transaksi rutin yang tercatat ganda dengan tanggal/nominal sama tidak dihitung duplikat
    tpl = svc.create_recurring_template(
        name="Langganan Cloud",
        tx_type="pengeluaran",
        amount=60_000,
        category_id=makan_id,
        account_id=bca["id"],
        due_day=19,
    )
    svc.record_recurring_for_month(tpl.id, year=2026, month=12, action_date=date(2026, 12, 19))
    client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-19",
            "amount": 60_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Jajan sore",
        },
    )
    hints_with_rec = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-22").json()["data_check_hints"]
    dup_after_rec = next(h for h in hints_with_rec if h["code"] == "possible_duplicate")
    assert dup_after_rec["amount"] == 45_000

    # Aksi 1-klik pindahkan ke Non-Harian
    mark_res = client.post(f"/api/transactions/{spike_tx_id}/mark-non-daily")
    assert mark_res.status_code == 200, mark_res.text
    mark_data = mark_res.json()
    assert mark_data["transaction"]["is_reward"] is True
    assert mark_data["message"] == "Dipindahkan ke Non-Harian. Jatah hari ini diperbarui."
    _assert_no_forbidden_jargon(mark_data["message"], "mark_non_daily_msg")

    after_mark = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-22").json()
    assert all(h["code"] != "daily_spike_candidate" for h in after_mark["data_check_hints"])
    assert after_mark["rich_analytics"]["category_map"]["non_daily_spent"] == 450_000


def test_transactions_filters_auto_bank_clear_locked_pocket_and_calendar_non_daily(api_client) -> None:
    client, _ = api_client
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]
    gopay = client.post(
        "/api/wallets/accounts",
        json={"name": "GoPay", "account_type": "ewallet", "initial_balance": 500_000},
    ).json()["account"]

    client.put(
        "/api/budget-planner/2026/12",
        json={"funding_mode": "manual", "monthly_budget": 3_000_000, "default_daily_budget": 100_000},
    )
    cats = {c["name"]: c["id"] for c in client.get("/api/meta").json()["categories"]}
    makan_id = cats["Makanan & Minuman"]
    special_cat = client.post(
        "/api/settings/categories",
        json={"name": "Relationship", "budget_scope": "special"},
    ).json()["category"]
    pocket = client.post(
        "/api/locked-pockets",
        json={
            "name": "Dana Kos",
            "pocket_type": "routine_obligation",
            "allocated_amount": 1_000_000,
            "account_id": bca["id"],
        },
    ).json()["item"]

    # 1. Buat aturan biaya admin otomatis (affects_budget=True -> linked_transaction_id)
    client.put(
        f"/api/wallets/accounts/{bca['id']}/automation",
        json={
            "admin_fee_enabled": True,
            "monthly_admin_fee": 15_000,
            "admin_fee_day": 5,
            "admin_fee_affects_budget": True,
            "interest_start_date": "2026-12-01",
        },
    )
    client.post("/api/wallets/automation/run", json={"as_of_date": "2026-12-10"})

    # 2. Tambah pemasukan bunga bank otomatis (disembunyikan) & pemasukan gaji (tampil)
    client.post(
        "/api/wallets/incomes",
        json={"account_id": bca["id"], "entry_date": "2026-12-06", "amount": 5_000, "source": "Bunga Bank", "notes": "Bunga tabungan"},
    )
    client.post(
        "/api/wallets/incomes",
        json={"account_id": bca["id"], "entry_date": "2026-12-01", "amount": 3_000_000, "source": "Gaji", "notes": "Gaji Des"},
    )

    # 3. Transfer BCA -> GoPay berbiaya admin Rp2.500 (biaya admin transfer TIDAK boleh dianggap auto-bank)
    client.post(
        "/api/wallets/transfers",
        json={
            "from_account_id": bca["id"],
            "to_account_id": gopay["id"],
            "transfer_date": "2026-12-07",
            "amount": 500_000,
            "fee_amount": 2_500,
            "notes": "Isi saldo GoPay",
        },
    )

    # 4. Pengeluaran Harian & 3 jenis Non-Harian (special, reward, locked)
    client.post(
        "/api/transactions",
        json={"transaction_date": "2026-12-08", "amount": 40_000, "category_id": makan_id, "account_id": gopay["id"], "description": "Bakso"},
    )
    client.post(
        "/api/transactions",
        json={"transaction_date": "2026-12-08", "amount": 200_000, "category_id": special_cat["id"], "account_id": bca["id"], "description": "Makan malam spesial"},
    )
    client.post(
        "/api/transactions",
        json={"transaction_date": "2026-12-08", "amount": 100_000, "category_id": makan_id, "account_id": gopay["id"], "description": "Kado reward", "is_reward": True},
    )
    locked_tx_id = client.post(
        "/api/transactions",
        json={"transaction_date": "2026-12-08", "amount": 300_000, "category_id": makan_id, "account_id": bca["id"], "locked_pocket_id": pocket["id"], "description": "Bayar kos"},
    ).json()["transaction"]["id"]

    # 5. Pelunasan piutang masuk GoPay
    reimb_id = client.post(
        "/api/reimbursements",
        json={"direction": "receivable", "transaction_date": "2026-12-02", "counterparty": "Andi", "description": "Talangan", "total_amount": 50_000, "account_id": None},
    ).json()["item"]["id"]
    client.post(
        f"/api/reimbursements/{reimb_id}/payments",
        json={"account_id": gopay["id"], "amount": 50_000, "payment_date": "2026-12-09"},
    )

    # Uji hide_auto_bank=True (default): biaya admin otomatis & bunga bank disembunyikan, totals & transfer fee tetap utuh
    tx_hidden = client.get("/api/transactions?year=2026&month=12&as_of_date=2026-12-10").json()
    assert tx_hidden["hidden_auto_bank_count"] == 2
    assert tx_hidden["totals"]["income_total"] == 3_005_000
    assert any("Biaya admin transfer" in it["description"] for it in tx_hidden["items"])
    assert all("Bunga Bank" not in it["category_name"] for it in tx_hidden["items"])
    assert all("Biaya Admin Bulanan" not in it["description"] for it in tx_hidden["items"])

    # Uji hide_auto_bank=False: semua item auto-bank kembali tampil
    tx_shown = client.get("/api/transactions?year=2026&month=12&as_of_date=2026-12-10&hide_auto_bank=false").json()
    assert tx_shown["hidden_auto_bank_count"] == 0
    assert any("Bunga Bank" in it["category_name"] for it in tx_shown["items"])
    assert any("Biaya Admin Bulanan" in it["description"] for it in tx_shown["items"])

    # Uji filter account_id=gopay: mencakup pengeluaran, transfer masuk, dan pelunasan piutang GoPay saja
    tx_gopay = client.get(f"/api/transactions?year=2026&month=12&as_of_date=2026-12-10&account_id={gopay['id']}").json()
    gopay_descs = [it["description"] for it in tx_gopay["items"]]
    assert "Bakso" in gopay_descs
    assert "Kado reward" in gopay_descs
    assert any("Isi saldo GoPay" in d for d in gopay_descs)
    assert any("Andi" in d for d in gopay_descs)
    assert "Bayar kos" not in gopay_descs
    assert "Gaji Des" not in gopay_descs

    # Uji filter non_daily gabungan + alias special & reward + label seragam Non-Harian
    for kind_val in ("non_daily", "special", "reward"):
        res_nd = client.get(f"/api/transactions?year=2026&month=12&as_of_date=2026-12-10&kind={kind_val}").json()
        assert len(res_nd["items"]) == 3
        assert all(it["badge_label"] == "Non-Harian" for it in res_nd["items"])
        assert all(it["is_non_daily"] is True for it in res_nd["items"])

    # Uji Kalender: non_daily_spent = 200rb + 100rb + 300rb = 600rb tanpa memotong status harian (actual_today = 40rb)
    cal = client.get("/api/calendar?year=2026&month=12&as_of_date=2026-12-10").json()
    day8_cell = next(c for c in cal["active_days_list"] if c["date"] == "2026-12-08")
    assert day8_cell["actual_today"] == 40_000
    assert day8_cell["status_code"] == "hemat"
    assert day8_cell["non_daily_spent"] == 600_000
    assert day8_cell["non_daily_spent_formatted"] == "Rp600.000"

    day8_detail = client.get("/api/calendar/day?date=2026-12-08&year=2026&month=12&as_of_date=2026-12-10").json()
    assert len(day8_detail["expenses"]) == 4
    assert len(day8_detail["daily_expenses"]) == 1
    assert len(day8_detail["non_daily_expenses"]) == 3
    assert day8_detail["day_summary"]["non_daily_spent"] == 600_000

    # Uji edit tanpa clear_locked_pocket -> ikatan lama terjaga
    upd_keep = client.put(
        f"/api/transactions/{locked_tx_id}",
        json={
            "transaction_date": "2026-12-08",
            "amount": 300_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Bayar kos edit",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_keep.status_code == 200
    assert upd_keep.json()["transaction"]["locked_pocket_id"] == pocket["id"]

    # Uji clear_locked_pocket=True -> ikatan lama terlepas menjadi Harian
    upd_clear = client.put(
        f"/api/transactions/{locked_tx_id}",
        json={
            "transaction_date": "2026-12-08",
            "amount": 300_000,
            "category_id": makan_id,
            "account_id": bca["id"],
            "description": "Bayar kos pindah harian",
            "clear_locked_pocket": True,
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_clear.status_code == 200
    assert upd_clear.json()["transaction"]["locked_pocket_id"] is None

    day8_after = client.get("/api/calendar/day?date=2026-12-08&year=2026&month=12&as_of_date=2026-12-10").json()
    assert day8_after["day_summary"]["actual_today"] == 340_000
    assert day8_after["day_summary"]["non_daily_spent"] == 300_000


def test_zero_em_and_en_dash_in_new_and_modified_backend_files() -> None:
    root = Path(__file__).resolve().parents[1]
    targets = [
        "services/stats_engine.py",
        "services/mixins/analytics_mixin.py",
        "services/mixins/ledger_mixin.py",
        "web/schemas.py",
        "web/routers/dashboard.py",
        "web/routers/transactions.py",
        "web/routers/calendar.py",
        "tests/test_stats_engine_and_data_checks.py",
        "tests/test_golden_master_finance.py",
    ]
    for rel in targets:
        text = (root / rel).read_text(encoding="utf-8")
        assert "\u2013" not in text, f"En-dash ditemukan di {rel}"
        assert "\u2014" not in text, f"Em-dash ditemukan di {rel}"
