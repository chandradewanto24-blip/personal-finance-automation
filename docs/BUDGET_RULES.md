# Aturan Bisnis & Formula Budgeting — Phase 1 (Aligned)

Seluruh formula di bawah ini dirancang deterministik, transparan, dan dilengkapi contoh angka rupiah agar dapat diaudit oleh Product Owner non-developer maupun auditor produk.

---

## 1. Standar Nominal Uang (Integer Rupiah)

- Seluruh nominal uang disimpan dan dihitung sebagai **bilangan bulat rupiah (`int`)**.
  - Contoh: `Rp100.000` disimpan sebagai `100000`, `-Rp20.000` disimpan sebagai `-20000`.
- Nilai desimal (`float`) ditolak pada lapisan validasi input.
- Perhitungan rasio (Pacing Index, Adherence, Forecast) menggunakan tipe `Decimal` untuk menghindari kesalahan pembulatan biner floating-point.

---

## 2. Core Budget Expense, Reward Expense, dan Total Cash Outflow

Pengeluaran kas nyata dipisahkan menjadi dua komponen yang tidak saling tumpang tindih:

1. **`core_budget_expense` (Pengeluaran Budget Utama)**:
   - Transaksi aktif (`deleted_at IS NULL`) bertipe `expense` dengan `is_reward = False`.
   - Menjadi satu-satunya dasar penilaian *monthly budget*, *daily rollover*, *adherence*, *pacing index*, *forecast*, dan *surplus/penghematan*.
2. **`reward_expense` (Pengeluaran Reward)**:
   - Transaksi aktif (`deleted_at IS NULL`) bertipe `expense` dengan `is_reward = True`.
   - Tidak menurunkan *core-budget adherence* dan tidak mengurangi jatah budget harian reguler, tetapi **tetap dicatat sebagai uang keluar nyata** dan tampil pada riwayat transaksi serta arus kas keluar.
3. **`total_cash_outflow` (Total Arus Kas Keluar)**:
   - Formula: `total_cash_outflow = core_budget_expense + reward_expense`
   - **Tanpa *double counting***: setiap transaksi aktif masuk ke tepat satu komponen (`core_budget_expense` atau `reward_expense`).
   - Transaksi yang di-*soft-delete* (`deleted_at IS NOT NULL`) dikeluarkan dari keduanya; transaksi yang di-*restore* kembali masuk perhitungan.
   - **Reward belum dipakai**: reward allowance yang sudah terbuka tetapi belum dibelanjakan **tidak pernah** dihitung sebagai actual expense maupun cash outflow.

### Contoh Angka Cash Outflow
- `core_budget_expense = Rp2.500.000`
- `reward_expense = Rp100.000`
- `total_cash_outflow = Rp2.500.000 + Rp100.000 = Rp2.600.000`
- Penilaian *budget utilization* terhadap `monthly_budget = Rp3.000.000` tetap menggunakan `core_budget_expense`: `Rp2.500.000 / Rp3.000.000 × 100% = 83,3%`.

---

## 3. Daily Budget, Full Rollover, dan Rollover UX

### Formula Harian (Untuk setiap hari kalender $d$ dalam bulan aktif)
1. `opening_rollover` (*Rollover Awal*):
   - Hari ke-1 bulan: `0`
   - Hari ke-$d$ ($d > 1$): `closing_rollover` hari sebelumnya ($d - 1$)
2. `available_before_monthly_cap = daily_base_budget + opening_rollover`
3. `monthly_remaining_before_today = monthly_budget - total_core_budget_expense_sebelum_hari_d`
4. `effective_available_today` (*Kapasitas Efektif Hari Ini*) `= min(available_before_monthly_cap, max(0, monthly_remaining_before_today))`
5. `actual_today` (*Pengeluaran Hari Ini — Core*) = total `core_budget_expense` pada tanggal $d$ (`0` jika tidak ada transaksi).
6. `closing_rollover` (*Buffer atau Defisit Penutupan*) `= available_before_monthly_cap - actual_today`
   - Positif (`> 0`) = **Buffer** (diteruskan sebagai Rollover Awal besok).
   - Negatif (`< 0`) = **Deficit** (mengurangi kapasitas hari berikutnya; actual tidak pernah diubah diam-diam).
7. Kepatuhan harian (*adherent*): untuk hari yang sudah berjalan (`is_elapsed = True`), dianggap patuh jika `actual_today <= effective_available_today`.

### Prinsip Rollover UX (Phase 1)
Dashboard dan Ringkasan Harian memisahkan secara eksplisit 6 angka berikut:
1. **Budget Dasar Harian** (`daily_base_budget`)
2. **Rollover Awal** (`opening_rollover`)
3. **Kapasitas Efektif Hari Ini** (`effective_available_today`)
4. **Sisa Budget Bulanan** (`monthly_remaining_before_today` / `remaining_budget`)
5. **Pengeluaran Hari Ini** (`actual_today`)
6. **Buffer atau Defisit Penutupan** (`closing_rollover`)

