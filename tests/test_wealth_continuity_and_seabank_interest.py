"""Pengujian PR #23: Kesinambungan Lintas Fitur Kekayaan/Utang/Dompet/Riwayat & Fix Bunga Harian SeaBank."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from database.migrations import initialize_database
from models.validators import ValidationError, validate_account_automation_rules
from services.account_automation import compute_interest_amounts
from services.budget_service import BudgetControlService
from services.google_sheets_sync import (
    ALL_TABS,
    TAB_WEALTH,
    _build_sheet_payloads,
    _parse_wealth_sheet_full,
    pull_from_sheets,
    push_to_sheets,
)
from web.deps import get_service, serialize_recurring_template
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
        self.id = "fake-pr23-sheet-id"
        self.title = "PR23 Test Sheet"
        self.url = "https://docs.google.com/spreadsheets/d/fake-pr23-sheet-id/edit"
        self._sheets: dict[str, _FakeWorksheet] = {
            name: _FakeWorksheet(name) for name in ALL_TABS
        }

    def worksheets(self) -> list[_FakeWorksheet]:
        return list(self._sheets.values())

    def worksheet(self, title: str) -> _FakeWorksheet:
        return self._sheets[title]

    def add_worksheet(self, title: str, rows: int = 100, cols: int = 30) -> _FakeWorksheet:
        ws = _FakeWorksheet(title)
        self._sheets[title] = ws
        return ws


def _make_client(tmp_path: Path, db_name: str = "pr23.db") -> tuple[TestClient, BudgetControlService, Path]:
    db_path = tmp_path / db_name
    initialize_database(db_path, seed_defaults=True)
    svc = BudgetControlService.from_sqlite(db_path)
    app = create_app()
    app.dependency_overrides[get_service] = lambda: svc
    return TestClient(app), svc, db_path


def test_wealth_liability_payment_wallet_mutation_riwayat_and_rollback(tmp_path: Path) -> None:
    """Bayar/cicil utang manual memotong sisa utang & dompet, muncul di mutasi & Riwayat, tanpa menyentuh budget harian, dan rollback penuh saat dihapus."""
    client, svc, _ = _make_client(tmp_path, "liab_pay.db")
    svc.save_budget_period(year=2026, month=12, monthly_budget=3_000_000, default_daily_budget=100_000)
    cat_id = svc.list_categories(active_only=True)[0].id
    assert cat_id is not None

    bca = svc.create_account(name="BCA Utama", account_type="bank", initial_balance=5_000_000)
    svc.record_expense(
        transaction_date=date(2026, 12, 10),
        amount=100_000,
        category_id=cat_id,
        description="Makan Siang",
        account_id=bca.id,
    )
    liab = svc.create_wealth_liability(
        liability_group="short_term",
        category="PayLater",
        name="SPayLater HP",
        remaining_amount=1_000_000,
        monthly_installment=400_000,
        due_date=date(2026, 12, 25),
    )

    # Tolak pembayaran melebihi sisa utang
    bad = client.post(
        f"/api/wealth/liabilities/{liab.id}/pay",
        json={"amount": 1_200_000, "payment_date": "2026-12-12", "account_id": bca.id},
    )
    assert bad.status_code == 422

    # Cicilan pertama Rp400.000
    res = client.post(
        f"/api/wealth/liabilities/{liab.id}/pay",
        json={
            "amount": 400_000,
            "payment_date": "2026-12-12",
            "account_id": bca.id,
            "notes": "Cicilan 1",
        },
    )
    assert res.status_code == 201, res.text
    payload = res.json()
    pay_id = payload["payment"]["id"]
    assert payload["liability"]["remaining_amount"] == 600_000

    refreshed_bca = svc.account_repo.get_by_id(bca.id)
    assert refreshed_bca is not None
    # 5.000.000 - 100.000 (makan) - 400.000 (bayar utang) = 4.500.000
    assert Decimal(str(refreshed_bca.current_balance)) == Decimal("4500000.00")

    # Muncul di mutasi rekening
    muts = svc.get_account_mutations(bca.id)["mutations"]
    liab_muts = [m for m in muts if m["entity_type"] == "wealth_liability_payment"]
    assert len(liab_muts) == 1
    assert liab_muts[0]["delta_amount"] == -400_000
    assert "Bayar Utang: SPayLater HP" in liab_muts[0]["title"]
    assert liab_muts[0]["deletable"] is True

    # Muncul di GET /api/transactions tanpa menambah budget harian
    tx_res = client.get(
        "/api/transactions",
        params={"year": 2026, "month": 12, "account_id": bca.id},
    )
    assert tx_res.status_code == 200
    tx_data = tx_res.json()
    assert tx_data["totals"]["core_budget_expense"] == 100_000
    assert tx_data["totals"]["daily_expense"] == 100_000
    assert tx_data["totals"]["wealth_flow_total"] == 400_000
    lp_items = [it for it in tx_data["items"] if it["entity_type"] == "wealth_liability_payment"]
    assert len(lp_items) == 1
    assert lp_items[0]["entry_kind"] == "wealth_flow"
    assert lp_items[0]["badge_label"] == "Bayar Utang"
    assert lp_items[0]["editable"] is False
    assert lp_items[0]["deletable"] is True

    # Pelunasan sisa Rp600.000 -> remaining menjadi 0
    res_full = client.post(
        f"/api/wealth/liabilities/{liab.id}/pay",
        json={"amount": 600_000, "payment_date": "2026-12-13", "account_id": bca.id},
    )
    assert res_full.status_code == 201
    assert res_full.json()["liability"]["remaining_amount"] == 0
    assert Decimal(str(svc.account_repo.get_by_id(bca.id).current_balance)) == Decimal("3900000.00")

    # Hapus cicilan pertama -> remaining kembali Rp400.000 & saldo dompet kembali +Rp400.000
    del_res = client.delete(f"/api/wealth/liability-payments/{pay_id}")
    assert del_res.status_code == 200
    assert svc.wealth_repo.get_liability(liab.id).remaining_amount == 400_000
    assert Decimal(str(svc.account_repo.get_by_id(bca.id).current_balance)) == Decimal("4300000.00")


def test_wealth_overview_per_person_lists_and_saving_investment_ratio(tmp_path: Path) -> None:
    """Overview Kekayaan memuat daftar per orang & menghitung top-up investasi + setor target tanpa hitung ganda transfer tabungan."""
    client, svc, _ = _make_client(tmp_path, "overview_pr23.db")
    svc.save_budget_period(year=2026, month=12, monthly_budget=3_000_000, default_daily_budget=100_000)

    bca = svc.create_account(name="BCA", account_type="bank", initial_balance=10_000_000)
    bibit_cash = svc.create_account(name="Tabungan Utama", account_type="savings", initial_balance=5_000_000)
    svc.record_income(entry_date=date(2026, 12, 1), amount=10_000_000, source="Gaji Bulanan", account_id=bca.id)

    # Utang/Piutang harian per orang
    svc.create_reimbursement(
        direction="payable",
        transaction_date=date(2026, 12, 2),
        counterparty="Rehan",
        description="Patungan makan",
        total_amount=250_000,
        personal_share=0,
        reimbursable_amount=250_000,
        account_id=None,
    )
    svc.create_reimbursement(
        direction="receivable",
        transaction_date=date(2026, 12, 3),
        counterparty="Bima",
        description="Talang tiket",
        total_amount=150_000,
        personal_share=0,
        reimbursable_amount=150_000,
        account_id=bca.id,
    )

    # Alias route /api/reimbursements/persons/settle tersedia dan berfungsi
    settle_alias_resp = client.post(
        "/api/reimbursements/persons/settle",
        json={
            "person_key": "rehan",
            "mode": "installment",
            "account_id": bca.id,
            "amount": 50_000,
            "direction": "payable",
            "payment_date": "2026-12-04",
        },
    )
    assert settle_alias_resp.status_code == 200

    # Transfer BCA -> Tabungan Rp1.000.000, lalu top-up Reksa Dana Rp1.000.000 DARI Tabungan (tidak boleh dobel = tetap 1jt)
    svc.record_transfer(
        transfer_date=date(2026, 12, 5),
        from_account_id=bca.id,
        to_account_id=bibit_cash.id,
        amount=1_000_000,
        notes="Pindah tabungan",
    )
    rd = svc.create_wealth_asset(
        asset_group="investment",
        category="Reksa Dana",
        name="RDPU Utama",
        current_value=2_000_000,
        acquisition_value=2_000_000,
        updated_date=date(2026, 12, 1),
    )
    svc.topup_wealth_asset(
        rd.id,
        amount=1_000_000,
        movement_date=date(2026, 12, 6),
        account_id=bibit_cash.id,
        notes="Top up dari tabungan",
    )

    # Top-up Emas Rp500.000 langsung dari BCA + Setor Target Rp300.000 dari BCA -> +800.000
    emas = svc.create_wealth_asset(
        asset_group="investment",
        category="Emas",
        name="Emas Antam",
        current_value=1_000_000,
        acquisition_value=1_000_000,
        updated_date=date(2026, 12, 1),
    )
    svc.topup_wealth_asset(
        emas.id,
        amount=500_000,
        movement_date=date(2026, 12, 7),
        account_id=bca.id,
        notes="Beli emas",
    )
    goal = svc.create_financial_goal(
        name="DP Rumah",
        category="DP Rumah",
        target_amount=50_000_000,
        current_amount=5_000_000,
    )
    svc.contribute_financial_goal(
        goal.id,
        amount=300_000,
        contribution_date=date(2026, 12, 8),
        account_id=bca.id,
        notes="Setor DP",
    )

    ov_resp = client.get(
        "/api/wealth/overview",
        params={"year": 2026, "month": 12, "as_of_date": "2026-12-15"},
    )
    assert ov_resp.status_code == 200
    ov = ov_resp.json()

    pay_people = ov["open_payable_people"]
    rec_people = ov["open_receivable_people"]
    assert len(pay_people) == 1
    assert pay_people[0]["canonical_name"] == "Rehan"
    assert pay_people[0]["net_amount"] == 200_000
    assert pay_people[0]["open_count"] == 1
    assert len(rec_people) == 1
    assert rec_people[0]["canonical_name"] == "Bima"
    assert rec_people[0]["net_amount"] == 150_000

    # Total tabungan/investasi = 800.000 (external) + max(1.000.000 transfer, 1.000.000 dari savings) = 1.800.000
    assert ov["auto_values"]["monthly_saving_transfer"] == 1_800_000
    assert ov["checkup"]["monthly_saving_investment"] == 1_800_000


def test_transactions_timeline_shows_all_three_wealth_flows_and_filters(tmp_path: Path) -> None:
    """GET /api/transactions menampilkan Investasi/Tarik Aset, Setor Target, dan Bayar Utang tanpa mengganggu pengeluaran harian."""
    client, svc, _ = _make_client(tmp_path, "tx_wealth.db")
    svc.save_budget_period(year=2026, month=12, monthly_budget=2_000_000, default_daily_budget=100_000)
    cat_id = svc.list_categories(active_only=True)[0].id
    assert cat_id is not None

    acc1 = svc.create_account(name="Mandiri", account_type="bank", initial_balance=10_000_000)
    acc2 = svc.create_account(name="GoPay", account_type="ewallet", initial_balance=1_000_000)
    svc.record_expense(
        transaction_date=date(2026, 12, 10),
        amount=50_000,
        category_id=cat_id,
        description="Kopi",
        account_id=acc1.id,
    )

    asset = svc.create_wealth_asset(
        asset_group="investment",
        category="Saham",
        name="BBCA",
        current_value=5_000_000,
        acquisition_value=5_000_000,
        updated_date=date(2026, 12, 1),
    )
    svc.topup_wealth_asset(asset.id, amount=1_000_000, movement_date=date(2026, 12, 11), account_id=acc1.id, notes="Beli BBCA")
    svc.withdraw_wealth_asset(asset.id, amount=200_000, movement_date=date(2026, 12, 12), account_id=acc2.id, notes="Dividen/Tarik")

    goal = svc.create_financial_goal(name="Liburan Bali", category="Liburan", target_amount=5_000_000)
    svc.contribute_financial_goal(goal.id, amount=300_000, contribution_date=date(2026, 12, 13), account_id=acc1.id, notes="Nabung Bali")

    liab = svc.create_wealth_liability(
        liability_group="long_term",
        category="KPR",
        name="KPR Rumah",
        remaining_amount=10_000_000,
    )
    svc.pay_wealth_liability(liab.id, amount=500_000, payment_date=date(2026, 12, 14), account_id=acc1.id, notes="Cicil KPR")

    all_resp = client.get("/api/transactions", params={"year": 2026, "month": 12})
    assert all_resp.status_code == 200
    data = all_resp.json()
    assert data["totals"]["daily_expense"] == 50_000
    assert data["totals"]["non_daily_expense"] == 0
    assert data["totals"]["core_budget_expense"] == 50_000
    assert data["totals"]["wealth_flow_total"] == 2_000_000

    badges = {it["badge_label"]: it for it in data["items"] if it["entry_kind"] == "wealth_flow"}
    assert set(badges.keys()) == {"Investasi", "Tarik Aset", "Setor Target", "Bayar Utang"}
    assert badges["Investasi"]["direction_sign"] == "-"
    assert badges["Tarik Aset"]["direction_sign"] == "+"
    assert badges["Setor Target"]["direction_sign"] == "-"
    assert badges["Bayar Utang"]["direction_sign"] == "-"

    # Filter account_id = acc2 hanya menampilkan Tarik Aset
    acc2_resp = client.get("/api/transactions", params={"year": 2026, "month": 12, "account_id": acc2.id})
    acc2_items = acc2_resp.json()["items"]
    assert len(acc2_items) == 1
    assert acc2_items[0]["badge_label"] == "Tarik Aset"

    # Filter search
    search_resp = client.get("/api/transactions", params={"year": 2026, "month": 12, "search": "Bali"})
    search_items = search_resp.json()["items"]
    assert len(search_items) == 1
    assert search_items[0]["badge_label"] == "Setor Target"

    # Filter kind=settlement mencakup Bayar Utang kekayaan
    settle_resp = client.get("/api/transactions", params={"year": 2026, "month": 12, "kind": "settlement"})
    settle_items = settle_resp.json()["items"]
    assert any(it["entity_type"] == "wealth_liability_payment" for it in settle_items)


def test_goal_linked_account_guard_and_pos_terkunci_label(tmp_path: Path) -> None:
    """contribute_financial_goal menolak dompet sumber == linked_account_id; label pos_terkunci menjadi Non-Harian."""
    client, svc, _ = _make_client(tmp_path, "goal_guard.db")
    acc_linked = svc.create_account(name="Tabungan Target", account_type="savings", initial_balance=3_000_000)
    acc_other = svc.create_account(name="BCA Harian", account_type="bank", initial_balance=2_000_000)

    goal = svc.create_financial_goal(
        name="Dana Darurat",
        category="Dana Darurat",
        target_amount=10_000_000,
        linked_account_id=acc_linked.id,
    )

    with pytest.raises(ValidationError, match="sudah terhubung langsung"):
        svc.contribute_financial_goal(
            goal.id,
            amount=500_000,
            contribution_date=date(2026, 12, 10),
            account_id=acc_linked.id,
        )

    api_bad = client.post(
        f"/api/wealth/goals/{goal.id}/contribute",
        json={"amount": 500_000, "contribution_date": "2026-12-10", "account_id": acc_linked.id},
    )
    assert api_bad.status_code == 422
    assert "sudah terhubung langsung" in api_bad.json()["detail"]

    # Dompet sumber berbeda diperbolehkan
    ok_res = svc.contribute_financial_goal(
        goal.id,
        amount=500_000,
        contribution_date=date(2026, 12, 10),
        account_id=acc_other.id,
    )
    assert ok_res["contribution"].account_id == acc_other.id

    # Label pos_terkunci di serializer menjadi Non-Harian sementara backend tetap menerima nilai lama
    tpl = svc.create_recurring_template(
        name="Tagihan Lama",
        tx_type="pos_terkunci",
        amount=250_000,
        category_id=svc.list_categories(active_only=True)[0].id,
        account_id=acc_other.id,
        due_day=5,
    )
    ser = serialize_recurring_template(tpl)
    assert ser["tx_type"] == "pos_terkunci"
    assert ser["tx_type_label"] == "Non-Harian"


def test_seabank_ceil_rupiah_h1_historical_balance_and_sheets_roundtrip(tmp_path: Path) -> None:
    """Uji ceil_rupiah (183,94... -> 184), basis saldo akhir H-1, penolakan round_nearest, & roundtrip Sheets TAB_WEALTH."""
    # round_nearest tetap ditolak validator
    with pytest.raises(ValidationError):
        validate_account_automation_rules(
            interest_enabled=True,
            interest_rate_pa=2.5,
            interest_frequency="daily",
            interest_day=1,
            interest_day_count=365,
            interest_rounding="round_nearest",
            interest_start_date="2026-12-01",
            interest_tax_mode="auto_id_7_5m",
            interest_tax_rate=0,
            admin_fee_enabled=False,
            monthly_admin_fee=0,
            admin_fee_day=1,
            admin_fee_affects_budget=False,
        )

    _, svc, _ = _make_client(tmp_path, "seabank.db")
    seabank = svc.create_account(name="SeaBank", account_type="savings", initial_balance=2_685_605)
    bca = svc.create_account(name="BCA Sumber", account_type="bank", initial_balance=10_000_000)

    svc.update_account_automation_rules(
        seabank.id,
        interest_enabled=True,
        interest_rate_pa=2.5,
        interest_frequency="daily",
        interest_day=1,
        interest_day_count=365,
        interest_rounding="ceil_rupiah",
        interest_start_date="2026-12-10",
        interest_tax_mode="auto_id_7_5m",
        interest_tax_rate=0,
        admin_fee_enabled=False,
    )
    acc_sb = svc.account_repo.get_by_id(seabank.id)
    assert acc_sb is not None
    # 2.685.605 * 2,5% / 365 = 183,9455... -> ceil_rupiah = 184
    _, _, net_d = compute_interest_amounts(acc_sb, Decimal("2685605.00"), period="daily")
    assert net_d == Decimal("184.00")

    # Transfer masuk +5.000.000 pada 2026-12-10: TIDAK boleh membesarkan bunga tanggal 2026-12-10, baru masuk 2026-12-11
    svc.record_transfer(
        transfer_date=date(2026, 12, 10),
        from_account_id=bca.id,
        to_account_id=seabank.id,
        amount=5_000_000,
        notes="Top up SeaBank",
    )
    res = svc.run_account_automation(as_of_date=date(2026, 12, 11), account_id=seabank.id)
    assert res["interest_created"] == 2

    logs = {
        lg.effective_date: lg
        for lg in svc.list_account_automation_logs(account_id=seabank.id)
        if lg.rule_type == "interest"
    }
    log_d1 = logs[date(2026, 12, 10)]
    log_d2 = logs[date(2026, 12, 11)]
    assert Decimal(str(log_d1.base_balance)) == Decimal("2685605.00")
    assert Decimal(str(log_d1.net_amount)) == Decimal("184.00")
    assert Decimal(str(log_d1.tax_amount)) == Decimal("0.00")

    # Hari 2 memakai EOD 2026-12-10 = 2.685.605 + 5.000.000 + 184 = 7.685.789 (> Rp7,5jt -> pajak 20%)
    expected_basis_d2 = Decimal("7685789.00")
    assert Decimal(str(log_d2.base_balance)) == expected_basis_d2
    assert Decimal(str(log_d2.tax_amount)) > Decimal("0.00")

    # Roundtrip Google Sheets TAB_WEALTH untuk wealth_liability_payments
    liab = svc.create_wealth_liability(
        liability_group="short_term",
        category="Kartu Kredit",
        name="CC BCA",
        remaining_amount=1_000_000,
    )
    svc.pay_wealth_liability(
        liab.id,
        amount=250_000,
        payment_date=date(2026, 12, 11),
        account_id=bca.id,
        notes="Cicilan CC",
    )
    bca_bal_before = Decimal(str(svc.account_repo.get_by_id(bca.id).current_balance))

    payload = _build_sheet_payloads(svc, as_of_date=date(2026, 12, 11), tabs=(TAB_WEALTH,))
    parsed = _parse_wealth_sheet_full([[str(c) for c in row] for row in payload[TAB_WEALTH]])
    assert len(parsed["liability_payments"]) == 1
    assert parsed["liability_payments"][0]["liability_name"] == "CC BCA"
    assert parsed["liability_payments"][0]["amount"] == 250_000

    # Push -> Pull ke DB baru tanpa double-subtract remaining_amount
    fake_ss = _FakeSpreadsheet()
    push_res = push_to_sheets(
        svc,
        as_of_date=date(2026, 12, 11),
        spreadsheet=fake_ss,
        reason="manual_push",
    )
    assert push_res["synced"] is True
    db2 = tmp_path / "seabank_pull.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    pull_res = pull_from_sheets(
        svc2,
        db_path=db2,
        as_of_date=date(2026, 12, 11),
        spreadsheet=fake_ss,
    )
    assert pull_res["synced"] is True

    svc2_reloaded = BudgetControlService.from_sqlite(db2)
    liabs2 = svc2_reloaded.list_wealth_liabilities()
    assert len(liabs2) == 1
    assert liabs2[0].remaining_amount == 750_000
    pays2 = svc2_reloaded.list_wealth_liability_payments()
    assert len(pays2) == 1
    assert pays2[0].amount == 250_000
    bca2 = next(a for a in svc2_reloaded.list_accounts(active_only=False) if a.name == "BCA Sumber")
    assert Decimal(str(bca2.current_balance)) == bca_bal_before
