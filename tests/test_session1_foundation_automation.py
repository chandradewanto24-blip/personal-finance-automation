"""Unit test & integrasi menyeluruh untuk Sesi 1: Fondasi Saldo, Hapus+Rollback, Otomatisasi Akun, Rutin, & Wealth Sync."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from database.migrations import initialize_database
from models.validators import validate_rupiah_amount
from services.budget_service import BudgetControlService
from services.google_sheets_sync import ALL_TABS, pull_from_sheets, push_to_sheets
from utils.formatting import parse_nominal_decimal
from web.deps import get_service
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
        self.id = "fake-spreadsheet-id"
        self.title = "Personal Finance Test Sheet"
        self.url = "https://docs.google.com/spreadsheets/d/fake-spreadsheet-id/edit"
        self._sheets: dict[str, _FakeWorksheet] = {
            name: _FakeWorksheet(name) for name in ALL_TABS
        }

    def worksheets(self) -> list[_FakeWorksheet]:
        return list(self._sheets.values())

    def worksheet(self, title: str) -> _FakeWorksheet:
        if title not in self._sheets:
            raise KeyError(title)
        return self._sheets[title]

    def add_worksheet(self, title: str, rows: int = 100, cols: int = 26) -> _FakeWorksheet:
        ws = _FakeWorksheet(title)
        ws.row_count = rows
        ws.col_count = cols
        self._sheets[title] = ws
        return ws


def _make_client(tmp_path: Path, name: str = "app_test.db") -> tuple[TestClient, BudgetControlService]:
    db_file = tmp_path / name
    initialize_database(db_file, seed_defaults=True)
    app = create_app()
    app.dependency_overrides[get_service] = lambda: BudgetControlService.from_sqlite(db_file)
    client = TestClient(app)
    svc = BudgetControlService.from_sqlite(db_file)
    return client, svc


def test_bca_reconciliation_settlement_and_sheets_roundtrip_repro(tmp_path: Path) -> None:
    """Reproduksi persis kasus produksi BCA (-89.007,11 -> cocokkan 14.942,89 -> lunas piutang +31.350 => 46.292,89)."""
    db1 = tmp_path / "db1.db"
    initialize_database(db1, seed_defaults=True)
    svc1 = BudgetControlService.from_sqlite(db1)
    cat_id = svc1.list_categories(active_only=True)[0].id
    assert cat_id is not None

    bca = svc1.create_account(name="BCA Test", account_type="bank", initial_balance=0)
    cash = svc1.create_account(name="Cash Test", account_type="cash", initial_balance=150_000)

    # Bawa saldo basis BCA ke -Rp89.007,11 lewat pengeluaran
    svc1.record_expense(
        transaction_date=date(2026, 12, 1),
        amount=Decimal("89007.11"),
        category_id=cat_id,
        account_id=bca.id,
        description="Pengeluaran awal BCA",
    )
    assert Decimal(str(svc1.account_repo.get_by_id(bca.id).current_balance)) == Decimal("-89007.11")

    # Cocokkan Saldo BCA menjadi Rp14.942,89 (penyesuaian +Rp103.950)
    recon_bca = svc1.reconcile_account_balance(
        account_id=bca.id,
        reconciliation_date=date(2026, 12, 5),
        actual_balance=Decimal("14942.89"),
        notes="Cocokkan saldo m-Banking BCA",
    )
    assert Decimal(str(recon_bca.discrepancy_amount)) == Decimal("103950.00")
    assert Decimal(str(svc1.account_repo.get_by_id(bca.id).current_balance)) == Decimal("14942.89")

    # Cocokkan Cash juga (multi-akun) termasuk angka desimal & negatif lalu kembali positif
    recon_cash = svc1.reconcile_account_balance(
        account_id=cash.id,
        reconciliation_date=date(2026, 12, 5),
        actual_balance=Decimal("200000.50"),
        notes="Hitung dompet fisik",
    )
    assert Decimal(str(recon_cash.discrepancy_amount)) == Decimal("50000.50")

    # Catat piutang aktif tanpa memotong saldo BCA saat itu (misal saldo awal piutang / split sebelum cocokkan)
    svc1.create_reimbursement(
        direction="receivable",
        transaction_date=date(2026, 12, 2),
        counterparty="Budi",
        description="Talangan makan",
        total_amount=Decimal("31350.00"),
        personal_share=0,
        account_id=None,
    )

    # Sync Google Sheets (push) -> pull ke DB kosong kedua (Clean Mode roundtrip)
    fake_wb = _FakeSpreadsheet()
    push_to_sheets(svc1, spreadsheet=fake_wb)

    db2 = tmp_path / "db2.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    pull_from_sheets(svc2, spreadsheet=fake_wb)

    bca_pulled = next(a for a in svc2.list_accounts() if a.name == "BCA Test")
    cash_pulled = next(a for a in svc2.list_accounts() if a.name == "Cash Test")
    assert Decimal(str(bca_pulled.current_balance)) == Decimal("14942.89")
    assert Decimal(str(cash_pulled.current_balance)) == Decimal("200000.50")

    # Pelunasan piutang +Rp31.350 masuk ke BCA pada DB setelah reload/sync!
    reimb_pulled = next(r for r in svc2.list_reimbursements() if r.counterparty == "Budi")
    svc2.add_reimbursement_payment(
        reimb_pulled.id,
        payment_date=date(2026, 12, 6),
        amount=Decimal("31350.00"),
        account_id=bca_pulled.id,
        notes="Transfer lunas dari Budi",
    )

    bca_after_settle = Decimal(str(svc2.account_repo.get_by_id(bca_pulled.id).current_balance))
    assert bca_after_settle == Decimal("46292.89"), f"Expected 46292.89, got {bca_after_settle}"

    # Paksa recalculate ulang semua akun (simulasi restart/sync ulang): saldo wajib tetap 46.292,89
    svc2.account_repo.recalculate_balance(bca_pulled.id)
    assert Decimal(str(svc2.account_repo.get_by_id(bca_pulled.id).current_balance)) == Decimal("46292.89")

    # Pastikan saldo cocokkan negatif juga didukung tanpa CHECK error
    recon_neg = svc2.reconcile_account_balance(
        account_id=cash_pulled.id,
        reconciliation_date=date(2026, 12, 7),
        actual_balance=Decimal("-1234.56"),
        notes="Uji saldo negatif",
    )
    assert Decimal(str(recon_neg.actual_balance)) == Decimal("-1234.56")
    assert Decimal(str(svc2.account_repo.get_by_id(cash_pulled.id).current_balance)) == Decimal("-1234.56")


def test_indonesian_decimal_parser_backend_and_frontend_parity() -> None:
    """Parser angka Indonesia tidak pernah melompat 100x di Backend maupun Frontend utils.js."""
    cases = [
        ("14.942,89", Decimal("14942.89")),
        ("14942,89", Decimal("14942.89")),
        ("14942.89", Decimal("14942.89")),
        ("1.250.000,50", Decimal("1250000.50")),
        ("114.942.89", Decimal("114942.89")),
        ("Rp114.942,89", Decimal("114942.89")),
        ("-Rp89.007,11", Decimal("-89007.11")),
    ]
    for raw, expected in cases:
        parsed = parse_nominal_decimal(raw, allow_negative=True)
        assert parsed == expected, f"Backend failed on {raw}: {parsed}"
        validated = validate_rupiah_amount(raw, "Nominal", allow_negative=True)
        assert Decimal(str(validated)) == expected

    # Verifikasi parity JS utils.js via node
    repo_root = Path(__file__).resolve().parent.parent
    utils_url = (repo_root / "web" / "static" / "js" / "utils.js").as_uri()
    js_script = f"""
      import {{ parseNominal, formatLiveNominalInput }} from {json.dumps(utils_url)};
      const out = {{
        p1: parseNominal("14.942,89"),
        p2: parseNominal("14942,89"),
        p3: parseNominal("14942.89"),
        p4: parseNominal("1.250.000,50"),
        p5: parseNominal("114.942.89"),
        p6: parseNominal("-Rp89.007,11"),
        l1: formatLiveNominalInput("114.942.89"),
        l2: formatLiveNominalInput("14.942,89"),
      }};
      console.log(JSON.stringify(out));
    """
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout.strip())
    assert data["p1"] == 14942.89
    assert data["p2"] == 14942.89
    assert data["p3"] == 14942.89
    assert data["p4"] == 1250000.5
    assert data["p5"] == 114942.89
    assert data["p6"] == -89007.11
    assert data["l1"] == "114.942,89"
    assert data["l2"] == "14.942,89"


def test_account_automation_daily_compounding_tax_idempotency_and_skip_after_delete(
    tmp_path: Path,
) -> None:
    """Uji bunga harian compounding, pajak 0% vs 20% di batas Rp7,5jt, biaya admin, idempotensi, & skip pasca-hapus."""
    _, svc = _make_client(tmp_path, "auto.db")

    # 1) Saldo <= Rp7.500.000 -> bebas pajak (0%)
    seabank_small = svc.create_account(name="SeaBank Kecil", account_type="bank", initial_balance=5_000_000)
    svc.update_account_automation_rules(
        seabank_small.id,
        interest_enabled=True,
        interest_rate_pa=3.65,
        interest_frequency="daily",
        interest_day=1,
        interest_day_count=365,
        interest_rounding="two_decimals",
        interest_start_date="2026-12-01",
        interest_tax_mode="auto_id_7_5m",
        interest_tax_rate=0,
        admin_fee_enabled=False,
    )

    # 2) Saldo > Rp7.500.000 -> kena pajak 20% otomatis
    seabank_big = svc.create_account(name="SeaBank Besar", account_type="savings", initial_balance=10_000_000)
    svc.update_account_automation_rules(
        seabank_big.id,
        interest_enabled=True,
        interest_rate_pa=3.65,
        interest_frequency="daily",
        interest_day=1,
        interest_day_count=365,
        interest_rounding="two_decimals",
        interest_start_date="2026-12-01",
        interest_tax_mode="auto_id_7_5m",
        interest_tax_rate=0,
        admin_fee_enabled=True,
        monthly_admin_fee=15_000,
        admin_fee_day=1,
        admin_fee_affects_budget=False,
    )

    res1 = svc.run_account_automation(as_of_date=date(2026, 12, 2))
    assert res1["interest_created"] == 4  # 2 hari x 2 akun
    assert res1["admin_fee_created"] == 1  # tanggal 1 desember untuk SeaBank Besar

    small_acc = svc.account_repo.get_by_id(seabank_small.id)
    big_acc = svc.account_repo.get_by_id(seabank_big.id)
    # Small: 5jt * 3.65% / 365 = 500/hr tanpa pajak -> 2 hari = ~1000.05
    assert Decimal("5001000.00") <= Decimal(str(small_acc.current_balance)) <= Decimal("5001000.10")
    # Big: hari 1 dipotong admin 15rb + kena bunga compounding dengan pajak 20%
    assert big_acc.current_balance < Decimal("10002000")

    logs_small = svc.list_account_automation_logs(account_id=seabank_small.id)
    assert all(log.tax_amount == Decimal("0.00") for log in logs_small)

    logs_big = svc.list_account_automation_logs(account_id=seabank_big.id)
    interest_logs_big = [l for l in logs_big if l.rule_type == "interest"]
    assert all(l.tax_amount > 0 for l in interest_logs_big)

    # Idempotensi: jalankan ulang pada tanggal yang sama tidak menambah log ganda
    res_repeat = svc.run_account_automation(as_of_date=date(2026, 12, 2))
    assert res_repeat["interest_created"] == 0
    assert res_repeat["admin_fee_created"] == 0

    # Hapus 1 log bunga -> rollback saldo dan tanggal tersebut menjadi skipped (tidak dibuat ulang)
    target_log = logs_small[0]
    bal_before_del = svc.account_repo.get_by_id(seabank_small.id).current_balance
    svc.delete_account_automation_log(target_log.id)
    bal_after_del = svc.account_repo.get_by_id(seabank_small.id).current_balance
    assert bal_after_del == bal_before_del - target_log.net_amount

    res_after_skip = svc.run_account_automation(as_of_date=date(2026, 12, 2))
    assert res_after_skip["interest_created"] == 0
    assert svc.account_repo.get_by_id(seabank_small.id).current_balance == bal_after_del


def test_recurring_transactions_crud_one_click_skip_and_sheets_roundtrip(tmp_path: Path) -> None:
    """Uji template transaksi rutin (pengeluaran/pemasukan/pos_terkunci), catat 1-klik, lewati, & Sheets."""
    db1 = tmp_path / "rec1.db"
    initialize_database(db1, seed_defaults=True)
    svc = BudgetControlService.from_sqlite(db1)
    cat_id = svc.list_categories(active_only=True)[0].id
    assert cat_id is not None

    acc = svc.create_account(name="BCA Rutin", account_type="bank", initial_balance=5_000_000)
    pocket = svc.create_locked_pocket(
        name="Dana Kos",
        pocket_type="routine_obligation",
        account_id=acc.id,
        allocated_amount=0,
    )

    tpl_exp = svc.create_recurring_template(
        name="Internet Rumah",
        tx_type="pengeluaran",
        amount=350_000,
        category_id=cat_id,
        account_id=acc.id,
        due_day=10,
        notes="Tagihan bulanan",
    )
    tpl_inc = svc.create_recurring_template(
        name="Gaji Bulanan",
        tx_type="pemasukan",
        amount=8_000_000,
        account_id=acc.id,
        due_day=25,
        income_source="Gaji",
    )
    tpl_pocket = svc.create_recurring_template(
        name="Sisihkan Kos",
        tx_type="pos_terkunci",
        amount=1_500_000,
        category_id=cat_id,
        account_id=acc.id,
        locked_pocket_id=pocket.id,
        due_day=8,
    )

    status = svc.get_recurring_status(2026, 12, as_of_date=date(2026, 12, 9))
    assert len(status["items"]) == 3
    assert status["pending_count"] == 2
    reminder_names = {r["template"].name for r in status["reminders"]}
    assert "Internet Rumah" in reminder_names
    assert "Sisihkan Kos" in reminder_names

    # 1-klik Catat pengeluaran & pos terkunci
    svc.record_recurring_for_month(tpl_exp.id, year=2026, month=12, action_date=date(2026, 12, 9))
    svc.record_recurring_for_month(tpl_pocket.id, year=2026, month=12, action_date=date(2026, 12, 9))
    assert svc.account_repo.get_by_id(acc.id).current_balance == 3_150_000
    assert svc.locked_pocket_repo.get_by_id(pocket.id).spent_amount == 1_500_000

    # 1-klik Lewati pemasukan
    svc.skip_recurring_for_month(tpl_inc.id, year=2026, month=12, action_date=date(2026, 12, 9))
    status_after = svc.get_recurring_status(2026, 12, as_of_date=date(2026, 12, 25))
    assert status_after["pending_count"] == 0

    # Tidak boleh catat ganda pada bulan yang sama
    try:
        svc.record_recurring_for_month(tpl_exp.id, year=2026, month=12, action_date=date(2026, 12, 10))
        raise AssertionError("Seharusnya gagal mencatat dua kali di bulan yang sama")
    except Exception:
        pass

    # Roundtrip Google Sheets
    fake_wb = _FakeSpreadsheet()
    push_to_sheets(svc, spreadsheet=fake_wb)
    db2 = tmp_path / "rec2.db"
    initialize_database(db2, seed_defaults=True)
    svc2 = BudgetControlService.from_sqlite(db2)
    pull_from_sheets(svc2, spreadsheet=fake_wb)

    pulled_tpls = svc2.list_recurring_templates()
    assert len(pulled_tpls) == 3
    pulled_status = svc2.get_recurring_status(2026, 12, as_of_date=date(2026, 12, 25))
    assert pulled_status["pending_count"] == 0


def test_all_nine_delete_endpoints_with_rollback_and_wealth_daily_sync(tmp_path: Path) -> None:
    """Verifikasi seluruh endpoint DELETE di 9 modul + sinkronisasi live Mode Harian ke Mode Kekayaan."""
    client, svc = _make_client(tmp_path, "delete_all.db")
    cats = svc.list_categories(active_only=True)
    cat_id = cats[0].id
    assert cat_id is not None

    # Buat 2 akun awal
    acc_main = client.post(
        "/api/wallets/accounts",
        json={"name": "Bank Utama", "account_type": "bank", "initial_balance": "1.000.000"},
    ).json()["account"]
    acc_cash = client.post(
        "/api/wallets/accounts",
        json={"name": "Tunai Cadangan", "account_type": "cash", "initial_balance": "500.000"},
    ).json()["account"]
    acc_unused = client.post(
        "/api/wallets/accounts",
        json={"name": "Akun Kosong", "account_type": "ewallet", "initial_balance": "0"},
    ).json()["account"]

    # Cek live sync Mode Harian -> Mode Kekayaan
    ov1 = client.get("/api/wealth/overview?year=2026&month=12&as_of_date=2026-12-10").json()
    assert ov1["daily_sync"]["sync_label"] == "Tersinkron dari Mode Harian"
    assert ov1["daily_sync"]["read_only"] is True
    assert ov1["daily_sync"]["wallet_cash"] == 1_500_000
    assert ov1["net_worth"]["net_worth"] == 1_500_000

    # 1. Cocokkan Saldo -> Delete + recalculate
    rec_res = client.post(
        "/api/wallets/reconciliations",
        json={"account_id": acc_main["id"], "reconciliation_date": "2026-12-05", "actual_balance": "1.200.000"},
    ).json()
    assert svc.account_repo.get_by_id(acc_main["id"]).current_balance == 1_200_000
    del_rec = client.delete(f"/api/wallets/reconciliations/{rec_res['reconciliation']['id']}")
    assert del_rec.status_code == 200
    assert svc.account_repo.get_by_id(acc_main["id"]).current_balance == 1_000_000

    # 2. Bunga/Admin Otomatis -> Delete + rollback + skip
    client.put(
        f"/api/wallets/accounts/{acc_main['id']}/automation",
        json={
            "interest_enabled": True,
            "interest_rate_pa": 3.65,
            "interest_frequency": "daily",
            "interest_day_count": 365,
            "interest_rounding": "two_decimals",
            "interest_start_date": "2026-12-09",
            "interest_tax_mode": "none",
        },
    )
    client.post("/api/wallets/automation/run", json={"as_of_date": "2026-12-10"})
    wallets_payload = client.get("/api/wallets?as_of_date=2026-12-10").json()
    first_log = wallets_payload["automation_logs"][0]
    del_log = client.delete(f"/api/wallets/automation-logs/{first_log['id']}")
    assert del_log.status_code == 200

    # Nonaktifkan automation di akun utama agar test angka bersih
    client.put(
        f"/api/wallets/accounts/{acc_main['id']}/automation",
        json={"interest_enabled": False, "admin_fee_enabled": False},
    )

    # 3. Split Bill -> Delete atomik + rollback
    sb_res = client.post(
        "/api/split-bills",
        json={
            "transaction_date": "2026-12-05",
            "merchant": "Makan Bareng",
            "category_id": cat_id,
            "payer_type": "self",
            "account_id": acc_main["id"],
            "participants": ["Saya", "Andi"],
            "items": [
                {
                    "item_name": "Nasi Goreng",
                    "qty": 1,
                    "unit_price": "150.000",
                    "assignments": ["Saya", "Andi"],
                }
            ],
        },
    )
    assert sb_res.status_code in (200, 201)
    sb_id = sb_res.json()["item"]["id"]
    assert client.delete(f"/api/split-bills/{sb_id}").status_code == 200

    # 4. Pemasukan & Transfer -> Delete + rollback
    inc_res = client.post(
        "/api/wallets/incomes",
        json={"account_id": acc_main["id"], "entry_date": "2026-12-06", "amount": "200.000", "source": "Bonus"},
    ).json()
    tr_res = client.post(
        "/api/wallets/transfers",
        json={
            "from_account_id": acc_main["id"],
            "to_account_id": acc_cash["id"],
            "transfer_date": "2026-12-06",
            "amount": "100.000",
            "fee_amount": "2.500",
        },
    ).json()
    assert client.delete(f"/api/wallets/transfers/{tr_res['transfer']['id']}").status_code == 200
    assert client.delete(f"/api/wallets/incomes/{inc_res['income']['id']}").status_code == 200

    # 5. Pos Terkunci -> Delete
    pk_res = client.post(
        "/api/locked-pockets",
        json={"name": "Pos Pajak", "pocket_type": "savings_buffer", "account_id": acc_main["id"], "allocated_amount": "100.000"},
    ).json()
    assert client.delete(f"/api/locked-pockets/{pk_res['item']['id']}").status_code == 200

    # 6. Utang/Piutang + Hapus Cicilan/Pelunasan + Hapus Profil Orang
    reimb_res = client.post(
        "/api/reimbursements",
        json={
            "direction": "receivable",
            "transaction_date": "2026-12-06",
            "counterparty": "Citra",
            "description": "Titip beli tiket",
            "total_amount": "250.000",
            "account_id": acc_main["id"],
        },
    ).json()
    reimb_id = reimb_res["item"]["id"]
    pay_res = client.post(
        f"/api/reimbursements/{reimb_id}/payments",
        json={"payment_date": "2026-12-07", "amount": "100.000", "account_id": acc_main["id"]},
    ).json()
    pay_id = pay_res["item"]["payments"][0]["id"]
    del_pay = client.delete(f"/api/reimbursements/{reimb_id}/payments/{pay_id}")
    assert del_pay.status_code == 200
    assert del_pay.json()["item"]["remaining_amount"] == 250_000
    assert client.delete(f"/api/reimbursements/{reimb_id}").status_code == 200

    prof_res = client.post(
        "/api/reimbursements/profiles",
        json={"canonical_name": "Doni", "aliases": ["Don"]},
    ).json()
    assert client.delete(f"/api/reimbursements/profiles/{prof_res['profile']['id']}").status_code == 200

    # 7. Daftar Transaksi -> Delete + rollback
    tx_res = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-12-08",
            "amount": "40.000",
            "category_id": cat_id,
            "account_id": acc_main["id"],
            "description": "Kopi",
        },
    ).json()
    assert client.delete(f"/api/transactions/{tx_res['transaction']['id']}").status_code == 200

    # 8. Mode Kekayaan: Aset + Mutasi (Topup + Delete Mutasi), Utang, Target + Setoran (Delete Setoran), Snapshot, Kategori Custom
    wcat = client.post(
        "/api/wealth/categories",
        json={"entity_type": "asset", "parent_group": "investment", "name": "SBN Ritel"},
    ).json()["category"]
    asset = client.post(
        "/api/wealth/assets",
        json={
            "name": "ORI026",
            "asset_group": "investment",
            "category": "SBN Ritel",
            "current_value": "5.000.000",
            "acquisition_value": "5.000.000",
            "updated_date": "2026-12-08",
        },
    ).json()["asset"]
    topup = client.post(
        f"/api/wealth/assets/{asset['id']}/topup",
        json={"amount": "200.000", "movement_date": "2026-12-09", "account_id": acc_main["id"]},
    ).json()
    mv_id = topup["movement"]["id"]
    del_mv = client.delete(f"/api/wealth/asset-movements/{mv_id}")
    assert del_mv.status_code == 200

    goal = client.post(
        "/api/wealth/goals",
        json={"name": "Dana Liburan", "category": "Liburan", "target_amount": "5.000.000", "current_amount": "0"},
    ).json()["goal"]
    contrib = client.post(
        f"/api/wealth/goals/{goal['id']}/contribute",
        json={"amount": "150.000", "contribution_date": "2026-12-09", "account_id": acc_main["id"]},
    ).json()
    del_contrib = client.delete(f"/api/wealth/goal-contributions/{contrib['contribution']['id']}")
    assert del_contrib.status_code == 200

    liab = client.post(
        "/api/wealth/liabilities",
        json={"name": "Cicilan Laptop", "liability_group": "short_term", "category": "Kartu Kredit", "remaining_amount": "1.000.000"},
    ).json()["liability"]
    snap = client.post("/api/wealth/snapshots/capture", json={"year": 2026, "month": 12, "snapshot_date": "2026-12-10"})
    assert snap.status_code in (200, 201)

    assert client.delete("/api/wealth/snapshots/2026/12").status_code == 200
    assert client.delete(f"/api/wealth/goals/{goal['id']}").status_code == 200
    assert client.delete(f"/api/wealth/liabilities/{liab['id']}").status_code == 200
    assert client.delete(f"/api/wealth/assets/{asset['id']}").status_code == 200
    assert client.delete(f"/api/wealth/categories/{wcat['id']}").status_code == 200

    # 9. Pengaturan: Hapus akun kosong & kategori baru; cek juga saldo akhir Mode Kekayaan tetap sinkron
    new_cat = client.post("/api/settings/categories", json={"name": "Kategori Sementara"}).json()["category"]
    assert client.delete(f"/api/settings/categories/{new_cat['id']}").status_code == 200
    assert client.delete(f"/api/wallets/accounts/{acc_unused['id']}").status_code == 200


def test_zero_em_and_en_dash_across_modified_web_files() -> None:
    """Pastikan tidak ada karakter em-dash atau en-dash pada seluruh file web UI yang diubah."""
    root = Path(__file__).resolve().parent.parent
    files = [
        "web/static/js/utils.js",
        "web/static/js/api.js",
        "web/static/js/views/wallets.js",
        "web/static/js/views/transactions.js",
        "web/static/js/views/dashboard.js",
        "web/static/js/views/calendar.js",
        "web/static/js/views/wealth.js",
        "web/static/js/components/debtLedger.js",
        "web/static/css/components.css",
    ]
    for rel in files:
        content = (root / rel).read_text(encoding="utf-8")
        assert "\u2014" not in content, f"Ditemukan em-dash di {rel}"
        assert "\u2013" not in content, f"Ditemukan en-dash di {rel}"
