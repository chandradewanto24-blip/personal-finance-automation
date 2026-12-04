"""Pengujian Phase 2 Modul C — Smart Quick-Input Parser & CSV Batch Statement Auto-Importer."""

from __future__ import annotations

from datetime import date

from services.budget_service import BudgetControlService
from services.smart_parser import parse_indonesian_amount, parse_quick_input
from services.statement_importer import (
    commit_csv_import,
    detect_csv_columns,
    preview_csv_import,
)


def _setup_ledger_accounts(service: BudgetControlService):
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=5_000_000)
    mandiri = service.create_account(name="Bank Mandiri", account_type="bank", initial_balance=3_000_000)
    gopay = service.create_account(name="GoPay", account_type="ewallet", initial_balance=500_000)
    return bca, mandiri, gopay


def test_parse_indonesian_shorthand_amounts() -> None:
    """Memastikan shorthand nominal rupiah & angka 2 desimal (sen) dikonversi presisi."""
    assert parse_indonesian_amount("35rb") == 35_000
    assert parse_indonesian_amount("35.5rb") == 35_500
    assert parse_indonesian_amount("35,5ribu") == 35_500
    assert parse_indonesian_amount("45k") == 45_000
    assert parse_indonesian_amount("8.5jt") == 8_500_000
    assert parse_indonesian_amount("8,5juta") == 8_500_000
    assert parse_indonesian_amount("2m") == 2_000_000
    assert parse_indonesian_amount("2500") == 2_500
    assert parse_indonesian_amount("Rp125.000") == 125_000
    assert parse_indonesian_amount("1.250.000") == 1_250_000
    assert parse_indonesian_amount("745.142,89") == 745_142.89
    assert parse_indonesian_amount("745,142.89") == 745_142.89
    assert parse_indonesian_amount("745142.89") == 745_142.89
    assert parse_indonesian_amount("10.5") == 10.5
    assert parse_indonesian_amount("10.555") == 10_555
    assert parse_indonesian_amount("bukanangka") is None
    assert parse_indonesian_amount("10.555,555") is None
    assert parse_indonesian_amount("15000.555") is None


def test_smart_parser_handles_all_four_core_indonesian_examples(
    service: BudgetControlService,
) -> None:
    """Menguji 4 contoh utama Quick-Input: expense reguler, reward expense, income, dan transfer + admin."""
    bca, mandiri, gopay = _setup_ledger_accounts(service)
    cats = service.list_categories(active_only=True)
    accs = service.list_accounts(active_only=True)
    ref = date(2026, 11, 15)

    # 1. "makan siang 35rb bca"
    p1 = parse_quick_input("makan siang 35rb bca", categories=cats, accounts=accs, reference_date=ref)
    assert p1.kind == "expense"
    assert p1.amount == 35_000
    assert p1.account_id == bca.id
    assert p1.category_name == "Makanan & Minuman"
    assert p1.is_reward is False
    assert p1.is_ready is True

    # 2. "kopi 45k reward gopay"
    p2 = parse_quick_input("kopi 45k reward gopay", categories=cats, accounts=accs, reference_date=ref)
    assert p2.kind == "expense"
    assert p2.amount == 45_000
    assert p2.account_id == gopay.id
    assert p2.is_reward is True
    assert p2.category_name == "Reward Pribadi"
    assert p2.is_ready is True

    # 3. "gaji bulanan 8.5jt mandiri"
    p3 = parse_quick_input("gaji bulanan 8.5jt mandiri", categories=cats, accounts=accs, reference_date=ref)
    assert p3.kind == "income"
    assert p3.amount == 8_500_000
    assert p3.account_id == mandiri.id
    assert p3.income_source == "Gaji Bulanan"
    assert p3.is_ready is True

    # 4. "tf bca ke gopay 200rb admin 2500"
    p4 = parse_quick_input(
        "tf bca ke gopay 200rb admin 2500", categories=cats, accounts=accs, reference_date=ref
    )
    assert p4.kind == "transfer"
    assert p4.from_account_id == bca.id
    assert p4.to_account_id == gopay.id
    assert p4.amount == 200_000
    assert p4.fee_amount == 2_500
    assert p4.is_ready is True

    # Tanggal relatif ("kemarin") dan eksplisit ("2026-11-10")
    p5 = parse_quick_input("kemarin grab 28rb gopay", categories=cats, accounts=accs, reference_date=ref)
    assert p5.entry_date == date(2026, 11, 14)
    assert p5.category_name == "Transportasi"
    assert p5.amount == 28_000


