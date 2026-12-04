"""Pengujian parser desimal/sen, Scan Struk (mock Gemini), Arus Kas, Komposisi Aset & Financial Goals."""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services import receipt_scanner
from services.wealth_engine import (
    compute_asset_composition,
    compute_cash_flow_report,
    evaluate_financial_goals,
)
from utils.formatting import format_rupiah, parse_nominal_decimal
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PFA_DB_PATH", str(tmp_path / "decimals_sandbox.db"))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


# ---------------------------------------------------------------------------
# 1. Parser nominal tunggal (titik ribuan, koma sen, format m-Banking)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("745142.89", "745142.89"),
        ("745142,89", "745142.89"),
        ("745.142,89", "745142.89"),
        ("745,142.89", "745142.89"),
        ("100.000", "100000"),
        ("3.000.000,00", "3000000"),
        ("3000000", "3000000"),
        (745142.89, "745142.89"),
        (50_000, "50000"),
    ],
)
def test_parse_nominal_variants(raw, expected) -> None:
    assert parse_nominal_decimal(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["745.142,899", "12,5,5", "abc", ""])
def test_parse_nominal_rejects_bad_input(raw) -> None:
    with pytest.raises(ValueError):
        parse_nominal_decimal(raw)


def test_parse_nominal_rejects_more_than_two_decimals_unless_rounding() -> None:
    with pytest.raises(ValueError):
        parse_nominal_decimal(50_000.555)
    assert parse_nominal_decimal(50_000.555, round_extra_decimals=True) == Decimal("50000.56")


def test_format_rupiah_smart_cents() -> None:
    assert format_rupiah(745142.89) == "Rp745.142,89"
    assert format_rupiah(3_000_000) == "Rp3.000.000"
    assert format_rupiah(3_000_000.0) == "Rp3.000.000"


def test_cents_roundtrip_through_wallet_api_without_float_drift(client: TestClient) -> None:
    acc = client.post(
        "/api/wallets/accounts",
        json={"name": "BCA", "account_type": "bank", "initial_balance": "745.142,89"},
    ).json()["account"]
    assert acc["initial_balance"] == 745142.89
    assert acc["initial_balance_formatted"] == "Rp745.142,89"

    res = client.post(
        "/api/wallets/incomes",
        json={"account_id": acc["id"], "entry_date": "2026-11-05", "amount": "1.000,10", "source": "Gaji"},
    )
    assert res.status_code == 200, res.text
    res = client.post(
        "/api/wallets/incomes",
        json={"account_id": acc["id"], "entry_date": "2026-11-06", "amount": "2000.20", "source": "Bonus"},
    )
    assert res.status_code == 200, res.text

    wallets = client.get("/api/wallets").json()
    bca = next(a for a in wallets["accounts"] if a["id"] == acc["id"])
    # 745142.89 + 1000.10 + 2000.20 = 748143.19 (tanpa drift floating point)
    assert bca["current_balance"] == 748143.19
    assert bca["current_balance_formatted"] == "Rp748.143,19"


def test_excel_export_keeps_two_decimals(client: TestClient) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "bank", "initial_balance": "745142,89"},
    )
    resp = client.get("/api/settings/export/excel")
    assert resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(resp.content))
    found = False
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, (int, float)) and abs(float(cell.value) - 745142.89) < 0.001:
                    found = True
                    assert "0.00" in cell.number_format or "," in cell.number_format or "#" in cell.number_format
    assert found, "Nominal sen 745142.89 harus ikut tertulis di Excel"


# ---------------------------------------------------------------------------
# 2. Scan Struk / Screenshot (mock Gemini Vision)
# ---------------------------------------------------------------------------


def _gemini_payload(data: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]}