Disertai penjelasan eksplisit:
> *"Rollover positif menunjukkan kapasitas berdasarkan sisa budget hari sebelumnya, bukan rekomendasi untuk menghabiskan seluruh nominal tersebut."*

### Contoh Angka 3 Hari Berturut-Turut (`monthly_budget = Rp3.000.000`, `daily_base_budget = Rp100.000`)

| Hari | Budget Dasar | Rollover Awal | Kapasitas Efektif | Pengeluaran Hari Ini | Buffer / Defisit Penutupan | Keterangan |
|---|---:|---:|---:|---:|---:|---|
| Hari 1 | Rp100.000 | Rp0 | Rp100.000 | Rp70.000 | **+Rp30.000** | Hemat, membentuk buffer |
| Hari 2 | Rp100.000 | +Rp30.000 | Rp130.000 | Rp150.000 | **-Rp20.000** | Overspending, membentuk defisit |
| Hari 3 | Rp100.000 | -Rp20.000 | **Rp80.000** | — | — | Defisit mengurangi kapasitas Hari 3 |

### Contoh Guardrail Batas Bulanan
Misalkan `monthly_budget = Rp500.000`, `daily_base_budget = Rp100.000`. Setelah Hari 1–5 membelanjakan `Rp470.000` (`monthly_remaining_before_today = Rp30.000`, `closing_rollover = +Rp30.000`), maka pada Hari 6:
- `available_before_monthly_cap = Rp100.000 + Rp30.000 = Rp130.000`.
- **Guardrail Aktif**: `effective_available_today = Rp30.000` agar pengguna tidak mengira masih bisa menghabiskan `Rp130.000`.

---

## 4. Agregasi Mingguan & Saldo Rollover Akhir Minggu (Senin–Minggu)

- Menggunakan minggu kalender **Senin sampai Minggu**, dipotong mengikuti batas bulan aktif untuk *partial week* awal dan akhir bulan (hari dari bulan lain tidak pernah masuk).
- Hari berlalu tanpa transaksi dihitung `actual = Rp0`; hari masa depan tidak dinilai sebagai *completed day*.
- **Aturan Kritis `Saldo Rollover Akhir Minggu` (`closing_rollover`)**:
  - Merupakan nilai `closing_rollover` pada **hari berjalan terakhir yang relevan dalam minggu tersebut**, **BUKAN** penjumlahan seluruh `closing_rollover` harian.
  - Lokasi implementasi: `services/budget_engine.py` (`calculate_weekly_summaries`):
    `closing_rollover = elapsed_days[-1].closing_rollover if elapsed_days else opening_rollover`.

### Contoh Angka Regresi Weekly Closing Rollover
- Hari 1 (Senin): `daily_base = Rp100.000`, `actual = Rp70.000` → `closing_rollover = +Rp30.000`
- Hari 2 (Selasa): `daily_base = Rp100.000`, `opening = +Rp30.000`, `actual = Rp110.000` → `closing_rollover = +Rp20.000`
- **Saldo Rollover Akhir Minggu** (per Selasa) = **`Rp20.000`** (**bukan** `Rp30.000 + Rp20.000 = Rp50.000`).

### Formula Mingguan Lainnya
- `planned_base_budget = sum(daily_base_budget untuk hari minggu tersebut dalam bulan aktif)`
- `total_available = planned_base_budget + opening_rollover`
- `actual_expenses = sum(actual_today untuk hari berjalan dalam minggu tersebut)`
- `reward_expenses = sum(reward_spending_today untuk hari berjalan dalam minggu tersebut)`
- `total_cash_outflow = actual_expenses + reward_expenses`
- `weekly_variance = total_available - actual_expenses`
- `weekly_adherence = (completed_days dengan actual <= effective_available / completed_days) × 100%`

---

## 5. Ringkasan Bulanan, Forecast, dan KPI Budgeting

- `remaining_budget = monthly_budget - core_budget_expense`
- `budget_utilization = (core_budget_expense / monthly_budget) × 100%`
- `time_elapsed = (elapsed_days / total_days_in_month) × 100%`
- `pacing_index = budget_utilization / time_elapsed` (dihitung eksak via `Decimal`)
  - `<= 0,90`: **Lebih Hemat dari Rencana** (Hijau)
  - `> 0,90` dan `<= 1,05`: **Sesuai Rencana** (Hijau)
  - `> 1,05` dan `<= 1,20`: **Berisiko** (Kuning)
  - `> 1,20`: **Keluar Jalur** (Merah)
- `daily_adherence` & `weekly_adherence`:
  - `>= 90%`: **Sangat Baik** (Hijau) | `>= 80%`: **Baik** (Hijau) | `>= 70%`: **Perlu Dipantau** (Kuning) | `< 70%`: **Perlu Tindakan** (Merah)
