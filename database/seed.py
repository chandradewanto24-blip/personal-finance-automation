"""Generator dummy seed data yang aman (100% sintetis) dan utilitas reset DB dummy.

PENTING:
- Seluruh data di modul ini adalah data simulasi (dummy) generik.
- Tidak mengandung data finansial nyata, nomor rekening, kartu, maupun secret.
- Operasi reset hanya diizinkan pada file database dummy/development/test.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from config.settings import get_database_path, is_safe_dummy_db_path
from database.connection import SQLiteConnectionManager
from database.migrations import initialize_database
from models.domain import BudgetPeriod, Transaction
from repositories.sqlite_repositories import (
    SQLiteBudgetPeriodRepository,
    SQLiteCategoryRepository,
    SQLiteTransactionRepository,
)
from utils.date_utils import get_days_in_month, shift_year_month


def _build_healthy_completed_month_txs(
    year: int,
    month: int,
    cat_ids: dict[str, int],
) -> list[Transaction]:
    """Menyusun transaksi dummy satu bulan penuh dengan KPI sehat & reward eligible.

    Skenario yang tercakup dalam bulan ini:
    - Hari tanpa pengeluaran (Rp0): tanggal 2, 9, 16, 23
    - Hari di bawah daily budget (< Rp100.000): mayoritas hari
    - Hari tepat pada daily budget (Rp100.000): tanggal 5 dan 19
    - Hari overspending memicu defisit sementara: tanggal 3 (Rp260.000 -> closing -Rp30.000)
    - Pemulihan dari negative rollover ke positive rollover: tanggal 4 (Rp50.000)
    - Beragam kategori dan minggu kalender penuh + partial week
    """
    days_in_month = get_days_in_month(year, month)

    # Jadwal pola dummy: (day, list of (category_name, amount, description))
    explicit_schedule: dict[int, list[tuple[str, int, str]]] = {
        1: [
            ("Makanan & Minuman", 45_000, "Sarapan dan makan siang harian (dummy)"),
            ("Transportasi", 25_000, "Tiket komuter pulang pergi (dummy)"),
        ],  # total 70.000 -> closing +30.000
        2: [],  # Hari tanpa pengeluaran (Rp0) -> closing +130.000
        3: [
            ("Tagihan & Utilitas", 190_000, "Tagihan listrik dan internet bulanan (dummy)"),
            ("Makanan & Minuman", 70_000, "Makan bersama akhir pekan (dummy)"),
        ],  # total 260.000 vs available 230.000 -> OVERSPENDING! closing -30.000
        4: [
            ("Makanan & Minuman", 35_000, "Bekal masak rumahan (dummy)"),
            ("Transportasi", 15_000, "Transportasi lokal (dummy)"),
        ],  # total 50.000 vs available 70.000 -> pulih ke closing +20.000
        5: [
            ("Kebutuhan Harian", 60_000, "Belanja bahan dapur mingguan (dummy)"),
            ("Makanan & Minuman", 40_000, "Makan siang dan buah potong (dummy)"),
        ],  # total 100.000 -> TEPAT PADA DAILY BUDGET! closing +20.000
        6: [
            ("Makanan & Minuman", 55_000, "Makan harian kantin (dummy)"),
            ("Transportasi", 20_000, "Angkutan umum harian (dummy)"),
        ],
        7: [
            ("Kesehatan", 45_000, "Vitamin dan suplemen harian (dummy)"),
            ("Makanan & Minuman", 35_000, "Makan malam sederhana (dummy)"),
        ],
        8: [
            ("Makanan & Minuman", 50_000, "Makan harian dan kopi (dummy)"),
            ("Kebutuhan Harian", 30_000, "Perlengkapan kebersihan rumah (dummy)"),
        ],
        9: [],  # Hari tanpa pengeluaran (Rp0)
        10: [
            ("Makanan & Minuman", 45_000, "Sarapan dan makan siang (dummy)"),
            ("Transportasi", 25_000, "Tiket komuter harian (dummy)"),
        ],
        11: [
            ("Pendidikan & Pengembangan", 75_000, "Langganan materi belajar daring (dummy)"),
            ("Makanan & Minuman", 20_000, "Camilan sore (dummy)"),
        ],
        12: [
            ("Kebutuhan Harian", 55_000, "Belanja sayuran dan lauk mingguan (dummy)"),
            ("Makanan & Minuman", 30_000, "Makan malam rumahan (dummy)"),
        ],
        13: [
            ("Makanan & Minuman", 45_000, "Makan harian (dummy)"),
            ("Transportasi", 20_000, "Transportasi komuter (dummy)"),
        ],
        14: [
            ("Hiburan & Gaya Hidup", 85_000, "Tiket bioskop akhir pekan (dummy)"),
            ("Makanan & Minuman", 50_000, "Makan malam bersama teman (dummy)"),
        ],  # 135.000 (> base 100k, tetapi masih dalam buffer -> tetap adherent!)
        15: [
            ("Makanan & Minuman", 40_000, "Makan harian sederhana (dummy)"),
            ("Transportasi", 20_000, "Transportasi lokal (dummy)"),
        ],
        16: [],  # Hari tanpa pengeluaran (Rp0)
        17: [
            ("Makanan & Minuman", 50_000, "Makan siang dan makan malam (dummy)"),
            ("Transportasi", 25_000, "Tiket komuter harian (dummy)"),
        ],
        18: [
            ("Kebutuhan Harian", 65_000, "Isi ulang air minum dan kebutuhan dapur (dummy)"),
            ("Makanan & Minuman", 25_000, "Sarapan ringan (dummy)"),
        ],
        19: [
            ("Tagihan & Utilitas", 60_000, "Paket data seluler bulanan (dummy)"),
            ("Makanan & Minuman", 40_000, "Makan harian (dummy)"),
        ],  # total 100.000 -> TEPAT PADA DAILY BUDGET!
        20: [
            ("Makanan & Minuman", 50_000, "Makan harian (dummy)"),
            ("Transportasi", 20_000, "Transportasi umum (dummy)"),
        ],
        21: [
            ("Kesehatan", 55_000, "Klinik kesehatan ringan dan obat (dummy)"),
            ("Makanan & Minuman", 30_000, "Makan malam (dummy)"),
        ],
        22: [
            ("Makanan & Minuman", 45_000, "Makan harian (dummy)"),
            ("Lainnya", 25_000, "Administrasi dan alat tulis (dummy)"),
        ],
        23: [],  # Hari tanpa pengeluaran (Rp0)
        24: [
            ("Makanan & Minuman", 50_000, "Makan harian (dummy)"),
            ("Transportasi", 25_000, "Komuter harian (dummy)"),
        ],
        25: [
            ("Kebutuhan Harian", 60_000, "Belanja bahan pangan mingguan (dummy)"),
            ("Makanan & Minuman", 30_000, "Makan siang (dummy)"),
        ],
        26: [
            ("Makanan & Minuman", 45_000, "Makan harian (dummy)"),
            ("Transportasi", 20_000, "Transportasi lokal (dummy)"),
        ],
        27: [
            ("Hiburan & Gaya Hidup", 60_000, "Kunjungan pameran akhir pekan (dummy)"),
            ("Makanan & Minuman", 35_000, "Makan siang (dummy)"),
        ],
        28: [
            ("Makanan & Minuman", 50_000, "Makan harian (dummy)"),
            ("Transportasi", 20_000, "Transportasi umum (dummy)"),
        ],
        29: [
            ("Makanan & Minuman", 45_000, "Makan harian (dummy)"),
            ("Kebutuhan Harian", 30_000, "Keperluan rumah tangga (dummy)"),
        ],
        30: [
            ("Makanan & Minuman", 55_000, "Makan penutup bulan (dummy)"),
            ("Transportasi", 20_000, "Transportasi komuter (dummy)"),
        ],
        31: [
            ("Makanan & Minuman", 50_000, "Makan harian akhir bulan (dummy)"),
        ],
    }

    txs: list[Transaction] = []
    for day in range(1, days_in_month + 1):
        for cat_name, amount, desc in explicit_schedule.get(day, []):
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=amount,
                    category_id=cat_ids[cat_name],
                    description=desc,
                    is_reward=False,
                    is_complete=True,
                )
            )
    return txs


def _build_at_risk_completed_month_txs(
    year: int,
    month: int,
    cat_ids: dict[str, int],
) -> list[Transaction]:
    """Menyusun transaksi dummy bulan selesai dengan KPI berisiko / keluar jalur & reward terkunci."""
    days_in_month = get_days_in_month(year, month)
    txs: list[Transaction] = []

    # Pola belanja tinggi agar melampaui monthly_budget (Rp2.800.000) & adherence rendah (< 60%)
    recurring_pattern = [
        ("Makanan & Minuman", 85_000, "Makan di luar dan minuman (dummy)"),
        ("Transportasi", 45_000, "Transportasi daring harian (dummy)"),
    ]
    for day in range(1, days_in_month + 1):
        if day in (7, 21):
            # Hari tanpa pengeluaran
            continue
        if day in (2, 10, 18, 25):
            # Lonjakan overspending besar
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=210_000,
                    category_id=cat_ids["Hiburan & Gaya Hidup"],
                    description="Belanja impulsif gaya hidup (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=75_000,
                    category_id=cat_ids["Makanan & Minuman"],
                    description="Makan malam restoran (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day in (5, 15):
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=145_000,
                    category_id=cat_ids["Tagihan & Utilitas"],
                    description="Tagihan utilitas tambahan (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        else:
            for cat_name, amount, desc in recurring_pattern:
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=amount,
                        category_id=cat_ids[cat_name],
                        description=desc,
                        is_reward=False,
                        is_complete=True,
                    )
                )
    return txs


def _build_current_month_txs(
    year: int,
    month: int,
    up_to_day: int,
    cat_ids: dict[str, int],
) -> list[Transaction]:
    """Menyusun transaksi dummy bulan berjalan hingga tanggal referensi (`up_to_day`).

    Mencakup variasi zero-spend, under budget, tepat budget, overspending,
    serta satu contoh pengeluaran reward (`is_reward=True`) agar pengguna melihat
    pemisahan reward expense dari eligible expense reguler.
    """
    txs: list[Transaction] = []
    days_in_month = get_days_in_month(year, month)
    limit_day = max(1, min(up_to_day, days_in_month))

    for day in range(1, limit_day + 1):
        if day in (4, 12, 20) and day < limit_day:
            # Hari tanpa pengeluaran
            continue

        if day == 1:
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=70_000,
                    category_id=cat_ids["Makanan & Minuman"],
                    description="Makan harian awal bulan (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day == 3:
            # Contoh overspending di awal bulan untuk memperlihatkan negative rollover
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=265_000,
                    category_id=cat_ids["Tagihan & Utilitas"],
                    description="Pembayaran tagihan bulanan (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day == 5:
            # Tepat pada daily base budget Rp100.000
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=100_000,
                    category_id=cat_ids["Kebutuhan Harian"],
                    description="Belanja kebutuhan pokok mingguan (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day == 8:
            # Contoh transaksi reward (dipisahkan dari eligible expense reguler)
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=65_000,
                    category_id=cat_ids["Reward Pribadi"],
                    description="Buku bacaan dari reward bulan lalu (dummy)",
                    is_reward=True,
                    is_complete=True,
                )
            )
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=65_000,
                    category_id=cat_ids["Makanan & Minuman"],
                    description="Makan siang dan malam harian (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day == 15:
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=155_000,
                    category_id=cat_ids["Hiburan & Gaya Hidup"],
                    description="Aktivitas akhir pekan (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        elif day == limit_day:
            # Hari referensi aktif: belanja terkendali di bawah budget harian
            txs.append(
                Transaction(
                    id=None,
                    transaction_date=date(year, month, day),
                    transaction_type="expense",
                    amount=65_000,
                    category_id=cat_ids["Makanan & Minuman"],
                    description="Makan harian hari ini (dummy)",
                    is_reward=False,
                    is_complete=True,
                )
            )
        else:
            mod = day % 4
            if mod == 0:
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=80_000,
                        category_id=cat_ids["Kebutuhan Harian"],
                        description="Keperluan harian rumah tangga (dummy)",
                        is_reward=False,
                        is_complete=True,
                    )
                )
            elif mod == 1:
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=55_000,
                        category_id=cat_ids["Makanan & Minuman"],
                        description="Makan siang dan sarapan (dummy)",
                        is_reward=False,
                        is_complete=True,
                    )
                )
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=20_000,
                        category_id=cat_ids["Transportasi"],
                        description="Transportasi komuter (dummy)",
                        is_reward=False,
                        is_complete=True,
                    )
                )
            elif mod == 2:
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=70_000,
                        category_id=cat_ids["Makanan & Minuman"],
                        description="Makan harian dan buah (dummy)",
                        is_reward=False,
                        is_complete=True,
                    )
                )
            else:
                txs.append(
                    Transaction(
                        id=None,
                        transaction_date=date(year, month, day),
                        transaction_type="expense",
                        amount=90_000,
                        category_id=cat_ids["Kesehatan"],
                        description="Kebutuhan kesehatan dan makan harian (dummy)",
                        is_reward=False,
                        is_complete=True,
                    )
                )
    return txs


def _pick_dummy_account_id(
    cat_name: str,
    amount: int,
    is_reward: bool,
    acc_ids: dict[str, int],
) -> int | None:
    """Memilih akun dummy sintetis yang realistis untuk setiap kategori transaksi."""
    if is_reward:
        return acc_ids.get("Dompet Reward")
    if cat_name in ("Tagihan & Utilitas", "Pendidikan & Pengembangan"):
        return acc_ids.get("Bank BCA")
    if cat_name in ("Transportasi", "Hiburan & Gaya Hidup"):
        return acc_ids.get("GoPay")
    if cat_name == "Makanan & Minuman":
        return acc_ids.get("Dompet Tunai") if amount <= 45_000 else acc_ids.get("GoPay")
    if cat_name in ("Kebutuhan Harian", "Kesehatan"):
        return acc_ids.get("Bank Mandiri")
    return acc_ids.get("Bank BCA")


def load_dummy_data(
    db_path: str | Path | None = None,
    *,
    reference_date: date | None = None,
    replace_existing: bool = False,
) -> dict[str, int]:
    """Memuat dummy seed data sintetis untuk 4 periode bulan (M-3, M-2, M-1, M) + Personal Ledger Phase 2.

    Jika `replace_existing=False` dan sudah ada transaksi pada database,
    fungsi tidak menggandakan data dan mengembalikan jumlah penambahan 0.
    """
    from datetime import datetime, timezone

    from models.domain import Account, AccountTransfer, BalanceReconciliation, IncomeEntry
    from repositories.sqlite_repositories import (
        SQLiteAccountRepository,
        SQLiteIncomeRepository,
        SQLiteReconciliationRepository,
        SQLiteTransferRepository,
    )

    resolved_path = initialize_database(db_path, seed_defaults=True)
    ref = reference_date or date.today()

    cm = SQLiteConnectionManager(resolved_path)
    period_repo = SQLiteBudgetPeriodRepository(cm)
    cat_repo = SQLiteCategoryRepository(cm)
    tx_repo = SQLiteTransactionRepository(cm)
    acc_repo = SQLiteAccountRepository(cm)
    inc_repo = SQLiteIncomeRepository(cm)
    tr_repo = SQLiteTransferRepository(cm)
    recon_repo = SQLiteReconciliationRepository(cm)

    with cm.connection() as conn:
        existing_tx_count = int(
            conn.execute("SELECT COUNT(*) AS cnt FROM transactions;").fetchone()["cnt"]
        )
        if existing_tx_count > 0 and not replace_existing:
            existing_periods = int(
                conn.execute("SELECT COUNT(*) AS cnt FROM budget_periods;").fetchone()["cnt"]
            )
            return {
                "periods_created": 0,
                "transactions_created": 0,
                "accounts_created": 0,
                "incomes_created": 0,
                "transfers_created": 0,
                "reconciliations_created": 0,
                "existing_periods": existing_periods,
                "existing_transactions": existing_tx_count,
            }

        if replace_existing:
            if not is_safe_dummy_db_path(resolved_path):
                raise PermissionError(
                    f"Penghapusan data ditolak: '{resolved_path}' bukan file database dummy/test yang aman."
                )
            conn.execute("DELETE FROM balance_reconciliations;")
            conn.execute("DELETE FROM account_transfers;")
            conn.execute("DELETE FROM income_entries;")
            conn.execute("DELETE FROM transactions;")
            conn.execute("DELETE FROM accounts;")
            conn.execute("DELETE FROM budget_periods;")

    # 1. Buat 6 akun sintetis Phase 2 Personal Ledger
    dummy_accounts_spec = (
        ("Bank BCA", "bank", 6_500_000),
        ("Bank Mandiri", "bank", 3_200_000),
        ("GoPay", "ewallet", 650_000),
        ("Dompet Tunai", "cash", 450_000),
        ("Tabungan Utama", "savings", 12_000_000),
        ("Dompet Reward", "reward_wallet", 200_000),
    )
    acc_ids: dict[str, int] = {}
    accounts_created = 0
    for acc_name, acc_type, init_bal in dummy_accounts_spec:
        existing_acc = acc_repo.get_by_name(acc_name)
        if existing_acc is None:
            created_acc = acc_repo.create(
                Account(
                    id=None,
                    name=acc_name,
                    account_type=acc_type,
                    initial_balance=init_bal,
                    current_balance=init_bal,
                    is_active=True,
                )
            )
            assert created_acc.id is not None
            acc_ids[acc_name] = created_acc.id
            accounts_created += 1
        else:
            assert existing_acc.id is not None
            acc_ids[acc_name] = existing_acc.id

    categories = cat_repo.list_all(active_only=False)
    cat_ids = {cat.name: int(cat.id) for cat in categories if cat.id is not None}
    id_to_cat_name = {cid: cname for cname, cid in cat_ids.items()}

    y_prev3, m_prev3 = shift_year_month(ref.year, ref.month, -3)
    y_prev2, m_prev2 = shift_year_month(ref.year, ref.month, -2)
    y_prev1, m_prev1 = shift_year_month(ref.year, ref.month, -1)
    y_curr, m_curr = ref.year, ref.month

    closed_m1_timestamp = datetime(y_curr, m_curr, 1, 9, 0, tzinfo=timezone.utc)

    periods = [
        # M-3: Bulan selesai, MASIH TERBUKA (sehat, siap uji konfirmasi tutup periode -> reward unlock)
        BudgetPeriod(
            id=None,
            year=y_prev3,
            month=m_prev3,
            monthly_budget=3_000_000,
            default_daily_budget=100_000,
            savings_percentage=80,
            reward_percentage=10,
            next_month_buffer_percentage=10,
            maximum_reward=100_000,
            period_closed=False,
            closed_at=None,
        ),
        # M-2: Bulan selesai, terbuka, KPI berisiko / over-budget -> reward terkunci
        BudgetPeriod(
            id=None,
            year=y_prev2,
            month=m_prev2,
            monthly_budget=2_800_000,
            default_daily_budget=90_000,
            savings_percentage=80,
            reward_percentage=10,
            next_month_buffer_percentage=10,
            maximum_reward=100_000,
            period_closed=False,
            closed_at=None,
        ),
        # M-1: Bulan selesai, SUDAH DITUTUP & TERKONFIRMASI -> reward terbuka & siap disalurkan ke Tabungan/Dompet Reward
        BudgetPeriod(
            id=None,
            year=y_prev1,
            month=m_prev1,
            monthly_budget=3_000_000,
            default_daily_budget=100_000,
            savings_percentage=80,
            reward_percentage=10,
            next_month_buffer_percentage=10,
            maximum_reward=100_000,
            period_closed=True,
            closed_at=closed_m1_timestamp,
        ),
        # M: Bulan berjalan, terbuka -> rollover positif/defisit + reward expense + reward terkunci
        BudgetPeriod(
            id=None,
            year=y_curr,
            month=m_curr,
            monthly_budget=3_000_000,
            default_daily_budget=100_000,
            savings_percentage=80,
            reward_percentage=10,
            next_month_buffer_percentage=10,
            maximum_reward=100_000,
            period_closed=False,
            closed_at=None,
        ),
    ]
    saved_periods: dict[tuple[int, int], BudgetPeriod] = {}
    for period in periods:
        saved_p = period_repo.upsert(period)
        saved_periods[(saved_p.year, saved_p.month)] = saved_p

    # 2. Catat seluruh transaksi pengeluaran dummy (terhubung ke akun)
    all_txs: list[Transaction] = []
    all_txs.extend(_build_healthy_completed_month_txs(y_prev3, m_prev3, cat_ids))
    all_txs.extend(_build_at_risk_completed_month_txs(y_prev2, m_prev2, cat_ids))
    all_txs.extend(_build_healthy_completed_month_txs(y_prev1, m_prev1, cat_ids))
    # Tambahkan 1 transaksi reward di M-1 agar terlihat pemisahan core vs reward vs total cash outflow
    all_txs.append(
        Transaction(
            id=None,
            transaction_date=date(y_prev1, m_prev1, 15),
            transaction_type="expense",
            amount=55_000,
            category_id=cat_ids["Reward Pribadi"],
            description="Hadiah kopi dan buku dari alokasi reward periode sebelumnya (dummy)",
            is_reward=True,
            is_complete=True,
            account_id=acc_ids["Dompet Reward"],
        )
    )
    all_txs.extend(_build_current_month_txs(y_curr, m_curr, ref.day, cat_ids))

    for tx in all_txs:
        if tx.account_id is None and tx.category_id is not None:
            cat_name = id_to_cat_name.get(tx.category_id, "Lainnya")
            tx.account_id = _pick_dummy_account_id(cat_name, tx.amount, tx.is_reward, acc_ids)
        tx_repo.create(tx)

    # 3. Catat pemasukan (income_entries) sintetis untuk setiap periode
    dummy_incomes: list[IncomeEntry] = [
        IncomeEntry(
            id=None,
            period_id=saved_periods[(y_prev3, m_prev3)].id,
            account_id=acc_ids["Bank Mandiri"],
            entry_date=date(y_prev3, m_prev3, 1),
            amount=8_500_000,
            source="Gaji Bulanan",
            notes="Gaji bulanan sintetis (dummy)",
        ),
        IncomeEntry(
            id=None,
            period_id=saved_periods[(y_prev2, m_prev2)].id,
            account_id=acc_ids["Bank Mandiri"],
            entry_date=date(y_prev2, m_prev2, 1),
            amount=8_500_000,
            source="Gaji Bulanan",
            notes="Gaji bulanan sintetis (dummy)",
        ),
        IncomeEntry(
            id=None,
            period_id=saved_periods[(y_prev1, m_prev1)].id,
            account_id=acc_ids["Bank Mandiri"],
            entry_date=date(y_prev1, m_prev1, 1),
            amount=8_500_000,
            source="Gaji Bulanan",
            notes="Gaji bulanan sintetis (dummy)",
        ),
        IncomeEntry(
            id=None,
            period_id=saved_periods[(y_prev1, m_prev1)].id,
            account_id=acc_ids["Bank BCA"],
            entry_date=date(y_prev1, m_prev1, 12),
            amount=1_250_000,
            source="Freelance & Proyek",
            notes="Honor proyek konsultasi sintetis (dummy)",
        ),
        IncomeEntry(
            id=None,
            period_id=saved_periods[(y_curr, m_curr)].id,
            account_id=acc_ids["Bank Mandiri"],
            entry_date=date(y_curr, m_curr, 1),
            amount=8_500_000,
            source="Gaji Bulanan",
            notes="Gaji bulanan berjalan sintetis (dummy)",
        ),
    ]
    if ref.day >= 5:
        dummy_incomes.append(
            IncomeEntry(
                id=None,
                period_id=saved_periods[(y_curr, m_curr)].id,
                account_id=acc_ids["Bank BCA"],
                entry_date=date(y_curr, m_curr, 5),
                amount=750_000,
                source="Bonus & Tunjangan",
                notes="Tunjangan kinerja sintetis (dummy)",
            )
        )
    for inc in dummy_incomes:
        inc_repo.create(inc)

    # 4. Catat transfer antar-akun sintetis (termasuk 1 transfer berbiaya admin di bulan berjalan M)
    transfers_created = 0
    tr_repo.create(
        AccountTransfer(
            id=None,
            from_account_id=acc_ids["Bank Mandiri"],
            to_account_id=acc_ids["Bank BCA"],
            transfer_date=date(y_prev1, m_prev1, 2),
            amount=3_000_000,
            fee_amount=0,
            notes="Pemindahan alokasi operasional bulanan (dummy)",
        )
    )
    transfers_created += 1

    tr_repo.create(
        AccountTransfer(
            id=None,
            from_account_id=acc_ids["Bank Mandiri"],
            to_account_id=acc_ids["Tabungan Utama"],
            transfer_date=date(y_prev1, m_prev1, 3),
            amount=2_500_000,
            fee_amount=0,
            notes="Setoran rutin tabungan bulanan (dummy)",
        )
    )
    transfers_created += 1

    # Transfer top-up GoPay di bulan berjalan M dengan biaya admin Rp2.500 (tercatat sebagai expense)
    curr_tr_day = min(2, ref.day)
    fee_tx = tx_repo.create(
        Transaction(
            id=None,
            transaction_date=date(y_curr, m_curr, curr_tr_day),
            transaction_type="expense",
            amount=2_500,
            category_id=cat_ids["Tagihan & Utilitas"],
            description="Biaya admin transfer Bank BCA ke GoPay (top-up rutin dummy)",
            is_reward=False,
            is_complete=True,
            account_id=acc_ids["Bank BCA"],
        )
    )
    tr_repo.create(
        AccountTransfer(
            id=None,
            from_account_id=acc_ids["Bank BCA"],
            to_account_id=acc_ids["GoPay"],
            transfer_date=date(y_curr, m_curr, curr_tr_day),
            amount=500_000,
            fee_amount=2_500,
            fee_transaction_id=fee_tx.id,
            notes="Top-up rutin GoPay (dummy)",
        )
    )
    transfers_created += 1

    # 5. Hitung ulang saldo seluruh akun lalu tambahkan 1 contoh rekonsiliasi saldo Dompet Tunai
    acc_repo.recalculate_all_balances()
    cash_acc = acc_repo.get_by_id(acc_ids["Dompet Tunai"])
    reconciliations_created = 0
    if cash_acc is not None:
        # Pastikan actual_balance >= 0
        target_actual = max(0, cash_acc.current_balance + 15_000)
        recon_repo.create(
            BalanceReconciliation(
                id=None,
                account_id=acc_ids["Dompet Tunai"],
                reconciliation_date=date(y_curr, m_curr, min(6, ref.day)),
                system_balance=cash_acc.current_balance,
                actual_balance=target_actual,
                discrepancy_amount=target_actual - cash_acc.current_balance,
                notes="Penyesuaian hitung fisik uang tunai dompet (dummy)",
            )
        )
        reconciliations_created = 1
        acc_repo.recalculate_balance(acc_ids["Dompet Tunai"])

    total_txs_created = len(all_txs) + 1  # termasuk 1 fee transaction transfer

    return {
        "periods_created": len(periods),
        "transactions_created": total_txs_created,
        "accounts_created": accounts_created,
        "incomes_created": len(dummy_incomes),
        "transfers_created": transfers_created,
        "reconciliations_created": reconciliations_created,
        "existing_periods": len(periods),
        "existing_transactions": total_txs_created,
    }


def reset_dummy_database(
    db_path: str | Path | None = None,
    *,
    reload_seed: bool = True,
    reference_date: date | None = None,
) -> dict[str, int | str]:
    """Menghapus dan membuat ulang database dummy development dengan pengaman ketat.

    Operasi ini menolak target database yang tidak dikenali sebagai database
    dummy/development/test.
    """
    resolved_path = get_database_path(db_path)
    if not is_safe_dummy_db_path(resolved_path):
        raise PermissionError(
            f"Reset dibatalkan demi keamanan: '{resolved_path}' bukan database dummy/development."
        )

    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{resolved_path}{suffix}")
        if candidate.exists():
            candidate.unlink()

    initialize_database(resolved_path, seed_defaults=True)

    if reload_seed:
        summary = load_dummy_data(
            resolved_path, reference_date=reference_date, replace_existing=True
        )
        return {
            "db_path": str(resolved_path),
            "periods_created": summary["periods_created"],
            "transactions_created": summary["transactions_created"],
            "accounts_created": summary["accounts_created"],
            "incomes_created": summary["incomes_created"],
            "transfers_created": summary["transfers_created"],
            "reconciliations_created": summary["reconciliations_created"],
        }

    return {
        "db_path": str(resolved_path),
        "periods_created": 0,
        "transactions_created": 0,
        "accounts_created": 0,
        "incomes_created": 0,
        "transfers_created": 0,
        "reconciliations_created": 0,
    }
