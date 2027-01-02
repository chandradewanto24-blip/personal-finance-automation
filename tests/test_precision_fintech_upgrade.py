"""Pengujian komprehensif Fase 2-6: WIB timezone, Cutoff, Pos Terkunci, AI Scanner, Split Bill, Utang/Piutang, Mode Kekayaan, Sheets 10-Tab & Excel."""

from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
from fastapi.testclient import TestClient

import services.google_sheets_sync as gsync
import utils.date_utils as date_utils
from config.settings import DEFAULT_GEMINI_MODEL, GEMINI_FALLBACK_MODELS
from models.domain import Account, Category
from services import receipt_scanner
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "precision_fintech.db"
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with TestClient(create_app()) as tc:
        yield tc


# ---------------------------------------------------------------------------
# 1. Timezone WIB 00:05 WIB (17:05 UTC hari sebelumnya)
# ---------------------------------------------------------------------------


def test_wib_timezone_midnight_rollover_boundary(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pukul 17:05 UTC pada 10 Nov = pukul 00:05 WIB pada 11 Nov -> backend harus membaca 2026-11-11."""
    utc_1705 = datetime(2026, 11, 10, 17, 5, 0, tzinfo=timezone.utc)

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return utc_1705.astimezone(tz) if tz else utc_1705.replace(tzinfo=None)

    monkeypatch.setattr(date_utils, "datetime", FakeDatetime)
    assert date_utils.get_today_wib() == date(2026, 11, 11)

    meta = client.get("/api/meta").json()
    assert meta["today"] == "2026-11-11"
    dash = client.get("/api/dashboard?year=2026&month=11").json()
    assert dash["reference_date"] == "2026-11-11"


# ---------------------------------------------------------------------------
# 2. Cutoff effective_start_date bebas rollover semu & status kalender
# ---------------------------------------------------------------------------


def test_effective_start_date_eliminates_phantom_rollover_and_marks_calendar(client: TestClient) -> None:
    """Cutoff tanggal mulai mengecualikan hari sebelumnya dari rollover, burn rate, dan kalender."""
    save_res = client.put(
        "/api/settings/periods/2026/11",
        json={
            "monthly_budget": 2_000_000,
            "default_daily_budget": 100_000,
            "effective_start_date": "2026-11-11",
            "update_effective_start_date": True,
        },
    )
    assert save_res.status_code == 200, save_res.text

    # Cek tanggal 12 Nov: hari aktif dimulai 11 Nov, jadi HANYA 11 Nov (+100rb) yang memberi rollover
    # Bukan 10 hari x 100rb = 1jt rollover semu!
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-12").json()
    assert dash["monthly_summary"]["effective_start_date"] == "2026-11-11"
    assert dash["monthly_summary"]["active_days_in_month"] == 20
    assert dash["hero"]["daily_base_budget"] == 100_000
    assert dash["hero"]["usable_opening_rollover"] == 100_000
    assert dash["hero"]["effective_available_today"] == 200_000
    assert dash["projection"]["burn_rate_daily"] == 0

    cal = client.get("/api/calendar?year=2026&month=11&as_of_date=2026-11-12").json()
    cells = [c for week in cal["weeks"] for c in week if c is not None]
    nov1 = next(c for c in cells if c["day"] == 1)
    nov10 = next(c for c in cells if c["day"] == 10)
    nov11 = next(c for c in cells if c["day"] == 11)
    assert nov1["status_code"] == "cutoff"
    assert nov10["status_code"] == "cutoff"
    assert nov11["status_code"] != "cutoff"


# ---------------------------------------------------------------------------
# 3. Pos Terkunci vs Budget Operasional Harian & Saldo Rekening M-Banking
# ---------------------------------------------------------------------------


def test_locked_pocket_deducts_wallet_and_pocket_without_touching_daily_budget(client: TestClient) -> None:
    """Transaksi dari Pos Terkunci memotong dompet & sisa pos, namun jatah budget harian tetap utuh Rp0."""
    client.put(
        "/api/settings/periods/2026/11",
        json={
            "monthly_budget": 3_000_000,
            "default_daily_budget": 100_000,
            "effective_start_date": "2026-11-05",
        },
    )
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 5_000_000},
    ).json()["account"]

    kos = client.post(
        "/api/locked-pockets",
        json={
            "name": "Kos Bulanan",
            "pocket_type": "routine_obligation",
            "allocated_amount": 1_500_000,
            "account_id": bca["id"],
            "notes": "Bayar tiap tgl 5",
        },
    ).json()["item"]
    buf = client.post(
        "/api/locked-pockets",
        json={
            "name": "Dana Buffer",
            "pocket_type": "savings_buffer",
            "allocated_amount": 1_000_000,
            "account_id": bca["id"],
        },
    ).json()["item"]
    assert kos["remaining_amount"] == 1_500_000
    assert buf["remaining_amount"] == 1_000_000

    # Saldo rekening BCA tidak berubah hanya karena Pos Terkunci dibuat
    wallets_before = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-05").json()
    bca_before = next(a for a in wallets_before["accounts"] if a["id"] == bca["id"])
    assert bca_before["current_balance"] == 5_000_000
    assert wallets_before["ledger_summary"]["locked_savings_buffer_total"] == 1_000_000
    assert wallets_before["ledger_summary"]["locked_pocket_total"] == 2_500_000

    # Catat bayar kos 1.5jt menggunakan Pos Terkunci
    cats = client.get("/api/meta").json()["categories"]
    tx_res = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-05",
            "amount": 1_500_000,
            "category_id": cats[0]["id"],
            "account_id": bca["id"],
            "locked_pocket_id": kos["id"],
            "description": "Bayar Kos November",
        },
    )
    assert tx_res.status_code == 200, tx_res.text

    # Dompet BCA berkurang jadi 3.5jt, sisa pos Kos = 0, namun budget operasional tetap Rp0
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-05").json()
    assert dash["hero"]["actual_today"] == 0
    assert dash["hero"]["remaining_today"] == 100_000
    assert dash["monthly_summary"]["core_budget_expense"] == 0
    assert dash["monthly_summary"]["locked_pocket_expense"] == 1_500_000

    bca_after = next(a for a in dash["ledger_summary"]["accounts"] if a["id"] == bca["id"])
    assert bca_after["current_balance"] == 3_500_000
    kos_after = next(p for p in dash["locked_pockets"] if p["id"] == kos["id"])
    assert kos_after["remaining_amount"] == 0


# ---------------------------------------------------------------------------
# 4. Mock AI Scan Struk (Default Model, Retry 503, Fallback 404/429, Temperature=0)
# ---------------------------------------------------------------------------


def test_gemini_scanner_defaults_retry_fallback_and_prompt_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Uji model default gemini-3.5-flash-lite, temperature=0, retry 503, fallback 404/429, dan prompt."""
    assert DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert len(GEMINI_FALLBACK_MODELS) >= 2

    accounts = [
        Account(id=1, name="Bank BCA", account_type="bank"),
        Account(id=2, name="GoPay", account_type="ewallet"),
    ]
    categories = [
        Category(id=1, name="Makanan & Minuman"),
        Category(id=2, name="Transportasi"),
    ]
    recent_txs = [
        {"description": f"Kopi Kenangan #{i}", "category_name": "Makanan & Minuman", "account_name": "GoPay"}
        for i in range(18)
    ]

    # Uji 1: Retry 503 eksponensial lalu sukses
    calls_503: list[dict[str, Any]] = []
    sleep_delays: list[float] = []

    class FakeResp:
        def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    def mock_post_503(url: str, *, headers=None, json: dict[str, Any] = None, timeout: float = 30.0):
        calls_503.append({"url": url, "json": json})
        if len(calls_503) <= 2:
            return FakeResp(503, {"error": {"message": "Service temporarily unavailable"}})
        return FakeResp(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"type":"expense","amount":50000,"date":"2026-11-10","account_name":"Bank BCA","target_account_name":"GoPay","admin_fee":"GRATIS","description":"Top up GoPay","category_guess":"Makanan & Minuman","notes":""}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", mock_post_503)
    res = receipt_scanner.scan_receipt_with_gemini(
        b"\x89PNG\r\n\x1a\n" + b"0" * 32,
        mime_type="image/png",
        accounts=accounts,
        categories=categories,
        recent_transactions=recent_txs,
        api_key="test-key-abc",
        sleep_fn=sleep_delays.append,
        reference_date=date(2026, 11, 10),
    )
    assert len(calls_503) == 3
    assert len(sleep_delays) == 2 and sleep_delays[1] > sleep_delays[0]
    sent_body = calls_503[0]["json"]
    assert sent_body["generationConfig"]["temperature"] == 0
    prompt_text = sent_body["contents"][0]["parts"][0]["text"]
    assert "notifikasi HP" in prompt_text
    assert "GRATIS" in prompt_text
    assert "Kopi Kenangan #0 -> Makanan & Minuman | GoPay" in prompt_text
    assert res["type"] == "transfer"  # Dual match BCA -> GoPay otomatis jadi transfer!
    assert res["admin_fee"] == 0
    assert res["from_account_id"] == 1
    assert res["to_account_id"] == 2

    # Uji 2: Fallback model berurutan saat menerima 404 lalu 429
    hit_urls: list[str] = []

    def mock_post_fallback(url: str, *, headers=None, json=None, timeout=30.0):
        hit_urls.append(url)
        if len(hit_urls) == 1:
            return FakeResp(404, {"error": {"message": "Model not found"}})
        if len(hit_urls) == 2:
            return FakeResp(429, {"error": {"message": "Quota exceeded"}})
        return FakeResp(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"type":"expense","amount":"75.500,25","date":"2026-11-10","account_name":"Bank BCA","admin_fee":"Rp0","description":"Makan Ramen","category_guess":"Makanan & Minuman"}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", mock_post_fallback)
    res2 = receipt_scanner.scan_receipt_with_gemini(
        b"\xff\xd8\xff\xe0" + b"0" * 32,
        mime_type="image/jpeg",
        accounts=accounts,
        categories=categories,
        api_key="test-key-abc",
        sleep_fn=lambda _s: None,
        reference_date=date(2026, 11, 10),
    )
    fallbacks = [m for m in GEMINI_FALLBACK_MODELS if m != DEFAULT_GEMINI_MODEL]
    assert len(hit_urls) == 3
    assert DEFAULT_GEMINI_MODEL in hit_urls[0]
    assert fallbacks[0] in hit_urls[1]
    assert fallbacks[1] in hit_urls[2]
    assert res2["model_used"] == fallbacks[1]
    assert res2["amount"] == 75500.25


# ---------------------------------------------------------------------------
# 5. Split Bill Ala GoPay + 6. Buku Utang & Piutang Pelunasan Sebagian/Penuh
# ---------------------------------------------------------------------------


def test_split_bill_ocr_exact_cent_distribution_self_vs_other_and_partial_payments(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uji OCR item, pembulatan pajak/diskon persis grand total, akuntansi Saya vs Orang Lain, dan cicilan."""
    client.put(
        "/api/settings/periods/2026/11",
        json={"monthly_budget": 3_000_000, "default_daily_budget": 200_000},
    )
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000},
    ).json()["account"]
    seabank = client.post(
        "/api/wallets/accounts",
        json={"name": "SeaBank", "account_type": "bank", "initial_balance": 100_000},
    ).json()["account"]

    # Mock Gemini Split Bill OCR endpoint
    class FakeResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "merchant": "RamenYA Grand Indonesia",
                                            "transaction_date": "2026-11-12",
                                            "category_guess": "Makanan & Minuman",
                                            "items": [
                                                {"item_name": "Legendary Chicken Ramen", "qty": 1, "unit_price": 45000, "subtotal": 45000},
                                                {"item_name": "Dry Ramen Spicy", "qty": 1, "unit_price": 50000, "subtotal": 50000},
                                                {"item_name": "Gyoza Sharing", "qty": 1, "unit_price": 30000, "subtotal": 30000},
                                            ],
                                            "tax_amount": 12500.33,
                                            "service_amount": 6250.17,
                                            "fee_amount": 0,
                                            "discount_amount": 10000.00,
                                            "grand_total": 133750.50,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-sb")
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: FakeResp())

    ocr_res = client.post(
        "/api/split-bills/parse-receipt",
        files={"file": ("struk.jpg", b"\xff\xd8\xff\xe0" + b"0" * 64, "image/jpeg")},
        data={"reference_date": "2026-11-12"},
    )
    assert ocr_res.status_code == 200, ocr_res.text
    parsed = ocr_res.json()
    assert parsed["merchant"] == "RamenYA Grand Indonesia"
    assert len(parsed["items"]) == 3
    assert parsed["grand_total"] == 133750.50

    # Hitung Split Bill: Gyoza dibagi 3 (Saya, Budi, Citra) -> verifikasi sum == grand_total tepat 2 desimal!
    sb_items = [
        {"item_name": "Legendary Chicken Ramen", "qty": 1, "unit_price": 45000, "assignments": [{"participant": "Saya", "qty": 1}]},
        {"item_name": "Dry Ramen Spicy", "qty": 1, "unit_price": 50000, "assignments": [{"participant": "Budi", "qty": 1}]},
        {"item_name": "Gyoza Sharing", "qty": 1, "unit_price": 30000, "assignments": [{"participant": "Saya", "qty": 1}, {"participant": "Budi", "qty": 1}, {"participant": "Citra", "qty": 1}]},
    ]
    calc = client.post(
        "/api/split-bills/calculate",
        json={
            "merchant": "RamenYA Grand Indonesia",
            "transaction_date": "2026-11-12",
            "participants": ["Saya", "Budi", "Citra"],
            "items": sb_items,
            "tax_amount": 12500.33,
            "service_amount": 6250.17,
            "discount_amount": 10000,
            "distribution_mode": "proportional",
            "payer_type": "self",
            "payer_name": "Saya",
            "destination_account_info": "BCA 123456",
        },
    ).json()
    sum_shares = sum(Decimal(str(s["total"])) for s in calc["shares"])
    assert sum_shares == Decimal("133750.50")
    assert "\u2014" not in calc["share_text"] and "\u2013" not in calc["share_text"]

    # Simpan Split Bill (Saya yang bayar duluan pakai Bank BCA)
    create_sb = client.post(
        "/api/split-bills",
        json={
            "transaction_date": "2026-11-12",
            "merchant": "RamenYA Grand Indonesia",
            "participants": ["Saya", "Budi", "Citra"],
            "items": sb_items,
            "payer_type": "self",
            "payer_name": "Saya",
            "account_id": bca["id"],
            "tax_amount": 12500.33,
            "service_amount": 6250.17,
            "discount_amount": 10000,
            "distribution_mode": "proportional",
            "destination_account_info": "BCA 123456",
        },
    )
    assert create_sb.status_code == 200, create_sb.text
    sb_data = create_sb.json()
    my_share = sb_data["item"]["personal_share"]
    reimbs = sb_data["reimbursements"]
    assert len(reimbs) == 2  # Piutang Budi & Piutang Citra
    assert all(r["direction"] == "receivable" for r in reimbs)

    # Dompet BCA berkurang penuh Rp133.750,50, Budget harian hanya terpotong porsi Saya!
    dash = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-12").json()
    bca_now = next(a for a in dash["ledger_summary"]["accounts"] if a["id"] == bca["id"])
    assert Decimal(str(bca_now["current_balance"])) == Decimal("1000000.00") - Decimal("133750.50")
    assert Decimal(str(dash["hero"]["actual_today"])) == Decimal(str(my_share))

    # Terima pelunasan sebagian lalu penuh dari Budi ke SeaBank -> saldo SeaBank naik, pemasukan tetap 0!
    budi_rec = next(r for r in reimbs if r["counterparty"] == "Budi")
    budi_total = Decimal(str(budi_rec["reimbursable_amount"]))
    half = (budi_total / Decimal("2")).quantize(Decimal("0.01"))
    rest = budi_total - half

    p1 = client.post(
        f"/api/reimbursements/{budi_rec['id']}/payments",
        json={"account_id": seabank["id"], "amount": float(half), "payment_date": "2026-11-13", "notes": "Cicil 1"},
    )
    assert p1.status_code == 200, p1.text
    assert p1.json()["item"]["status"] == "partial"
    assert Decimal(str(p1.json()["item"]["remaining_amount"])) == rest

    p2 = client.post(
        f"/api/reimbursements/{budi_rec['id']}/payments",
        json={"account_id": seabank["id"], "amount": float(rest), "payment_date": "2026-11-14", "notes": "Lunas"},
    )
    assert p2.status_code == 200
    assert p2.json()["item"]["status"] == "settled"
    assert len(p2.json()["item"]["payments"]) == 2

    wallets_after = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-14").json()
    sb_now = next(a for a in wallets_after["accounts"] if a["id"] == seabank["id"])
    assert Decimal(str(sb_now["current_balance"])) == Decimal("100000.00") + budi_total
    assert wallets_after["incomes_total"] == 0  # Pelunasan piutang tidak merusak pemasukan gaji!

    # Split Bill kedua: Orang Lain (Citra) yang bayar duluan -> membuat Utang ke Citra, dompet BCA belum turun
    other_sb = client.post(
        "/api/split-bills",
        json={
            "transaction_date": "2026-11-14",
            "merchant": "Kopi Kenangan",
            "participants": ["Saya", "Citra"],
            "items": [
                {"item_name": "Kopi Mantan", "qty": 1, "unit_price": 24000, "assignments": [{"participant": "Saya", "qty": 1}]},
                {"item_name": "Matcha Latte", "qty": 1, "unit_price": 28000, "assignments": [{"participant": "Citra", "qty": 1}]},
            ],
            "payer_type": "other",
            "payer_name": "Citra",
        },
    ).json()
    payables = other_sb["reimbursements"]
    assert len(payables) == 1
    assert payables[0]["direction"] == "payable"
    assert payables[0]["counterparty"] == "Citra"
    assert payables[0]["reimbursable_amount"] == 24_000


# ---------------------------------------------------------------------------
# 7. Mode Kekayaan + Custom Category + Topup/Withdraw/Revalue + Goal + Sheets + Excel
# ---------------------------------------------------------------------------


def test_wealth_custom_categories_movements_goals_toggles_sheets_and_excel(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uji end-to-end Kekayaan Pro + 10-tab Google Sheets sync + 10-sheet Excel dengan presisi sen."""
    bca = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": "2000000.50"},
    ).json()["account"]

    # Custom kategori dengan grup induk wajib
    cat_inv = client.post(
        "/api/wealth/categories",
        json={"entity_type": "asset", "name": "SBN Ritel", "parent_group": "investment"},
    )
    assert cat_inv.status_code == 201, cat_inv.text
    cat_goal = client.post(
        "/api/wealth/categories",
        json={"entity_type": "goal", "name": "Dana Pendidikan", "parent_group": "goal"},
    )
    assert cat_goal.status_code == 201, cat_goal.text

    # Tambah aset lalu Top-Up dari BCA, Tarik kembali ke BCA, dan Update Nilai Pasar
    asset = client.post(
        "/api/wealth/assets",
        json={
            "asset_group": "investment",
            "category": "SBN Ritel",
            "name": "ORI025",
            "current_value": "745142.89",
            "acquisition_value": "700000.00",
            "updated_date": "2026-11-10",
        },
    ).json()["asset"]

    topup = client.post(
        f"/api/wealth/assets/{asset['id']}/topup",
        json={"amount": "254857.11", "movement_date": "2026-11-11", "account_id": bca["id"], "notes": "Nambah unit"},
    )
    assert topup.status_code == 201, topup.text
    assert topup.json()["asset"]["current_value"] == 1_000_000

    withdraw = client.post(
        f"/api/wealth/assets/{asset['id']}/withdraw",
        json={"amount": "100000", "movement_date": "2026-11-11", "account_id": bca["id"], "notes": "Tarik sebagian"},
    )
    assert withdraw.status_code == 201, withdraw.text
    assert withdraw.json()["asset"]["current_value"] == 900_000

    reval = client.post(
        f"/api/wealth/assets/{asset['id']}/revalue",
        json={"new_value": "1150000.25", "movement_date": "2026-11-12", "notes": "Kenaikan harga pasar"},
    )
    assert reval.status_code == 201
    assert reval.json()["asset"]["current_value"] == 1150000.25

    # Buat Target Finansial & + Tambah Dana dari BCA
    goal = client.post(
        "/api/wealth/goals",
        json={
            "name": "Kuliah S2",
            "category": "Dana Pendidikan",
            "target_amount": 5_000_000,
            "current_amount": 100_000,
            "linked_asset_id": asset["id"],
            "linked_account_id": bca["id"],
        },
    ).json()["goal"]

    mandiri = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank Mandiri", "account_type": "bank", "initial_balance": "1000000.00"},
    ).json()["account"]
    bad_same_acc = client.post(
        f"/api/wealth/goals/{goal['id']}/contribute",
        json={"amount": "250000.50", "contribution_date": "2026-11-12", "account_id": bca["id"], "notes": "Ditolak"},
    )
    assert bad_same_acc.status_code == 422

    contrib = client.post(
        f"/api/wealth/goals/{goal['id']}/contribute",
        json={"amount": "250000.50", "contribution_date": "2026-11-12", "account_id": mandiri["id"], "notes": "Setoran awal"},
    )
    assert contrib.status_code == 201, contrib.text
    assert contrib.json()["goal"]["current_amount"] == 350000.50

    # Tambah piutang & utang lalu uji toggle integrasi Wealth
    client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-11-10",
            "counterparty": "Dina",
            "total_amount": 300_000,
            "personal_share": 0,
        },
    )
    client.post(
        "/api/reimbursements",
        json={
            "direction": "payable",
            "transaction_date": "2026-11-10",
            "counterparty": "Rafi",
            "total_amount": 100_000,
            "personal_share": 0,
            "reimbursable_amount": 100_000,
        },
    )

    ov_on = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    assert len(ov_on["checkup"]["ratios"]) == 6
    assert ov_on["net_worth"]["included_receivables"] == 300_000
    assert ov_on["net_worth"]["included_payables"] == 100_000

    client.put("/api/wealth/settings", json={"include_receivables": False, "include_payables": False})
    ov_off = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15").json()
    assert ov_off["net_worth"]["included_receivables"] == 0
    assert ov_off["net_worth"]["included_payables"] == 0
    assert ov_off["net_worth"]["net_worth"] == pytest.approx(ov_on["net_worth"]["net_worth"] - 200_000, abs=0.02)

    snap = client.post("/api/wealth/snapshots/capture", json={"year": 2026, "month": 11, "snapshot_date": "2026-11-15"})
    assert snap.status_code == 200

    # Uji 10-sheet Excel export menjaga presisi sen & sheet baru
    xlsx_res = client.get("/api/settings/export/excel?scope=active&year=2026&month=11&as_of_date=2026-11-15")
    assert xlsx_res.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
    assert "Pos Terkunci" in wb.sheetnames
    assert "Utang & Piutang" in wb.sheetnames
    assert "Split Bill" in wb.sheetnames
    assert "Kekayaan" in wb.sheetnames
    assert len(wb.sheetnames) == 10

    # Uji 10-tab Google Sheets roundtrip
    fake_ss = FakeSpreadsheet()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "fake-spreadsheet-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda *_args, **_kw: fake_ss)

    push_res = client.post("/api/sync/now", json={"direction": "push", "as_of_date": "2026-11-15"})
    assert push_res.status_code == 200, push_res.text
    for required_tab in ("Pos_Terkunci", "Utang_Piutang", "Split_Bill", "Kekayaan_NetWorth"):
        assert required_tab in fake_ss.worksheets_map
