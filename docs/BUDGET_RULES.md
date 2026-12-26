# Aturan & Rumus Budget, Saldo, dan Analitik

Dokumen ini merangkum seluruh aturan perhitungan finansial yang aktif di `services/`, `models/`, dan `repositories/`.

---

## 1. Standar Nominal Uang (Presisi 2 Desimal/Sen)

- Seluruh nominal uang mendukung presisi hingga **2 angka desimal/sen** (misalnya `745.142,89` atau `3.000.000`).
- Validasi ketat di `models/validators.py` memakai `Decimal` (menolak `bool`, `NaN`, `Infinity`, dan lebih dari 2 angka di belakang koma).
- Penyimpanan SQLite memakai kolom `REAL` (sejak migrasi `005`), sedangkan skema PostgreSQL opsional memakai `NUMERIC(18, 2)`.
- Seluruh kalkulasi antara (rasio, pembagian hari, perkiraan akhir, dan persentil) dihitung memakai aritmetika aman tanpa `NaN` atau pembagian dengan nol.

---

## 2. Periode Berantai Lintas Bulan

- Setiap periode tetap memakai slot unik `(year, month)` pada `budget_periods`, tetapi rentang tanggal aktifnya ditentukan oleh `effective_start_date` sampai `effective_end_date` (default: tanggal 1 sampai akhir bulan kalender).
- **Membuat periode baru (`start_new_period`)**:
  - Menerima `start_date` dan `end_date` opsional (durasi 1 sampai 62 hari, boleh melintasi batas bulan).
  - Bila periode sebelumnya masih terbuka dan tanggal akhirnya beririsan (`prev_end >= clean_start`), sistem otomatis memotong `effective_end_date` periode sebelumnya menjadi `clean_start - 1 hari`, menghitung ulang `default_daily_budget` secara proporsional, dan membersihkan `daily_budget_overrides` di luar rentang baru.
  - Bila periode sebelumnya sudah dikunci (`period_closed = True`) dan beririsan, pembuatan periode ditolak sampai pengguna memilih tanggal sesudahnya atau membuka kembali kunci periode lama.
  - Memilih slot `(year, month)` kosong terdekat tanpa perlu membongkar kunci unik tabel lama.
- **Anti-overlap (`_assert_no_period_overlap`)**: sistem menolak penyimpanan atau pengubahan periode yang tanggal efektifnya bertumpuk dengan periode tersimpan lain.

---

## 3. Harian vs Non-Harian

### Kategori (`categories.budget_scope`)
- **`daily` (Harian)**: pengeluaran yang memotong jatah belanja harian dan target periode.
- **`special` (Non-Harian)**: pengeluaran di luar jatah harian (misalnya kebutuhan berkala, tagihan besar, atau pos khusus).

### Pengecualian Per Transaksi
- Transaksi berkategori Harian tetap bisa dikecualikan agar tidak memotong jatah hari ini dengan mengaktifkan `is_reward = True` (label UI: *"Jangan potong jatah hari ini"*) atau aksi 1-klik `POST /api/transactions/{id}/mark-non-daily`.
- Transaksi historis yang memiliki `locked_pocket_id` juga otomatis diperlakukan sebagai **Non-Harian** oleh `is_non_daily_expense()` di `services/stats_engine.py`.

### Aturan Budget Planner (Menu Atur Budget)
- **Kategori Harian**: dibagi memakai **slider persentase** dari budget periode dengan total maksimal **100%**. Jika total tepat 100%, selisih pembulatan ditambahkan ke kategori Harian terbesar.
- **Kategori Non-Harian**: diisi memakai **nominal Rp bebas** (tidak dibatasi 100% budget Harian dan boleh Rp0 untuk mode fleksibel tanpa batas).

---

## 4. Jatah Harian, Sisa Kemarin (Rollover), Override, & Kunci Periode

