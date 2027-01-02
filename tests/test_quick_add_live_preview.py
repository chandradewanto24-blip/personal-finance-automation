"""Pengujian PR #22: pratinjau live 2 arah, form langsung diedit, dan kata kunci khusus/non-harian."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.budget_service import BudgetControlService
from services.smart_parser import parse_quick_input
from web.main import create_app

ROOT = Path(__file__).resolve().parent.parent
QA_JS_PATH = ROOT / "web" / "static" / "js" / "components" / "quickAddModal.js"
COMPONENTS_CSS_PATH = ROOT / "web" / "static" / "css" / "components.css"
TOKENS_CSS_PATH = ROOT / "web" / "static" / "css" / "tokens.css"


def _seed_accounts(service: BudgetControlService):
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    gopay = service.create_account(name="GoPay", account_type="ewallet", initial_balance=500_000)
    return bca, gopay


@pytest.fixture()
def web_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "quick_add_live_preview_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("APP_PIN", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as client:
        yield client


def test_smart_parser_supports_khusus_and_non_harian_keywords(service: BudgetControlService) -> None:
    bca, gopay = _seed_accounts(service)
    cats = service.list_categories(active_only=True)
    accs = service.list_accounts(active_only=True)
    ref = date(2026, 11, 15)

    p_khusus = parse_quick_input("kopi 45k khusus bca", categories=cats, accounts=accs, reference_date=ref)
    assert p_khusus.kind == "expense"
    assert p_khusus.is_reward is True
    assert p_khusus.amount == 45_000
    assert p_khusus.account_id == bca.id
    assert p_khusus.description == "Kopi"
    assert p_khusus.is_ready is True

    p_non_harian = parse_quick_input("nonton 80rb non-harian", categories=cats, accounts=accs, reference_date=ref)
    assert p_non_harian.kind == "expense"
    assert p_non_harian.is_reward is True
    assert p_non_harian.amount == 80_000
    assert p_non_harian.description == "Nonton"
    assert p_non_harian.is_ready is True

    p_nonharian = parse_quick_input("jajan 30k nonharian", categories=cats, accounts=accs, reference_date=ref)
    assert p_nonharian.kind == "expense"
    assert p_nonharian.is_reward is True
    assert p_nonharian.amount == 30_000
    assert p_nonharian.description == "Jajan"

    p_non_harian_spaced = parse_quick_input("nonton 80rb non harian", categories=cats, accounts=accs, reference_date=ref)
    assert p_non_harian_spaced.kind == "expense"
    assert p_non_harian_spaced.is_reward is True
    assert p_non_harian_spaced.amount == 80_000
    assert p_non_harian_spaced.description == "Nonton"

    p_punct = parse_quick_input("kopi 45k (khusus) bca", categories=cats, accounts=accs, reference_date=ref)
    assert p_punct.kind == "expense"
    assert p_punct.is_reward is True
    assert p_punct.description == "Kopi"

    p_reward = parse_quick_input("kopi 45k reward gopay", categories=cats, accounts=accs, reference_date=ref)
    assert p_reward.kind == "expense"
    assert p_reward.is_reward is True
    assert p_reward.amount == 45_000
    assert p_reward.account_id == gopay.id
    assert p_reward.description == "Kopi"


def test_quick_input_parse_endpoint_handles_khusus_and_non_harian(web_client: TestClient) -> None:
    acc_res = web_client.post(
        "/api/wallets/accounts",
        json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 2_000_000},
    )
    assert acc_res.status_code == 200, acc_res.text

    for text, expected_amt, expected_desc in (
        ("kopi 45k khusus bca", 45_000, "Kopi"),
        ("nonton 80rb non-harian", 80_000, "Nonton"),
    ):
        res = web_client.post(
            "/api/quick-input/parse",
            json={"text": text, "reference_date": "2026-11-15"},
        )
        assert res.status_code == 200, res.text
        payload = res.json()
        assert payload["kind"] == "expense"
        assert payload["is_reward"] is True
        assert payload["amount"] == expected_amt
        assert payload["description"] == expected_desc
        raw_json = json.dumps(payload, ensure_ascii=False)
        assert "\u2014" not in raw_json and "\u2013" not in raw_json


def test_quick_add_modal_live_preview_contracts_and_dom_order() -> None:
    qa_js = QA_JS_PATH.read_text(encoding="utf-8")

    # 1. Live debounce 220ms pada input #qa-drawer-quick-input + sequence guard
    assert re.search(r"debounce\([\s\S]*?,\s*220\)", qa_js)
    assert 'dqInput?.addEventListener("input"' in qa_js
    assert "++quickParseSeq" in qa_js
    assert "mySeq !== quickParseSeq" in qa_js

    # 2. Input kosong membersihkan preview dan lastDrawerQuickParsed = null
    assert "lastDrawerQuickParsed = null;" in qa_js
    assert "dqPreview.hidden = true;" in qa_js

    # 3. Simpan selalu lewat #qa-form requestSubmit(), bukan simpan data mentah
    assert "saveDrawerQuickParsed" not in qa_js
    assert "api.commitQuickInput" not in qa_js
    assert "qaForm?.requestSubmit()" in qa_js
    assert 'id="qa-dq-commit"' in qa_js

    # 4. Penanganan Enter aman IME dan membatalkan debounce sebelum parse/submit
    assert "ev.isComposing" in qa_js
    assert "quickDebounceGen += 1;" in qa_js

    # 5. Sinkronisasi 2 arah dari #qa-form ke strip pratinjau + Mode Privasi
    assert 'qaForm?.addEventListener("input", syncPreviewFromForm)' in qa_js
    assert 'qaForm?.addEventListener("change", syncPreviewFromForm)' in qa_js
    assert "applyPrivacyMask(dqPreview)" in qa_js

    # 6. Reset bersih field opsional & sorotan .is-autofilled
    assert "is-autofilled" in qa_js
    assert 'setFieldValue(aSel, accVal,' in qa_js
    assert 'setFieldValue(fIn, feeStr,' in qa_js
    assert 'setFieldValue(dIn, parsed.description || ""' in qa_js
    assert 'setFieldValue(nIn, parsed.description || ""' in qa_js
    assert "rChk.checked = nextReward;" in qa_js

    # 7. Urutan vertikal DOM: quickbar -> tabs -> #qa-form -> #qa-single-scan-wrap
    idx_quickbar = qa_js.index('id="qa-drawer-quickbar"')
    idx_tabs = qa_js.index('class="tabs-bar qa-tabs"')
    idx_form = qa_js.index('id="qa-form"')
    idx_scan = qa_js.index('id="qa-single-scan-wrap"')
    assert idx_quickbar < idx_tabs < idx_form < idx_scan

    # 8. Seluruh ID scan struk dan listener paste tetap utuh
    for scan_id in (
        'id="qa-dropzone"',
        'id="qa-receipt-file"',
        'id="qa-drop-idle"',
        'id="qa-drop-preview"',
        'id="qa-btn-pick"',
        'id="qa-btn-rescan"',
    ):
        assert scan_id in qa_js, f"ID {scan_id} hilang dari quickAddModal.js"
    assert 'window.addEventListener("paste", pasteHandler)' in qa_js

    # 9. Label, placeholder, dan badge baru tanpa tombol penghalang #qa-drawer-quick-parse
    assert 'id="qa-drawer-quick-parse"' not in qa_js
    assert 'for="qa-drawer-quick-input"' in qa_js
    assert "Ketik langsung · otomatis isi form" in qa_js
    assert "Contoh: makan siang 35rb bca · kopi 45k khusus · tf bca ke gopay 200rb" in qa_js


def test_quick_add_live_preview_hygiene_and_css_tokens() -> None:
    qa_js = QA_JS_PATH.read_text(encoding="utf-8")
    css = COMPONENTS_CSS_PATH.read_text(encoding="utf-8")
    tokens_css = TOKENS_CSS_PATH.read_text(encoding="utf-8")
    defined_vars = set(re.findall(r"(--[a-z0-9-]+)\s*:", tokens_css))

    assert "MutationObserver" not in qa_js
    assert "\u2014" not in qa_js and "\u2013" not in qa_js
    assert not re.search(r"font-size\s*:\s*0\.\d+rem", qa_js)
    assert "->" not in qa_js.split("/* ================== CATAT CEPAT", 1)[1]

    for var_name in re.findall(r"var\((--[a-z0-9-]+)\)", qa_js):
        assert var_name in defined_vars, f"Undefined CSS var {var_name} in quickAddModal.js"

    assert ".is-autofilled" in css
    assert ".receipt-dropzone-compact" in css
    assert "\u2014" not in css and "\u2013" not in css

    pr22_css = css.split("/* PR #22:", 1)[1]
    for var_name in re.findall(r"var\((--[a-z0-9-]+)\)", pr22_css):
        assert var_name in defined_vars, f"Undefined CSS var {var_name} in PR #22 CSS"
    for rem_val in re.findall(r"font-size\s*:\s*([0-9.]+)rem", pr22_css):
        val = float(rem_val)
        assert 0.75 <= val <= 1.75
    for px_val in re.findall(r"font-size\s*:\s*([0-9.]+)px", pr22_css):
        val = float(px_val)
        assert 12.0 <= val <= 28.0
