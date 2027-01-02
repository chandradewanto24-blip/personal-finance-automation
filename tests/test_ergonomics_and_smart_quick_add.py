"""Pengujian PR #24: ergonomi Ringkasan/Kalender/Grafik, Smart Parser bebas urutan, rekomendasi kategori, dan auto-learning."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.budget_service import BudgetControlService
from services.smart_parser import parse_quick_input
from web.main import create_app

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "web" / "static"
TOKENS_CSS = STATIC_DIR / "css" / "tokens.css"
COMPONENTS_CSS = STATIC_DIR / "css" / "components.css"
DASHBOARD_JS = STATIC_DIR / "js" / "views" / "dashboard.js"
CHARTS_JS = STATIC_DIR / "js" / "charts.js"
CALENDAR_JS = STATIC_DIR / "js" / "views" / "calendar.js"
QUICK_ADD_JS = STATIC_DIR / "js" / "components" / "quickAddModal.js"

FORBIDDEN_UI_JARGON = re.compile(
    r"\b("
    r"EWMA|SPC|IQR|Z-score|Pareto|Poka-Yoke|Outlier|"
    r"Saving Rate|Burn-Up|Smoothing|Rollover|Realisasi|Alokasi|"
    r"Cutoff|Tutup Bulan|Cek Saldo|Budget Khusus|Di luar jatah harian|"
    r"Pos Terkunci|Weekday vs Weekend|Financial Checkup"
    r")\b",
    re.IGNORECASE,
)

ALLOWED_IDENTIFIERS = re.compile(
    r"cutoff|is_before_cutoff|is_after_cutoff|rollover|closing_rollover|opening_rollover|"
    r"usable_opening_rollover|weekday_weekend|is_over_allocated|allocation|checkup",
    re.IGNORECASE,
)


def _seed_accounts(service: BudgetControlService):
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    gopay = service.create_account(name="GoPay", account_type="ewallet", initial_balance=500_000)
    cash = service.create_account(name="Cash", account_type="cash", initial_balance=300_000)
    return bca, gopay, cash


@pytest.fixture()
def web_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "pr24_ergonomics_smart_qa.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client, db_file


def test_smart_parser_flexible_transfers_and_free_order_slots(
    service: BudgetControlService,
) -> None:
    bca, gopay, cash = _seed_accounts(service)
    cats = service.list_categories(active_only=True)
    accs = service.list_accounts(active_only=True)
    ref = date(2026, 12, 15)

    transfer_cases = [
        ("topup gopay dari bca 100rb", bca.id, gopay.id, 100_000),
        ("aku topup gopay dari bca 100rb", bca.id, gopay.id, 100_000),
        ("100rb isi saldo gopay dari bca", bca.id, gopay.id, 100_000),
        ("tarik tunai bca 200rb", bca.id, cash.id, 200_000),
        ("ambil cash dari bca 200rb", bca.id, cash.id, 200_000),
        ("bca ke gopay 100rb", bca.id, gopay.id, 100_000),
        ("gopay dari bca 100rb", bca.id, gopay.id, 100_000),
    ]
    for raw_text, expected_from, expected_to, expected_amt in transfer_cases:
        parsed = parse_quick_input(raw_text, categories=cats, accounts=accs, reference_date=ref)
        assert parsed.kind == "transfer", f"{raw_text} -> {parsed.kind}"
        assert parsed.from_account_id == expected_from, f"{raw_text} from={parsed.from_account_name}"
        assert parsed.to_account_id == expected_to, f"{raw_text} to={parsed.to_account_name}"
        assert parsed.amount == expected_amt, f"{raw_text} amt={parsed.amount}"
        assert parsed.is_ready is True

    p_free_order = parse_quick_input(
        "pake bca 35rb makan siang", categories=cats, accounts=accs, reference_date=ref
    )
    assert p_free_order.kind == "expense"
    assert p_free_order.amount == 35_000
    assert p_free_order.account_id == bca.id
    assert p_free_order.description == "Makan siang"
    assert "pake" not in p_free_order.description.lower()

    p_rel_days = parse_quick_input(
        "2 hari lalu beli kopi 25k gopay", categories=cats, accounts=accs, reference_date=ref
    )
    assert p_rel_days.kind == "expense"
    assert p_rel_days.entry_date == ref - timedelta(days=2)
    assert p_rel_days.amount == 25_000
    assert p_rel_days.account_id == gopay.id
    assert "pake" not in p_rel_days.description.lower()
    assert "hari lalu" not in p_rel_days.description.lower()

    p_lusa = parse_quick_input("lusa lalu parkir 5rb cash", categories=cats, accounts=accs, reference_date=ref)
    assert p_lusa.entry_date == ref - timedelta(days=2)
    assert p_lusa.amount == 5_000
    assert p_lusa.account_id == cash.id

    p_tgl = parse_quick_input("tgl 10 bakso 20rb", categories=cats, accounts=accs, reference_date=ref)
    assert p_tgl.entry_date == date(2026, 12, 10)
    assert p_tgl.amount == 20_000


def test_four_layer_category_engine_custom_categories_and_history_signals(
    service: BudgetControlService,
) -> None:
    bca, _, _ = _seed_accounts(service)
    nongkrong = service.create_category("Nongkrong", budget_scope="daily")
    date_cat = service.create_category("Date", budget_scope="daily")
    cats = service.list_categories(active_only=True)
    accs = service.list_accounts(active_only=True)
    ref = date(2026, 12, 15)

    p_ngopi = parse_quick_input(
        "ngopi bareng temen 45rb bca", categories=cats, accounts=accs, reference_date=ref
    )
    assert p_ngopi.kind == "expense"
    assert p_ngopi.category_name == "Nongkrong"
    assert p_ngopi.category_id == nongkrong.id
    assert 1 <= len(p_ngopi.category_suggestions) <= 3
    assert p_ngopi.category_suggestions[0]["category_id"] == nongkrong.id

    p_date = parse_quick_input(
        "kencan malam 150rb", categories=cats, accounts=accs, reference_date=ref
    )
    assert p_date.kind == "expense"
    assert p_date.category_name == "Date"
    assert p_date.category_id == date_cat.id
    assert 1 <= len(p_date.category_suggestions) <= 3

    # History signals: "matcha" dicatat 2x ke Nongkrong -> parse berikutnya otomatis memilih Nongkrong
    for day_i in (11, 12):
        service.record_expense(
            transaction_date=date(2026, 12, day_i),
            amount=35_000,
            category_id=int(nongkrong.id),  # type: ignore[arg-type]
            description="Matcha Latte",
            account_id=bca.id,
        )
    history_signals = service.get_category_history_signals()
    assert history_signals["matcha"][int(nongkrong.id)] == 2  # type: ignore[arg-type]

    p_matcha = parse_quick_input(
        "matcha 35rb",
        categories=cats,
        accounts=accs,
        reference_date=ref,
        history_signals=history_signals,
    )
    assert p_matcha.category_name == "Nongkrong"
    assert p_matcha.category_suggestions[0]["reason"] == "Dari riwayatmu"

    # Kamus keyword pribadi (Lapis 1) tetap mengalahkan riwayat (Lapis 2)
    service.save_category_keyword("matcha", int(date_cat.id))  # type: ignore[arg-type]
    p_override = parse_quick_input(
        "matcha 35rb",
        categories=cats,
        accounts=accs,
        reference_date=ref,
        custom_keywords=service.list_category_keywords(),
        history_signals=history_signals,
    )
    assert p_override.category_name == "Date"
    assert p_override.category_suggestions[0]["reason"] == "Cocok kamus pribadi"


def test_auto_learning_end_to_end_and_calendar_scope_summary(
    web_client: tuple[TestClient, Path],
) -> None:
    tc, _ = web_client
    bca = tc.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 2_000_000},
    ).json()["account"]
    cats = tc.get("/api/settings").json()["categories"]
    makan = next(c for c in cats if c["name"] == "Makanan & Minuman")

    # 0. Keyword bawaan yang sudah diprediksi tepat tidak membuat aturan duplikat
    tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-11",
            "amount": 25_000,
            "category_id": makan["id"],
            "account_id": bca["id"],
            "description": "Kopi susu",
        },
    )
    kw_after_builtin = tc.get("/api/settings/keywords").json()["keywords"]
    assert not any(k["keyword"] == "kopi susu" for k in kw_after_builtin)

    nongkrong = tc.post(
        "/api/settings/categories",
        json={"name": "Nongkrong", "budget_scope": "daily"},
    ).json()["category"]
    liburan = tc.post(
        "/api/settings/categories",
        json={"name": "Liburan", "budget_scope": "special"},
    ).json()["category"]

    assert (
        tc.put(
            "/api/budget-planner/2026/12",
            json={
                "funding_mode": "manual",
                "monthly_budget": 3_000_000,
                "category_allocations": [
                    {"category_id": makan["id"], "percentage": 100},
                    {"category_id": liburan["id"], "percentage": 0, "allocated_amount": 500_000},
                ],
            },
        ).status_code
        == 200
    )

    # 1. Buat transaksi baru -> otomatis mempelajari kata inti ke category_keywords
    create_res = tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-10",
            "amount": 38_000,
            "category_id": nongkrong["id"],
            "account_id": bca["id"],
            "description": "Fore Aren",
        },
    )
    assert create_res.status_code == 200, create_res.text
    tx_id = create_res.json()["transaction"]["id"]

    kw_list = tc.get("/api/settings/keywords").json()["keywords"]
    assert any(k["keyword"] == "fore" and k["category_id"] == nongkrong["id"] for k in kw_list)

    parse_after_create = tc.post(
        "/api/quick-input/parse",
        json={"text": "fore aren 35rb", "reference_date": "2026-12-15"},
    )
    assert parse_after_create.status_code == 200, parse_after_create.text
    p1 = parse_after_create.json()
    assert p1["category_name"] == "Nongkrong"
    assert isinstance(p1["category_suggestions"], list)
    assert len(p1["category_suggestions"]) >= 1
    assert p1["category_suggestions"][0]["category_id"] == nongkrong["id"]
    raw_json = json.dumps(p1, ensure_ascii=False)
    assert "\u2014" not in raw_json and "\u2013" not in raw_json

    # 2. Ganti kategori via PATCH -> keyword ter-update ke kategori baru
    patch_res = tc.patch(
        f"/api/transactions/{tx_id}/category",
        json={"category_id": makan["id"]},
    )
    assert patch_res.status_code == 200, patch_res.text
    kw_list_after_patch = tc.get("/api/settings/keywords").json()["keywords"]
    assert any(k["keyword"] == "fore" and k["category_id"] == makan["id"] for k in kw_list_after_patch)

    p2 = tc.post(
        "/api/quick-input/parse",
        json={"text": "fore aren 35rb", "reference_date": "2026-12-15"},
    ).json()
    assert p2["category_name"] == "Makanan & Minuman"

    # 3. Deskripsi generik tidak boleh dipelajari ke category_keywords
    tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-11",
            "amount": 15_000,
            "category_id": nongkrong["id"],
            "account_id": bca["id"],
            "description": "Pengeluaran harian",
        },
    )
    kw_after_generic = tc.get("/api/settings/keywords").json()["keywords"]
    assert not any("pengeluaran" in k["keyword"] for k in kw_after_generic)

    # 4. Kalender API mengembalikan period_scope_summary untuk Harian & Non-Harian
    tc.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-12",
            "amount": 200_000,
            "category_id": liburan["id"],
            "account_id": bca["id"],
            "description": "Hotel singkat",
        },
    )
    cal = tc.get("/api/calendar?year=2026&month=12&as_of_date=2026-12-15").json()
    scope = cal["period_scope_summary"]
    assert scope["daily_spent"] == 25_000 + 38_000 + 15_000
    assert scope["daily_budget_total"] == 3_000_000
    assert scope["non_daily_spent"] == 200_000
    assert scope["non_daily_budget_total"] == 500_000
    assert scope["non_daily_remaining"] == 300_000
    assert scope["non_daily_is_over"] is False


def test_ui_ergonomics_static_contracts_and_hygiene() -> None:
    dash = DASHBOARD_JS.read_text(encoding="utf-8")
    charts = CHARTS_JS.read_text(encoding="utf-8")
    calendar = CALENDAR_JS.read_text(encoding="utf-8")
    qa = QUICK_ADD_JS.read_text(encoding="utf-8")
    css = COMPONENTS_CSS.read_text(encoding="utf-8")
    tokens_css = TOKENS_CSS.read_text(encoding="utf-8")
    defined_tokens = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", tokens_css))

    # Dashboard: Harian & Non-Harian dalam 1 blok Sisa Belanja Periode Ini
    sisa_block = dash.split("Sisa Belanja Periode Ini", 1)[1].split("Dompet Mini", 1)[0]
    assert "Harian" in sisa_block
    assert "Non-Harian" in sisa_block
    assert "Saldo dikurangi sisa Harian &amp; Non-Harian" in dash
    for marker in ("data-dash-lens", "Sisa Belanja Periode Ini", "Uang Bebas", "Total Saldo", "Buka halaman penuh"):
        assert marker in dash

    # Kartu lensa Harian menampilkan total Harian sebagai angka utama (bukan median/hari)
    card_normal_match = re.search(
        r'id="btn-dash-card-normal"[\s\S]*?</button>',
        dash,
    )
    assert card_normal_match is not None
    card_normal = card_normal_match.group(0)
    assert "dailySpentFormatted" in card_normal
    assert "median_daily_formatted" not in card_normal
    assert "dailyLensSub" in card_normal

    # Charts: pill Normal memilih tepi kiri dekat sumbu Y dan menghindari tabrakan
    assert "pad.left + 6" in charts
    assert "measureClearance" in charts
    assert 'text-anchor="${textAnchor}"' in charts

    # Calendar: strip ringkasan Harian & Non-Harian berdampingan
    assert "cal-scope-strip" in calendar
    assert "period_scope_summary" in calendar
    assert "Non-Harian" in calendar

    # Quick Add: chip rekomendasi kategori 1-klik terhubung ke #qa-category + pratinjau
    assert "qa-cat-suggestions" in qa
    assert "qa-cat-chip" in qa
    assert "qa-cat-scope-hint" in qa
    assert "renderCategorySuggestions" in qa
    assert "renderDrawerQuickPreviewFromForm" in qa
    assert "markFieldAutofilled(catSel)" in qa

    # Audit higienis seluruh file yang diubah PR #24
    for label, text in (
        ("dashboard.js", dash),
        ("charts.js", charts),
        ("calendar.js", calendar),
        ("quickAddModal.js", qa),
        ("components.css", css),
    ):
        assert "MutationObserver" not in text, f"MutationObserver di {label}"
        assert "\u2014" not in text and "\u2013" not in text, f"Long dash di {label}"
        for var_name in re.findall(r"var\((--[a-zA-Z0-9_-]+)\)", text):
            assert var_name in defined_tokens, f"Token CSS undefined {var_name} di {label}"

    for label, text in (
        ("dashboard.js", dash),
        ("charts.js", charts),
        ("calendar.js", calendar),
        ("quickAddModal.js", qa),
    ):
        assert not re.search(r"font-size\s*:\s*0\.\d+rem", text), f"Inline rem di {label}"
        stripped = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        stripped = re.sub(r"//.*", "", stripped)
        for line in stripped.splitlines():
            for match in FORBIDDEN_UI_JARGON.finditer(line):
                word = match.group(0)
                if ALLOWED_IDENTIFIERS.fullmatch(word):
                    continue
                if re.search(
                    rf'data-[a-z-]+="{re.escape(word)}"|status_code\s*===?\s*"{re.escape(word)}"',
                    line,
                ):
                    continue
                if word.lower() == "cutoff" and re.search(
                    r"is_before_cutoff|is_after_cutoff|status_code|dataset\.cutoff",
                    line,
                ):
                    continue
                raise AssertionError(f"Jargon terlarang '{word}' di {label}: {line.strip()}")

    pr24_css = css.split("/* PR #24:", 1)[1]
    for px_str in re.findall(r"font-size\s*:\s*([0-9.]+)px", pr24_css):
        assert 12.0 <= float(px_str) <= 28.0
    for rem_str in re.findall(r"font-size\s*:\s*([0-9.]+)rem", pr24_css):
        assert 0.75 <= float(rem_str) <= 1.75
