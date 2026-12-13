"""Pengujian Buku Utang & Piutang per orang: pengelompokan, auto-netting, pelunasan bersih, merge, dan profil alias."""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from models.validators import ValidationError
from services import google_sheets_sync as gsync
from services.budget_service import BudgetControlService
from tests.test_google_sheets_sync import DUMMY_SA_JSON, FakeSpreadsheet
from web.main import create_app

TX_DATE = date(2026, 11, 10)


def _wallet(service: BudgetControlService, name: str = "BCA", balance: int = 1_000_000):
    acc = service.create_account(name=name, account_type="bank", initial_balance=balance)
    assert acc.id is not None
    return acc


def _balance(service: BudgetControlService, acc_id: int) -> Decimal:
    acc = service.get_account(acc_id)
    assert acc is not None
    return Decimal(str(acc.current_balance))


def _debt(service, person: str, amount, direction: str, acc_id: int | None = None, day: int = 10):
    return service.create_reimbursement(
        direction=direction,
        transaction_date=date(2026, 11, day),
        counterparty=person,
        description=f"{direction} uji",
        total_amount=amount,
        personal_share=0,
        account_id=acc_id,
    )


def _person(service: BudgetControlService, key: str) -> dict:
    ledger = service.get_person_ledger()
    return next(p for p in ledger["people"] if p["person_key"] == key)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PFA_DB_PATH", str(tmp_path / "ledger_person.db"))
    for var in ("APP_PIN", "GOOGLE_SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_JSON", "DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)
    with TestClient(create_app()) as tc:
        yield tc


def test_case_insensitive_grouping_merges_variants_into_one_person(service: BudgetControlService) -> None:
    bca = _wallet(service)
    _debt(service, "belva", 10_000, "receivable", bca.id)
    _debt(service, "Belva", 15_000, "receivable", bca.id)
    _debt(service, "  BELVA  ", 5_000, "receivable", bca.id)

    ledger = service.get_person_ledger()
    assert len(ledger["people"]) == 1
    grp = ledger["people"][0]
    assert grp["display_name"] == "Belva"
    assert grp["person_key"] == "belva"
    assert Decimal(str(grp["total_piutang_aktif"])) == Decimal("30000")
    assert grp["active_item_count"] == 3
    assert grp["net_direction"] == "receivable"


def test_multi_direction_auto_netting_gives_net_payable(service: BudgetControlService) -> None:
    bca = _wallet(service)
    _debt(service, "Rani", 15_000, "payable")
    _debt(service, "rani", 20_350, "receivable", bca.id)
    _debt(service, "RANI", 10_000, "payable")

    grp = _person(service, "rani")
    assert Decimal(str(grp["total_utang_aktif"])) == Decimal("25000")
    assert Decimal(str(grp["total_piutang_aktif"])) == Decimal("20350")
    assert Decimal(str(grp["saldo_bersih"])) == Decimal("-4650")
    assert grp["net_direction"] == "payable"
    assert grp["status_label"].startswith("Kamu utang")
    assert grp["has_mutual_offset"] is True

    summary = service.get_person_ledger()["summary"]
    assert Decimal(str(summary["payable_open_total"])) == Decimal("4650")
    assert Decimal(str(summary["receivable_open_total"])) == Decimal("0")
    assert summary["net_active_person_count"] == 1
    ledger_summary = service.get_ledger_summary()
    assert Decimal(str(ledger_summary.active_payables_total)) == Decimal("4650")
    assert Decimal(str(ledger_summary.active_receivables_total)) == Decimal("0")


def test_one_click_net_settle_moves_only_the_difference(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    _debt(service, "Dito", 15_000, "payable")
    piutang = _debt(service, "dito", 20_350, "receivable", bca.id)
    tx_before = len(service.list_month_transactions(2026, 11))
    before = _balance(service, bca.id)

    result = service.settle_person(person_key="dito", mode="net_settle", account_id=bca.id, payment_date=TX_DATE)

    assert Decimal(str(result["offset_amount"])) == Decimal("15000")
    assert Decimal(str(result["cash_amount"])) == Decimal("5350")
    assert _balance(service, bca.id) - before == Decimal("5350")
    items = service.list_reimbursements()
    assert {r.status for r in items} == {"settled"}
    offset_payments = [p for r in items for p in r.payments if p.account_id is None]
    assert len(offset_payments) == 2
    assert all("Impas" in p.notes for p in offset_payments)
    assert len(service.list_month_transactions(2026, 11)) == tx_before
    assert piutang.id is not None
    assert service.get_person_ledger()["summary"]["net_active_person_count"] == 0
    with pytest.raises(ValidationError):
        service.settle_person(person_key="dito", mode="net_settle", account_id=bca.id)


def test_net_settle_when_user_owes_decreases_wallet(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    _debt(service, "Wulan", 40_000, "payable")
    _debt(service, "Wulan", 10_000, "receivable", bca.id)
    before = _balance(service, bca.id)
    service.settle_person(person_key="wulan", mode="net_settle", account_id=bca.id, payment_date=TX_DATE)
    assert before - _balance(service, bca.id) == Decimal("30000")
    assert all(r.status == "settled" for r in service.list_reimbursements())


def test_even_balance_marks_impas_without_wallet_change(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    _debt(service, "Sari", 15_000, "payable")
    _debt(service, "Sari", 15_000, "receivable", bca.id)
    grp = _person(service, "sari")
    assert grp["net_direction"] == "even"
    assert grp["status_label"] == "Impas (Rp0)"
    before = _balance(service, bca.id)

    result = service.settle_person(person_key="sari", mode="net_settle", payment_date=TX_DATE)

    assert Decimal(str(result["cash_amount"])) == Decimal("0")
    assert _balance(service, bca.id) == before
    assert all(r.status == "settled" for r in service.list_reimbursements())
    assert service.get_person_ledger()["summary"]["active_person_count"] == 0


def test_merge_names_saves_alias_and_fifo_installment(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    first = _debt(service, "pujo", 30_000, "receivable", bca.id, day=5)
    second = _debt(service, "jo", 50_000, "receivable", bca.id, day=8)

    merged = service.merge_persons(source_names=["jo"], target_name="pujo")
    assert merged["updated_reimbursements"] >= 1
    assert "jo" in [a.lower() for a in merged["aliases"]]

    ledger = service.get_person_ledger()
    assert len(ledger["people"]) == 1
    grp = ledger["people"][0]
    assert Decimal(str(grp["total_piutang_aktif"])) == Decimal("80000")

    # Input baru memakai alias lama otomatis menyatu ke nama utama
    new_item = _debt(service, "JO", 5_000, "receivable", bca.id, day=9)
    assert new_item.counterparty == "Pujo"
    assert len(service.get_person_ledger()["people"]) == 1

    before = _balance(service, bca.id)
    result = service.settle_person(
        person_key="pujo", mode="installment", account_id=bca.id, amount=45_000, payment_date=TX_DATE
    )
    assert _balance(service, bca.id) - before == Decimal("45000")
    assert [a["amount"] for a in result["allocations"]] == [30_000, 15_000]
    by_id = {r.id: r for r in service.list_reimbursements()}
    assert first.id is not None and second.id is not None
    assert by_id[first.id].status == "settled"
    assert by_id[second.id].status == "partial"
    assert Decimal(str(by_id[second.id].paid_amount)) == Decimal("15000")


def test_installment_for_specific_item_and_over_payment_rejected(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    older = _debt(service, "Tia", 20_000, "receivable", bca.id, day=3)
    newer = _debt(service, "Tia", 30_000, "receivable", bca.id, day=6)
    assert older.id is not None and newer.id is not None

    service.settle_person(
        person_key="tia", mode="installment", account_id=bca.id, amount=10_000, target_reimb_id=newer.id
    )
    by_id = {r.id: r for r in service.list_reimbursements()}
    assert Decimal(str(by_id[newer.id].paid_amount)) == Decimal("10000")
    assert Decimal(str(by_id[older.id].paid_amount)) == Decimal("0")

    with pytest.raises(ValidationError):
        service.settle_person(person_key="tia", mode="installment", account_id=bca.id, amount=999_000)


def test_profile_crud_and_alias_collision(service: BudgetControlService) -> None:
    created = service.create_person_profile(canonical_name="Budi Santoso", aliases=["bud", "Budi S"], notes="BCA 123")
    assert created.id is not None
    assert created.aliases == ["bud", "Budi S"]

    with pytest.raises(ValidationError):
        service.create_person_profile(canonical_name="Orang Lain", aliases=["BUD"])
    with pytest.raises(ValidationError):
        service.create_person_profile(canonical_name="Saya")

    updated = service.update_person_profile(
        created.id, canonical_name="Budi S.", aliases=["bud", "bs"], notes="Seabank 9"
    )
    assert updated.canonical_name == "Budi S."
    assert updated.aliases == ["bud", "bs"]
    assert service.get_person_profile(created.id).notes == "Seabank 9"  # type: ignore[union-attr]

    assert service.delete_person_profile(created.id) is True
    assert service.list_person_profiles() == []


def test_alias_auto_maps_utang_piutang_and_split_bill(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.create_person_profile(canonical_name="Pujo Wicaksono", aliases=["jo", "pj"])

    recv = _debt(service, " Jo ", 10_000, "receivable", bca.id)
    pay = _debt(service, "PJ", 4_000, "payable")
    assert recv.counterparty == "Pujo Wicaksono"
    assert pay.counterparty == "Pujo Wicaksono"

    sb = service.create_split_bill(
        transaction_date=TX_DATE,
        merchant="Makan Malam",
        participants=["Saya", "jo"],
        items=[
            {"item_name": "Nasi", "qty": 1, "unit_price": 20_000, "assignments": [{"participant": "Saya", "qty": 1}]},
            {"item_name": "Ayam", "qty": 1, "unit_price": 30_000, "assignments": [{"participant": "JO", "qty": 1}]},
        ],
        payer_type="self",
        payer_name="Saya",
        account_id=bca.id,
    )
    assert [r.counterparty for r in sb["reimbursements"]] == ["Pujo Wicaksono"]

    ledger = service.get_person_ledger()
    assert len(ledger["people"]) == 1
    grp = ledger["people"][0]
    assert grp["display_name"] == "Pujo Wicaksono"
    assert grp["active_item_count"] == 3
    assert Decimal(str(grp["saldo_bersih"])) == Decimal("36000")
    known = [p["display_name"] for p in service.list_known_people()]
    assert known.count("Pujo Wicaksono") == 1


def test_edit_moves_item_to_another_person_and_split_expense_is_protected(service: BudgetControlService) -> None:
    bca = _wallet(service)
    assert bca.id is not None
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    item = _debt(service, "Anto", 12_000, "receivable", bca.id)
    assert item.id is not None

    moved = service.update_reimbursement(
        item.id,
        direction="receivable",
        transaction_date=TX_DATE,
        counterparty="Bagas",
        description="Dipindah",
        total_amount=18_000,
        personal_share=0,
        account_id=bca.id,
        due_date=date(2026, 12, 1),
    )
    assert moved.counterparty == "Bagas"
    assert Decimal(str(moved.reimbursable_amount)) == Decimal("18000")
    assert moved.due_date == date(2026, 12, 1)
    keys = {p["person_key"] for p in service.get_person_ledger()["people"]}
    assert keys == {"bagas"}

    sb = service.create_split_bill(
        transaction_date=TX_DATE,
        merchant="Bakso",
        participants=["Saya", "Citra"],
        items=[
            {"item_name": "Bakso A", "qty": 1, "unit_price": 20_000, "assignments": [{"participant": "Saya", "qty": 1}]},
            {"item_name": "Bakso B", "qty": 1, "unit_price": 20_000, "assignments": [{"participant": "Citra", "qty": 1}]},
        ],
        payer_type="self",
        payer_name="Saya",
        account_id=bca.id,
    )
    friend_debt = sb["reimbursements"][0]
    assert friend_debt.id is not None and friend_debt.linked_transaction_id is not None
    tx_count = len(service.list_month_transactions(2026, 11))
    service.delete_reimbursement(friend_debt.id)
    assert len(service.list_month_transactions(2026, 11)) == tx_count
    linked = next(t for t in service.list_month_transactions(2026, 11) if t.id == friend_debt.linked_transaction_id)
    assert linked.deleted_at is None


def test_api_endpoints_settle_merge_profiles_and_listing(client: TestClient) -> None:
    client.put("/api/settings/periods/2026/11", json={"monthly_budget": 3_000_000, "default_daily_budget": 100_000})
    bca = client.post(
        "/api/wallets/accounts", json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000}
    ).json()["account"]

    def make(person: str, amount: int, direction: str) -> dict:
        res = client.post(
            "/api/reimbursements",
            json={
                "direction": direction,
                "transaction_date": "2026-11-10",
                "counterparty": person,
                "description": "uji",
                "total_amount": amount,
                "personal_share": 0,
                "account_id": bca["id"] if direction == "receivable" else None,
            },
        )
        assert res.status_code == 200, res.text
        return res.json()

    make("belva", 15_000, "payable")
    make("Belva", 20_350, "receivable")
    data = client.get("/api/reimbursements").json()
    assert len(data["people"]) == 1
    assert data["people"][0]["saldo_bersih"] == 5_350
    assert data["summary"]["receivable_open_total"] == 5_350
    assert client.get("/api/meta").json()["open_reimbursements_count"] == 1

    before = next(
        a for a in client.get("/api/wallets?year=2026&month=11").json()["accounts"] if a["id"] == bca["id"]
    )["current_balance"]
    res = client.post(
        "/api/reimbursements/settle-person",
        json={"person_key": "belva", "mode": "net_settle", "account_id": bca["id"], "payment_date": "2026-11-12"},
    )
    assert res.status_code == 200, res.text
    after = next(
        a for a in client.get("/api/wallets?year=2026&month=11").json()["accounts"] if a["id"] == bca["id"]
    )["current_balance"]
    assert after - before == 5_350
    assert client.get("/api/meta").json()["open_reimbursements_count"] == 0

    make("jo", 7_000, "receivable")
    make("pujo", 3_000, "receivable")
    merge = client.post("/api/reimbursements/merge-person", json={"source_names": ["jo"], "target_name": "pujo"})
    assert merge.status_code == 200, merge.text
    assert "jo" in [a.lower() for a in merge.json()["aliases"]]
    people = client.get("/api/reimbursements?status=open").json()["people"]
    assert [p["display_name"] for p in people] == ["Pujo"]
    assert people[0]["saldo_bersih"] == 10_000

    created = client.post(
        "/api/reimbursements/profiles", json={"canonical_name": "Citra Lestari", "aliases": ["cit"], "notes": ""}
    )
    assert created.status_code == 200, created.text
    pid = created.json()["profile"]["id"]
    assert client.put(
        f"/api/reimbursements/profiles/{pid}",
        json={"canonical_name": "Citra L", "aliases": ["cit", "tra"], "notes": "x"},
    ).status_code == 200
    listed = client.get("/api/reimbursements/profiles").json()["profiles"]
    assert {p["canonical_name"] for p in listed} == {"Pujo", "Citra L"}
    assert client.delete(f"/api/reimbursements/profiles/{pid}").status_code == 200
    dup = client.post("/api/reimbursements/profiles", json={"canonical_name": "Lain", "aliases": ["jo"]})
    assert dup.status_code >= 400


def test_sheets_roundtrip_keeps_ten_tabs_offsets_and_profiles(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put("/api/settings/periods/2026/11", json={"monthly_budget": 3_000_000, "default_daily_budget": 100_000})
    bca = client.post(
        "/api/wallets/accounts", json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000}
    ).json()["account"]
    client.post(
        "/api/reimbursements/profiles", json={"canonical_name": "Pujo", "aliases": ["jo"], "notes": "BCA 1"}
    )
    for direction, amount in (("payable", 15_000), ("receivable", 20_350)):
        res = client.post(
            "/api/reimbursements",
            json={
                "direction": direction,
                "transaction_date": "2026-11-10",
                "counterparty": "jo",
                "description": "sheet",
                "total_amount": amount,
                "personal_share": 0,
                "account_id": bca["id"] if direction == "receivable" else None,
            },
        )
        assert res.status_code == 200, res.text
    client.post(
        "/api/reimbursements/settle-person",
        json={"person_key": "pujo", "mode": "net_settle", "account_id": bca["id"], "payment_date": "2026-11-12"},
    )
    wb_bytes = client.get("/api/export/excel?year=2026&month=11")
    if wb_bytes.status_code == 200:
        wb = openpyxl.load_workbook(io.BytesIO(wb_bytes.content))
        assert len(wb.sheetnames) == 10
        ws = wb["Utang & Piutang"]
        texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
        assert any("Saldo Bersih per Orang" in t for t in texts)
        assert any("Impas/Kompensasi" in t for t in texts)
        assert any("Profil Orang" in t for t in texts)

    fake_ss = FakeSpreadsheet()
    monkeypatch.setenv("GOOGLE_SHEET_ID", "fake-spreadsheet-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", DUMMY_SA_JSON)
    monkeypatch.setattr(gsync, "_open_spreadsheet", lambda *_a, **_kw: fake_ss)
    push = client.post("/api/sync/now", json={"direction": "push", "as_of_date": "2026-11-15"})
    assert push.status_code == 200, push.text
    assert len(fake_ss.worksheets_map) == 10
    flat = [str(c) for row in fake_ss.worksheets_map["Utang_Piutang"].rows for c in row]
    assert "PROFIL_ORANG_KONTAK" in flat
    assert any("Impas/Kompensasi" in c for c in flat)

    before = client.get("/api/reimbursements").json()
    pull = client.post("/api/sync/now", json={"direction": "pull"})
    assert pull.status_code == 200, pull.text
    after = client.get("/api/reimbursements").json()
    assert after["summary"]["net_active_person_count"] == before["summary"]["net_active_person_count"] == 0
    assert [p["canonical_name"] for p in after["profiles"]] == ["Pujo"]
    assert after["profiles"][0]["aliases"] == ["jo"]
    assert len(after["items"]) == 2
    assert all(i["status"] == "settled" for i in after["items"])
    offsets = [p for i in after["items"] for p in i["payments"] if p["is_offset"]]
    assert len(offsets) == 2
    new_bal = next(
        a for a in client.get("/api/wallets?year=2026&month=11").json()["accounts"] if a["name"] == "Bank BCA"
    )["current_balance"]
    assert Decimal(str(new_bal)) == Decimal("1000000") - Decimal("20350") + Decimal("5350")


def test_wealth_overview_uses_netted_per_person_balances(client: TestClient) -> None:
    client.put("/api/settings/periods/2026/11", json={"monthly_budget": 3_000_000, "default_daily_budget": 100_000})
    bca = client.post(
        "/api/wallets/accounts", json={"name": "Bank BCA", "account_type": "bank", "initial_balance": 1_000_000}
    ).json()["account"]

    for direction, amount in (("payable", 15_000), ("receivable", 20_350)):
        res = client.post(
            "/api/reimbursements",
            json={
                "direction": direction,
                "transaction_date": "2026-11-10",
                "counterparty": "Andi",
                "description": f"{direction} wealth check",
                "total_amount": amount,
                "personal_share": 0,
                "account_id": bca["id"] if direction == "receivable" else None,
            },
        )
        assert res.status_code == 200, res.text

    res = client.get("/api/wealth/overview?year=2026&month=11&as_of_date=2026-11-15")
    assert res.status_code == 200, res.text
    overview = res.json()
    assert overview["receivables_summary"]["total"] == 5_350
    assert overview["receivables_summary"]["count"] == 1
    assert overview["payables_summary"]["total"] == 0
    assert overview["payables_summary"]["count"] == 0
    assert overview["net_worth"]["receivable_talangan"] == 5_350
    assert overview["net_worth"]["payable_talangan"] == 0