def _setup_wallets_and_post(client: TestClient, monkeypatch: pytest.MonkeyPatch, extracted: dict):
    client.post("/api/wallets/accounts", json={"name": "BCA", "account_type": "bank", "initial_balance": 1_000_000})
    client.post("/api/wallets/accounts", json={"name": "SeaBank", "account_type": "bank", "initial_balance": 500_000})
    client.post("/api/wallets/accounts", json={"name": "Mandiri", "account_type": "bank", "initial_balance": 200_000})
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured: dict = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return _gemini_payload(extracted)

    monkeypatch.setattr(receipt_scanner, "_call_gemini_vision_api", fake_call)
    resp = client.post(
        "/api/transactions/parse-screenshot",
        files={"file": ("struk.png", b"\x89PNG\r\n\x1a\nfakeimage", "image/png")},
        data={"reference_date": "2026-11-20"},
    )
    return resp, captured


def test_parse_screenshot_unconfigured_is_friendly_not_error(client: TestClient) -> None:
    resp = client.post(
        "/api/transactions/parse-screenshot",
        files={"file": ("struk.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["configured"] is False
    assert "GEMINI_API_KEY" in body["message"]


def test_parse_screenshot_expense_matches_account_and_category(client: TestClient, monkeypatch) -> None:
    cats = client.get("/api/meta").json().get("categories") or []
    cat_name = cats[0]["name"] if cats else "Makan"
    resp, captured = _setup_wallets_and_post(
        client,
        monkeypatch,
        {
            "type": "expense",
            "amount": 45500.50,
            "admin_fee": 0,
            "date": "2026-11-18",
            "account_name": "m-BCA",
            "category_name": cat_name,
            "description": "Kopi Fore",
            "notes": "2x Aren Latte",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True
    assert data["type"] == "expense"
    assert data["amount"] == 45500.5
    assert data["date"] == "2026-11-18"
    assert data["date_detected"] is True
    assert data["account_name"] == "BCA"
    assert data["account_id"] is not None
    assert data["category_id"] is not None
    assert data["description"] == "Kopi Fore"
    assert "BCA" in captured["prompt"] and "SeaBank" in captured["prompt"]
    assert "\u2014" not in data["summary_text"] and "\u2013" not in data["summary_text"]


def test_parse_screenshot_income(client: TestClient, monkeypatch) -> None:
    resp, _ = _setup_wallets_and_post(
        client,
        monkeypatch,
        {
            "type": "income",
            "amount": "3.000.000,00",
            "date": "2026-11-25",
            "account_name": "Mandiri",
            "category_name": "Gaji",
            "description": "Gaji bulanan",
        },
    )
    data = resp.json()
    assert data["ok"] is True
    assert data["type"] == "income"
    assert data["amount"] == 3_000_000
    assert data["account_name"] == "Mandiri"
    assert data["income_source"]


def test_parse_screenshot_transfer_with_admin_fee(client: TestClient, monkeypatch) -> None:
    resp, _ = _setup_wallets_and_post(
        client,
        monkeypatch,
        {
            "type": "transfer",
            "amount": 250000,
            "admin_fee": 2500,
            "date": "2026-11-19",
            "account_name": "SeaBank",
            "target_account_name": "Bank Mandiri",
            "description": "Transfer SeaBank ke Mandiri",
        },
    )
    data = resp.json()
    assert data["ok"] is True
    assert data["type"] == "transfer"
    assert data["amount"] == 250000
    assert data["admin_fee"] == 2500
    assert data["from_account_id"] is not None and data["to_account_id"] is not None
    assert data["from_account_id"] != data["to_account_id"]
    assert data["from_account_name"] if "from_account_name" in data else True


def test_parse_screenshot_date_fallback_to_reference(client: TestClient, monkeypatch) -> None:
    resp, _ = _setup_wallets_and_post(
        client,
        monkeypatch,
        {"type": "expense", "amount": 12000, "description": "Parkir"},
    )
    data = resp.json()
    assert data["date"] == "2026-11-20"
    assert data["date_detected"] is False
    assert any("tanggal" in w.lower() for w in data["warnings"])


def test_parse_screenshot_rejects_bad_mime(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    resp = client.post(
        "/api/transactions/parse-screenshot",
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert resp.status_code in (400, 422)


# ---------------------------------------------------------------------------
# 3. Laporan Arus Kas, Komposisi Aset, Financial Goals
# ---------------------------------------------------------------------------


def test_cash_flow_report_three_buckets_and_surplus() -> None:
    report = compute_cash_flow_report(
        monthly_income=10_000_000,
        monthly_debt_payment=2_000_000,
        explicit_monthly_saving=1_500_000,
        effective_monthly_saving=1_500_000,
        monthly_living_expense=4_000_000,
    )
    assert report["total_inflow"] == 10_000_000
    assert report["debt_obligations"] == 2_000_000
    assert report["future_savings"] == 1_500_000
    assert report["living_expenses"] == 4_000_000
    assert report["net_surplus"] == 2_500_000
    assert report["debt_pct"] == 20.0
    assert report["future_pct"] == 15.0
    assert report["living_pct"] == 40.0
    assert report["status_tone"] == "green"
    keys = [seg["key"] for seg in report["flow_segments"]]
    assert keys == ["debt", "future", "living", "surplus"]
    assert round(sum(seg["bar_pct"] for seg in report["flow_segments"]), 0) == 100.0


def test_cash_flow_report_deficit_has_no_surplus_segment() -> None:
    report = compute_cash_flow_report(
        monthly_income=3_000_000,
        monthly_debt_payment=1_000_000,
        explicit_monthly_saving=500_000,
        effective_monthly_saving=500_000,
        monthly_living_expense=2_500_000,
    )
    assert report["net_surplus"] == -1_000_000
    assert report["status_tone"] == "red"
    assert report["deficit_pct"] > 0
    assert "surplus" not in [seg["key"] for seg in report["flow_segments"]]


def test_cash_flow_report_cent_precision() -> None:
    report = compute_cash_flow_report(
        monthly_income=1000.10,
        monthly_debt_payment=0.10,
        explicit_monthly_saving=0.20,
        effective_monthly_saving=0.20,
        monthly_living_expense=0.30,
    )
    assert report["net_surplus"] == 999.5


def test_asset_composition_donut_and_productive_insight() -> None:
    comp = compute_asset_composition(
        cash_assets=4_000_000,
        investment_assets=4_000_000,
        fixed_assets=2_000_000,
        total_liabilities=3_000_000,
    )
    assert comp["cash_pct"] == 40.0
    assert comp["investment_pct"] == 40.0
    assert comp["fixed_pct"] == 20.0
    assert comp["productive_ratio_pct"] == 40.0
    assert comp["total_assets"] == 10_000_000
    assert comp["net_worth"] == 7_000_000
    assert comp["assets_bar_pct"] == 100.0
    assert comp["liabilities_bar_pct"] == 30.0
    assert comp["insight_tone"] == "green"
    assert "40" in comp["insight"]
    assert len(comp["segments"]) == 3


def test_asset_composition_all_cash_gives_yellow_insight_and_empty_is_neutral() -> None:
    cash_only = compute_asset_composition(
        cash_assets=5_000_000, investment_assets=0, fixed_assets=0, total_liabilities=0
    )
    assert cash_only["investment_pct"] == 0.0
    assert cash_only["insight_tone"] == "yellow"
    empty = compute_asset_composition(cash_assets=0, investment_assets=0, fixed_assets=0, total_liabilities=0)
    assert empty["insight_tone"] == "neutral"


def test_financial_goal_eta_custom_surplus_and_completed() -> None:
    from models.domain import FinancialGoal

    goals = [
        FinancialGoal(
            id=1, name="Dana Darurat", category="Dana Darurat", target_amount=12_000_000,
            current_amount=6_000_000, monthly_contribution=1_000_000, target_date=None, notes="",
        ),
        FinancialGoal(
            id=2, name="Liburan", category="Liburan", target_amount=5_000_000,
            current_amount=1_000_000, monthly_contribution=0, target_date=None, notes="",
        ),
        FinancialGoal(
            id=3, name="Selesai", category="Lainnya", target_amount=1_000_000,
            current_amount=1_000_000, monthly_contribution=0, target_date=None, notes="",
        ),
        FinancialGoal(
            id=4, name="Tanpa Setoran", category="Lainnya", target_amount=1_000_000,
            current_amount=0, monthly_contribution=0, target_date=None, notes="",
        ),
    ]
    out = evaluate_financial_goals(goals, avg_monthly_savings=2_000_000, reference_date=date(2026, 11, 10))
    by_id = {g["id"]: g for g in out}
    assert by_id[1]["rate_source"] == "custom"
    assert by_id[1]["estimated_months"] == 6
    assert by_id[1]["estimated_completion_label"] == "Mei 2027"
    assert by_id[1]["progress_pct"] == 50.0
    assert by_id[2]["rate_source"] == "surplus"
    assert by_id[2]["estimated_months"] == 2
    assert by_id[3]["is_completed"] is True
    assert by_id[3]["estimated_completion_label"] == "Sudah Tercapai"

    none_out = evaluate_financial_goals(goals[-1:], avg_monthly_savings=0, reference_date=date(2026, 11, 10))
    assert none_out[0]["rate_source"] == "none"
    assert none_out[0]["estimated_months"] is None


def test_financial_goals_crud_and_overview_payload(client: TestClient) -> None:
    created = client.post(
        "/api/wealth/goals",
        json={
            "name": "Dana Darurat 6x",
            "category": "Dana Darurat",
            "target_amount": "30.000.000",
            "current_amount": "5.000.000,50",
            "monthly_contribution": "2.500.000",
        },
    )
    assert created.status_code == 200, created.text
    goal = created.json()["goal"]
    assert goal["current_amount"] == 5_000_000.5
    gid = goal["id"]

    overview = client.get("/api/wealth/overview").json()
    goals = overview["goals"]
    assert len(goals) == 1
    assert goals[0]["id"] == gid
    assert goals[0]["effective_monthly_rate"] == 2_500_000
    assert goals[0]["estimated_months"] == 10
    assert goals[0]["estimated_completion_label"]
    assert overview["cash_flow"]["status_label"]
    assert overview["asset_composition"]["segments"]

    updated = client.put(
        f"/api/wealth/goals/{gid}",
        json={"name": "Dana Darurat 6x", "category": "Dana Darurat", "target_amount": 30_000_000, "current_amount": 30_000_000},
    )
    assert updated.status_code == 200
    assert client.get("/api/wealth/overview").json()["goals"][0]["is_completed"] is True

    deleted = client.delete(f"/api/wealth/goals/{gid}")
    assert deleted.status_code == 200
    assert client.get("/api/wealth/overview").json()["goals"] == []


def test_financial_goal_rejects_zero_target(client: TestClient) -> None:
    resp = client.post(
        "/api/wealth/goals",
        json={"name": "Salah", "category": "Lainnya", "target_amount": 0},
    )
    assert resp.status_code in (400, 422)


def test_multilayer_snapshots_expose_assets_liabilities_growth(client: TestClient) -> None:
    for month, cash in ((9, 1_000_000), (10, 2_000_000)):
        r = client.post(
            "/api/wealth/snapshots",
            json={
                "year": 2026, "month": month, "cash_assets": cash, "investment_assets": 500_000,
                "fixed_assets": 0, "short_term_liabilities": 100_000, "long_term_liabilities": 0,
            },
        )
        assert r.status_code == 200, r.text
    snaps = client.get("/api/wealth/overview").json()["snapshots"]
    assert len(snaps) >= 2
    last = snaps[-1]
    for key in ("total_assets", "total_liabilities", "net_worth", "mom_growth_formatted", "label"):
        assert key in last
    assert last["mom_growth_pct"] is not None