Untuk setiap hari aktif $d$ di dalam rentang `effective_start_date` sampai `effective_end_date`:
- `opening_rollover`: `0` pada hari pertama periode, atau `closing_rollover` hari sebelumnya.
- `daily_base_budget`: nilai `default_daily_budget` periode, atau nilai custom dari tabel `daily_budget_overrides` bila tanggal tersebut memiliki penyesuaian manual di Kalender.
- **Pengaman sisa kemarin** (hanya membatasi sisa lebih `opening_rollover > 0`; nilai minus `< 0` selalu terbawa penuh 100%):
  - `after_protected = max(0, opening_rollover - protected_savings_buffer)`
  - `released_rollover = (after_protected * rollover_release_percentage) // 100`
  - `usable_opening_rollover = min(released_rollover, max_daily_rollover_cap)` (bila batas diisi `> 0`)
- **Batas sisa periode**: `effective_available_today <= max(0, monthly_remaining_before_today)`.
- `closing_rollover = (daily_base_budget + opening_rollover) - actual_daily_today`.
- **Arus kas keluar**:
  - `core_budget_expense`: total pengeluaran Harian aktif.
  - `reward_expense`: total pengecualian Non-Harian (`is_reward = True`).
  - `total_cash_outflow`: gabungan seluruh pengeluaran aktif tanpa hitung ganda.
- **Pemasukan** (`income_entries`): menambah saldo dompet tujuan dan **tidak mengubah** target budget periode.
- **Kunci Periode** (`period_closed = True`): mengunci seluruh penambahan, pengubahan, atau penghapusan transaksi pada periode tersebut sampai kunci dibuka kembali secara manual.

---

## 5. Saldo Multi-Akun & Pencairan Utang vs Talangan

### Rumus Tunggal Saldo Rekening (`_recalculate_in_conn`)
```text
current_balance(A) =
    initial_balance(A)
  + SUM(income_entries aktif menuju A)
  - SUM(transactions aktif expense dari A)
  - SUM(account_transfers.amount keluar dari A)
  + SUM(account_transfers.amount masuk ke A)
  - SUM(account_transfers.fee_amount keluar dari A jika fee_transaction_id NULL)
  + SUM(balance_reconciliations.discrepancy_amount pada A)
  + SUM(account_automation_logs.net_amount status 'applied' jika linked_transaction_id NULL)
  - SUM(reimbursements.reimbursable_amount direction='receivable' dari A)
  + SUM(reimbursements.reimbursable_amount direction='payable' non-split_bill ke A)
  + SUM(reimbursement_payments.amount masuk ke A untuk piutang)
  - SUM(reimbursement_payments.amount keluar dari A untuk utang)
  - SUM(wealth_asset_movements.amount tipe 'topup' dari A)
  + SUM(wealth_asset_movements.amount tipe 'withdraw' ke A)
  - SUM(financial_goal_contributions.amount dari A)
```

### Transfer, Biaya Admin, & Samakan dengan Bank
- Pokok transfer hanya memindahkan saldo antar dompet dan tidak masuk ke pengeluaran Harian.
- Bila `fee_amount > 0`, sistem membuat transaksi pengeluaran terhubung (`fee_transaction_id`) pada dompet asal sehingga saldo berkurang `amount + fee_amount` dan hanya biaya admin yang memotong pengeluaran Harian.
- **Samakan dengan Bank** (`balance_reconciliations`): menyimpan `discrepancy_amount = actual_balance - system_balance`. Sejak migrasi `008`, `actual_balance` mendukung angka negatif.