- `projected_end_of_month_spending = round_half_up((core_budget_expense / elapsed_days) × total_days_in_month)` (mendukung 28, 29 kabisat, 30, 31 hari; bulan selesai = `core_budget_expense`; bulan masa depan = `0` tanpa *division-by-zero*, `NaN`, maupun `Infinity`).

---

## 6. Period Closing, Reopening, dan Mekanisme Reward

### Aturan Penutupan & Pembukaan Kembali Periode (`period_closed`, `closed_at`)
1. **Hanya bulan yang sudah selesai** (`as_of_date > hari terakhir bulan`) yang boleh ditutup. Bulan berjalan dan bulan masa depan selalu ditolak.
2. Penutupan wajib melalui konfirmasi eksplisit pengguna di UI & service layer:
   > *"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."*
3. **Pelabelan Surplus / Penghematan**:
   - Sebelum periode ditutup (`period_closed = False`): **"Surplus berdasarkan transaksi tercatat"** (tidak boleh disebut *verified savings*).
   - Setelah periode ditutup (`period_closed = True`): **"Penghematan periode terkonfirmasi"**.
4. **Kunci Integritas Periode Tertutup**:
   - Periode tertutup **menolak** tambah transaksi baru, edit transaksi, *soft delete*, *restore* transaksi, serta ubah pengaturan budget hingga periode dibuka kembali (*reopen*).
5. **Pembukaan Kembali Periode (`reopen_budget_period`)**:
   - Mengubah `period_closed = False` dan `closed_at = NULL`.
   - Reward otomatis **terkunci kembali** dan seluruh kelayakan reward dihitung ulang.

### Syarat Lengkap Agar Reward Terbuka (*Unlocked*)
1. Bulan sudah berakhir (`period_status == "past"`).
2. Periode sudah ditutup dan dikonfirmasi oleh pengguna (`period_closed == True`).
3. `core_budget_expense <= monthly_budget`.
4. `daily_adherence >= 80%` (configurable).
5. Penghematan periode terkonfirmasi bernilai positif (`> Rp0`).
6. Tidak ada transaksi *incomplete* (`is_complete = False`).
7. Tidak ada transaksi *uncategorized* (`category_id IS NULL`).
8. Integritas data periode memadai (konfigurasi valid, persentase berjumlah 100%, semua nominal > 0, dan minimal 1 transaksi aktif tercatat).

### Formula Integer Rounding & Alokasi Reward
- Formula dasar (murni integer, **tanpa float** dan **tanpa dibulatkan ke kelipatan Rp100**):
  - `raw_reward = (confirmed_savings * reward_percentage) // 100`
  - `reward_allowance = min(raw_reward, maximum_reward)`
  - `next_month_buffer = (confirmed_savings * next_month_buffer_percentage) // 100`
  - `savings_allocation = confirmed_savings - reward_allowance - next_month_buffer`
- **Invarian Matematis**: `savings_allocation + reward_allowance + next_month_buffer == confirmed_savings` selalu tepat hingga satuan rupiah (residual pembulatan dan kelebihan di atas cap masuk ke `savings_allocation`).

### Contoh Angka Pembulatan Reward
1. **Nominal Ganjil `Rp333.333` (80% Tabungan / 10% Reward / 10% Buffer, Cap Rp100.000)**:
   - `reward_allowance = 333333 * 10 // 100 = Rp33.333` (**bukan** `Rp33.300`)
   - `next_month_buffer = 333333 * 10 // 100 = Rp33.333`
   - `savings_allocation = 333333 - 33333 - 33333 = Rp266.667` (menyerap +Rp1 residual)
   - Total = `Rp266.667 + Rp33.333 + Rp33.333 = Rp333.333`.
2. **Terkena Cap Rp100.000 (`Rp2.000.000`, 80/10/10, Cap Rp100.000)**:
   - `raw_reward = Rp200.000` → dibatasi cap menjadi **`Rp100.000`**
   - `next_month_buffer = Rp200.000`
   - `savings_allocation = Rp1.700.000` (menyerap kelebihan Rp100.000 di atas cap)
   - Total = `Rp2.000.000`.
3. **Nominal Sangat Kecil (`Rp9`, 80/10/10)** & **Nol (`Rp0`)**:
   - `Rp9` → Reward `Rp0`, Buffer `Rp0`, Savings `Rp9` (total `Rp9`, tidak ada rupiah hilang).
   - `Rp0` → Reward `Rp0`, Buffer `Rp0`, Savings `Rp0`.

---

## 7. Rencana Pengembangan Rollover & Reward pada Phase 2 (Belum Diimplementasikan)

Untuk menyempurnakan kontrol perilaku belanja pada Phase 2 (setelah persetujuan Product Owner):
- **Configurable rollover release percentage** (membatasi porsi rollover positif yang dilepas ke kapasitas harian)
- **Maximum usable daily rollover** (batas nominal maksimal rollover positif yang dapat digunakan dalam satu hari)
- **Protected savings buffer** (mengunci sebagian penghematan harian agar tidak habis terbawa sebagai kapasitas belanja)
