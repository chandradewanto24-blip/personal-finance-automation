# Aturan Bisnis & Formula Budgeting & Personal Ledger — Phase 2

Dokumen ini merupakan sumber rujukan formula bisnis Phase 1 (dipertahankan 100%) dan seluruh perluasan Phase 2 (Rollover Guardrails, Multi-Account Personal Ledger, dan Automation).

---

## 1. Standar Nominal Uang (Integer Rupiah)

- Seluruh nominal uang disimpan dan dihitung sebagai **bilangan bulat rupiah (`int` / `BIGINT`)**.
- Input bertipe `float` atau teks desimal non-nol ditolak pada lapisan validasi (`models/validators.py`) maupun CSV importer (`services/statement_importer.py`).
- Rasio KPI, forecast, dan konversi shorthand (`8.5jt`, `35.5rb`) menggunakan `Decimal` lalu dikonversi eksak ke `int`.

---

## 2. Arus Kas Bulanan: Core Expense, Reward Expense, Cash Outflow, Inflow & Net Cash Flow

1. **`core_budget_expense`**: transaksi aktif `expense` dengan `is_reward = False` (dasar penilaian budget, rollover, adherence, pacing index, forecast, dan penghematan).
2. **`reward_expense`**: transaksi aktif `expense` dengan `is_reward = True` (tidak menurunkan adherence budget utama, tetapi tercatat sebagai uang keluar nyata).
3. **`total_cash_outflow = core_budget_expense + reward_expense`** (tanpa *double counting*).
4. **`total_cash_inflow`** (Phase 2): total `income_entries` aktif (`is_deleted = 0`) hingga tanggal referensi pada bulan aktif.
   - **Aturan Kritis**: Pencatatan pemasukan **tidak pernah mengubah `monthly_budget` atau `default_daily_budget` secara otomatis**.
5. **`net_cash_flow = total_cash_inflow - total_cash_outflow`**.

---

## 3. Daily Rollover & Rollover Guardrails (Phase 2 — Modul A)

Untuk setiap hari kalender $d$ dalam bulan aktif:
- `opening_rollover` = `0` pada hari ke-1, atau `closing_rollover` hari sebelumnya.
- `available_before_monthly_cap = daily_base_budget + opening_rollover`.
- **Penerapan 3 Guardrail Rollover Phase 2** (hanya membatasi `opening_rollover > 0`; defisit `< 0` selalu diterapkan 100% penuh):
  1. Jika `opening_rollover > 0`:
     - `after_protected = max(0, opening_rollover - protected_savings_buffer)`
     - `released_rollover = (after_protected * rollover_release_percentage) // 100`
     - `usable_opening_rollover = min(released_rollover, max_daily_rollover_cap)` (jika cap diisi dan `> 0`), selain itu `released_rollover`
  2. Jika `opening_rollover <= 0`:
     - `usable_opening_rollover = opening_rollover` (defisit tidak dikurangi)
- **Guardrail Batas Bulanan + Protected Savings Buffer**:
  - `spendable_monthly_remaining = monthly_remaining_before_today - protected_savings_buffer`
  - `effective_available_today = min(daily_base_budget + usable_opening_rollover, max(0, spendable_monthly_remaining))`
  - Menjamin invarian keras: `effective_available_today <= max(0, monthly_remaining_before_today)`.
- `closing_rollover = available_before_monthly_cap - actual_today`.
- **Backward Compatibility Phase 1**: dengan default (`rollover_release_percentage = 100`, `max_daily_rollover_cap = None`, `protected_savings_buffer = 0`), formula identik 100% dengan Phase 1.

### Contoh Angka Rollover Guardrails
Misalkan `daily_base_budget = Rp100.000`, `opening_rollover = +Rp300.000`, `protected_savings_buffer = Rp50.000`, `rollover_release_percentage = 50%`, `max_daily_rollover_cap = Rp150.000`:
- `after_protected = Rp300.000 - Rp50.000 = Rp250.000`
- `released_rollover = (250.000 × 50) // 100 = Rp125.000`
- `usable_opening_rollover = min(Rp125.000, Rp150.000) = Rp125.000`
- `effective_available_today = min(Rp100.000 + Rp125.000, max(0, monthly_remaining - Rp50.000)) = Rp225.000`.

---

## 4. Integritas Saldo Multi-Account Personal Ledger (Phase 2 — Modul B)

### Formula Saldo Deterministik per Akun $A$
```text
current_balance(A) =
    initial_balance(A)
  + SUM(income_entries aktif menuju A)
  - SUM(transactions aktif expense dari A)
  - SUM(account_transfers.amount keluar dari A)
  + SUM(account_transfers.amount masuk ke A)
  + SUM(balance_reconciliations.discrepancy_amount pada A)
```

### Aturan Transfer Antar-Akun & Biaya Admin (`fee_amount`)
- Pokok transfer (`amount`) hanya memindahkan saldo dari `from_account_id` ke `to_account_id` dan **tidak pernah dihitung sebagai `core_budget_expense`** (tidak ada *double counting*).
- Jika `fee_amount > 0`:
  - Sistem otomatis membuat satu transaksi pengeluaran nyata pada `transactions` (`amount = fee_amount`, `account_id = from_account_id`, tertaut via `fee_transaction_id`).
  - Saldo akun asal berkurang tepat sebesar `amount + fee_amount`, akun tujuan bertambah `amount`, dan hanya `fee_amount` yang masuk ke `core_budget_expense`.
  - Biaya admin tetap tunduk pada kunci periode tertutup.

### Aturan Rekonsiliasi Saldo (`balance_reconciliations`)
- `discrepancy_amount = actual_balance - system_balance`.
- Setelah tersimpan, `current_balance` akun otomatis sama persis dengan `actual_balance`, dan seluruh transaksi/rekonsiliasi berikutnya tetap konsisten secara matematis.

### Penyaluran Tabungan & Dompet Reward Periode Tertutup
- Hanya diizinkan jika `period_closed = True`, `reward_evaluation.is_unlocked = True`, dan `reward_disbursed_at IS NULL`.
- Memindahkan `savings_allocation` ke akun `savings` dan `reward_allowance` ke akun `reward_wallet` melalui transfer internal bebas biaya (`fee_amount = 0`), sehingga tidak mengubah pengeluaran periode tertutup dan mempertahankan total *net worth*.
- Penyaluran ulang pada periode yang sama ditolak (*idempotent payout guard*).

---

## 5. Weekly Closing Rollover, KPI, Period Closing & Reward Rounding (Phase 1 Tetap Berlaku)

- **Saldo Rollover Akhir Minggu**: `closing_rollover` hari berjalan terakhir yang relevan dalam minggu Senin–Minggu (bukan penjumlahan harian).
- **Period Closing**: hanya bulan selesai (`period_status == "past"`) dengan konfirmasi eksplisit *"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."* Label surplus: **"Surplus berdasarkan transaksi tercatat"** (terbuka) → **"Penghematan periode terkonfirmasi"** (tertutup).
- **Pembulatan Reward Integer**: `amount * percentage // 100` (residual pembulatan dan kelebihan cap `maximum_reward` masuk ke `savings_allocation`).