### Utang Masuk Dompet vs Ditalangin Teman vs Piutang
| Skenario | Kondisi Data | Efek Saldo Dompet | Efek Jatah Harian |
|---|---|---|---|
| **Pencairan utang masuk dompet** | `direction='payable'`, `split_bill_id IS NULL`, `account_id` diisi | Bertambah `reimbursable_amount` saat dicatat (bukan pemasukan baru); berkurang saat dicicil/dibayar | `Rp0` (tidak memotong budget) |
| **Utang talangan teman / Split Bill** | `direction='payable'`, `account_id IS NULL` atau terkait `split_bill_id` | Tidak berubah saat kejadian; berkurang saat dicicil/dibayar | Terpotong sebesar `personal_share` |
| **Piutang / Saya talangin** | `direction='receivable'`, `account_id` diisi | Berkurang penuh (`personal_share + reimbursable_amount`) saat keluar; bertambah saat dilunasi (bukan pemasukan baru) | Terpotong sebesar `personal_share` (`Rp0` jika murni talangan) |
| **Impas / Netting** | Profil kontak sama (`person_profiles`) | Tidak ada mutasi kas untuk porsi yang saling meniadakan | `Rp0` |

---

## 6. Prinsip Analitik Statistika (`services/stats_engine.py`)

- **Ambang data minimum**: deteksi hari lonjakan, perkiraan akhir periode, dan pola hari aktif setelah minimal **4 hari berjalan** (`MIN_ELAPSED_FOR_ANALYTICS = 4`).
- **Statistik harian tahan lonjakan**: menghitung median, Q1, Q3, dan IQR. Batas atas lonjakan adalah `max(Q3 + 1.5 * IQR, median * 2.5)` (dengan fallback MAD untuk data yang didominasi hari Rp0/seragam). Sistem menandai divergensi bila `rata-rata > median * 1.35`.
- **Deret waktu & perkiraan akhir**: menyusun akumulasi harian vs target ideal, garis arah 7 hari (MA-7), dan perataan eksponensial (EWMA, `alpha = 0.3`) untuk menghitung perkiraan akhir periode serta batas aman per sisa hari.
- **Peta kategori & pola hari**: memisahkan belanja Harian vs Non-Harian, menghitung berapa kategori teratas yang menyerap >= 80% pengeluaran, 5 pengeluaran terbesar, pola median Senin sampai Minggu, dan tren hingga 4 periode terakhir.
- **4 Pemeriksaan Otomatis (Perlu Dicek 1-Klik)**:
  1. **Pengeluaran besar masuk Harian**: transaksi Harian `> max(batas lonjakan, 3 * median)` dan `>= 20%` budget periode -> aksi 1-klik **Pindahkan ke Non-Harian**.
  2. **Indikasi catatan kembar**: >= 2 pengeluaran pada tanggal, nominal, dan dompet sama (mengecualikan Split Bill dan tagihan rutin).
  3. **Kategori Lainnya terlalu besar**: >= 2 transaksi dan porsi `> 25%` dari total pengeluaran periode.
  4. **Dompet lama belum disamakan**: dompet aktif yang memiliki aktivitas namun belum dicocokkan lebih dari **14 hari**.

---

## 7. Kamus Bahasa Manusia (Anti-Jargon)

Istilah teknis hanya boleh dipakai pada nama file, fungsi, API internal, atau kode. Seluruh teks tampilan UI dan pesan respons pengguna memakai bahasa sehari-hari serta bebas tanda strip panjang (em-dash / en-dash):

| Istilah Teknis (Kode / Internal) | Istilah Bahasa Manusia (UI) |
|---|---|
| `median_daily` | Belanja normal/hari |
| `upper_fence` / `outlier` / `spike` | Hari lonjakan / Batas belanja normal |
| `ewma_smoothed` / `ma7_smoothed` | Garis arah kebiasaan |
| `burn-up` | Laju Belanja Periode Ini |
| `projected_end_daily` | Perkiraan akhir periode |
| `usable_opening_rollover` | Sisa kemarin |
| `budget_scope = 'special'` / `is_reward` | Non-Harian / Jangan potong jatah hari ini |
| `effective_start_date`..`effective_end_date` | Rentang periode aktif |
| `period_closed` | Kunci Periode / Terkunci |
| `reconciliation` | Samakan dengan Bank |
| `data_check_hints` | Perlu Dicek |
| `saving_rate` / `saved_pct` | Tersimpan % dari pemasukan |
| `pareto` / konsentrasi 80% | Kategori teratas menyerap X% pengeluaran |
