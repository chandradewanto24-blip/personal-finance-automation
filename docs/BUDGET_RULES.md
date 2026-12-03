# Aturan & Rumus Budget dan Saldo Rekening

Dokumen ini merangkum semua rumus hitung yang dipakai aplikasi, mulai dari kontrol budget harian sampai pencatatan saldo banyak akun.

---

## 1. Standar Nominal Uang (Rupiah Bulat)

- Semua nominal uang disimpan dan dihitung memakai **bilangan bulat rupiah (`int` / `BIGINT`)**.
- Angka `float` atau teks desimal non-nol ditolak di validator (`models/validators.py`) dan impor CSV (`services/statement_importer.py`).
- Rasio indikator, perkiraan akhir bulan, dan singkatan nominal (`8.5jt`, `35.5rb`) dihitung memakai `Decimal`, lalu dikonversi tepat ke `int`.

---

## 2. Arus Kas Bulanan

1. **`core_budget_expense`**: pengeluaran aktif (`is_reward = False`). Dipakai untuk menghitung sisa budget, rollover, konsistensi harian, laju belanja, perkiraan akhir bulan, dan sisa penghematan.
2. **`reward_expense`**: pengeluaran aktif (`is_reward = True`). Tidak mengurangi jatah belanja harian, tapi tetap dihitung sebagai uang keluar nyata.
3. **`total_cash_outflow = core_budget_expense + reward_expense`** (tidak ada hitung ganda).
4. **`total_cash_inflow`**: total pemasukan aktif (`income_entries`, `is_deleted = 0`) sampai tanggal acuan di bulan aktif.
   - **Aturan penting**: mencatat pemasukan **tidak mengubah `monthly_budget` atau `default_daily_budget`**.
5. **`net_cash_flow = total_cash_inflow - total_cash_outflow`**.

---

## 3. Sisa Kemarin (Rollover) & Batas Tambahan Harian

Untuk setiap hari kalender $d$ dalam bulan aktif:
- `opening_rollover` = `0` di tanggal 1, atau `closing_rollover` hari sebelumnya.
- `available_before_monthly_cap = daily_base_budget + opening_rollover`.
- **3 Pengaman Tambahan Harian** (hanya membatasi sisa lebih `opening_rollover > 0`; kalau minus `< 0` tetap berlaku penuh 100%):
  1. Jika `opening_rollover > 0`:
     - `after_protected = max(0, opening_rollover - protected_savings_buffer)`
     - `released_rollover = (after_protected * rollover_release_percentage) // 100`
     - `usable_opening_rollover = min(released_rollover, max_daily_rollover_cap)` (jika cap diisi dan `> 0`), kalau tidak pakai `released_rollover`.
  2. Jika `opening_rollover <= 0`:
     - `usable_opening_rollover = opening_rollover` (minus tidak dipotong).
- **Batas Aman Bulanan + Tabungan yang Dikunci**:
  - `spendable_monthly_remaining = monthly_remaining_before_today - protected_savings_buffer`
  - `effective_available_today = min(daily_base_budget + usable_opening_rollover, max(0, spendable_monthly_remaining))`
  - Aturan keras: `effective_available_today <= max(0, monthly_remaining_before_today)`.
- `closing_rollover = available_before_monthly_cap - actual_today`.
- **Nilai bawaan**: dengan `rollover_release_percentage = 100`, `max_daily_rollover_cap = None`, dan `protected_savings_buffer = 0`, hasilnya sama persis dengan rumus dasar.

### Contoh Hitungan
Misalnya `daily_base_budget = Rp100.000`, `opening_rollover = +Rp300.000`, `protected_savings_buffer = Rp50.000`, `rollover_release_percentage = 50%`, `max_daily_rollover_cap = Rp150.000`:
- `after_protected = Rp300.000 - Rp50.000 = Rp250.000`
- `released_rollover = (250.000 x 50) // 100 = Rp125.000`
- `usable_opening_rollover = min(Rp125.000, Rp150.000) = Rp125.000`
- `effective_available_today = min(Rp100.000 + Rp125.000, max(0, monthly_remaining - Rp50.000)) = Rp225.000`.

---

## 4. Aturan Saldo Rekening (Multi-Akun)

### Rumus Saldo per Akun $A$
```text
current_balance(A) =
    initial_balance(A)
  + SUM(income_entries aktif menuju A)
  - SUM(transactions aktif expense dari A)
  - SUM(account_transfers.amount keluar dari A)
  + SUM(account_transfers.amount masuk ke A)
  + SUM(balance_reconciliations.discrepancy_amount pada A)
```

### Transfer Antar Akun & Biaya Admin (`fee_amount`)
- Pokok transfer (`amount`) hanya memindahkan saldo dari `from_account_id` ke `to_account_id` dan **tidak masuk ke `core_budget_expense`**.
- Jika `fee_amount > 0`:
  - Aplikasi otomatis membuat satu baris pengeluaran di `transactions` (`amount = fee_amount`, `account_id = from_account_id`, tertaut di `fee_transaction_id`).
  - Saldo akun asal berkurang sebesar `amount + fee_amount`, akun tujuan bertambah `amount`, dan hanya `fee_amount` yang masuk ke `core_budget_expense`.
  - Biaya admin tetap mengikuti kunci periode tertutup.

### Cocokkan Saldo (`balance_reconciliations`)
- `discrepancy_amount = actual_balance - system_balance`.
- Setelah disimpan, `current_balance` langsung sama dengan `actual_balance`, dan semua transaksi sesudahnya tetap nyambung rapi.

### Pindahkan ke Tabungan & Dompet Reward
- Hanya bisa dijalankan jika `period_closed = True`, `reward_evaluation.is_unlocked = True`, dan `reward_disbursed_at IS NULL`.
- Memindahkan `savings_allocation` ke akun `savings` dan `reward_allowance` ke akun `reward_wallet` lewat transfer internal tanpa biaya (`fee_amount = 0`). Pengeluaran bulan tertutup tidak berubah dan total saldo semua akun tetap utuh.
- Pemindahan ulang di bulan yang sama ditolak supaya tidak dobel.

---

## 5. Mingguan, Tutup Bulan & Pembulatan Reward

- **Sisa Akhir Minggu**: mengambil `closing_rollover` di hari terakhir yang sudah berjalan dalam minggu Senin sampai Minggu (bukan jumlah semua hari).
- **Tutup Periode**: hanya untuk bulan yang sudah lewat (`period_status == "past"`) dengan centang konfirmasi *"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."* Label sisa berubah dari **"Surplus berdasarkan transaksi tercatat"** (terbuka) menjadi **"Penghematan periode terkonfirmasi"** (tertutup).
- **Pembulatan Reward**: memakai pembagian bulat `amount * percentage // 100`. Sisa pembulatan dan kelebihan batas `maximum_reward` otomatis masuk ke `savings_allocation`.