def test_csv_importer_dry_run_commit_auto_categorize_and_deduplication(
    service: BudgetControlService,
) -> None:
    """Dry-run tidak menulis ke DB; commit menyimpan & memperbarui saldo; impor ulang melewatkan 100% duplikat."""
    service.save_budget_period(year=2026, month=11, monthly_budget=3_000_000, default_daily_budget=100_000)
    bca, _, _ = _setup_ledger_accounts(service)
    assert bca.id is not None

    csv_data = "\n".join(
        [
            "Tanggal,Keterangan,Debit,Kredit",
            "2026-11-02,Kopi Kenangan Pagi,30.000,0",
            "2026-11-02,Kopi Kenangan Pagi,30.000,0",  # Dua pembelian kopi identik di hari sama -> keduanya valid!
            "2026-11-03,GoRide Komuter Kantor,25000.55,0",  # 2 angka sen valid
            "2026-11-04,Gaji Bulanan Perusahaan,0,8.500.000",
            "2026-11-05,Transaksi Format Tidak Valid,15000.555,0",  # >2 desimal wajib ditolak
        ]
    )

    # 1. Dry-run preview: nol penulisan ke database
    preview1 = preview_csv_import(csv_data, service=service, account_id=bca.id)
    assert preview1.ready_count == 4
    assert preview1.duplicate_count == 0
    assert preview1.error_count == 1
    assert preview1.total_ready_expense == 85_000.55
    assert preview1.total_ready_income == 8_500_000
    assert service.list_month_transactions(2026, 11) == []
    assert service.list_month_incomes(2026, 11) == []
    assert service.get_account(bca.id).current_balance == 5_000_000  # type: ignore[union-attr]

    # Verifikasi auto-kategorisasi
    by_row = {r.row_number: r for r in preview1.rows}
    assert by_row[2].category_name == "Makanan & Minuman"
    assert by_row[3].category_name == "Makanan & Minuman"
    assert by_row[2].idempotency_hash != by_row[3].idempotency_hash
    assert by_row[4].category_name == "Transportasi"
    assert by_row[4].amount == 25_000.55
    assert by_row[5].kind == "income" and by_row[5].income_source == "Gaji Bulanan"
    assert by_row[6].status == "error"

    # 2. Commit batch pertama
    commit1 = commit_csv_import(preview1, service=service)
    assert commit1.imported_expenses == 3
    assert commit1.imported_incomes == 1
    assert commit1.skipped_errors == 1
    assert commit1.skipped_duplicates == 0
    assert service.get_account(bca.id).current_balance == 5_000_000 + 8_500_000 - 85_000.55  # type: ignore[union-attr]

    # 3. Re-upload file CSV yang sama persis -> 4 baris siap sebelumnya kini terdeteksi 100% duplikat!
    preview2 = preview_csv_import(csv_data, service=service, account_id=bca.id)
    assert preview2.ready_count == 0
    assert preview2.duplicate_count == 4
    assert preview2.error_count == 1

    commit2 = commit_csv_import(preview2, service=service)
    assert commit2.imported_expenses == 0
    assert commit2.imported_incomes == 0
    assert commit2.skipped_duplicates == 4
    assert service.get_account(bca.id).current_balance == 5_000_000 + 8_500_000 - 85_000.55  # type: ignore[union-attr]


def test_csv_importer_single_amount_column_semicolon_and_closed_period_guard(
    service: BudgetControlService,
) -> None:
    """Mendukung pemisah titik koma (;), kolom tunggal Amount+Type, dan menolak baris pada periode tertutup."""
    service.save_budget_period(year=2026, month=10, monthly_budget=3_000_000, default_daily_budget=100_000)
    service.close_budget_period(2026, 10, confirmed=True, as_of_date=date(2026, 11, 5))
    bca = service.create_account(name="Bank BCA", account_type="bank", initial_balance=2_000_000)
    assert bca.id is not None

    csv_semicolon = "\n".join(
        [
            "Tgl;Uraian;Nominal;Tipe",
            "15/10/2026;Indomaret Periode Tertutup;45000;DB",
            "05/11/2026;Apotek Kimia Farma;60000;DB",
            "06/11/2026;Cashback Promo Bank;15000;CR",
        ]
    )

    mapping = detect_csv_columns(["Tgl", "Uraian", "Nominal", "Tipe"])
    assert mapping.date_col == "Tgl"
    assert mapping.description_col == "Uraian"
    assert mapping.amount_col == "Nominal"
    assert mapping.type_col == "Tipe"

    preview = preview_csv_import(csv_semicolon, service=service, account_id=bca.id)
    assert preview.delimiter == ";"
    assert preview.closed_period_count == 1
    assert preview.ready_count == 2

    res = commit_csv_import(preview, service=service)
    assert res.imported_expenses == 1
    assert res.imported_incomes == 1
    assert res.skipped_closed_period == 1
    assert service.list_month_transactions(2026, 10) == []
    assert service.get_account(bca.id).current_balance == 2_000_000 - 60_000 + 15_000  # type: ignore[union-attr]
