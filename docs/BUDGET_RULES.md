# Aturan Bisnis & Formula Budgeting — Phase 1

Seluruh formula di bawah ini dirancang deterministik, transparan, dan dilengkapi contoh angka agar dapat diaudit oleh non-developer maupun auditor produk.

---

## 1. Standar Nominal Uang (Integer Rupiah)

- Seluruh nominal uang disimpan dan dihitung sebagai **bilangan bulat rupiah (`int`)**.
  - Contoh: `Rp100.000` disimpan sebagai `100000`, `-Rp30.000` disimpan sebagai `-30000`.
- Nilai desimal (`float`) ditolak pada lapisan validasi input.
- Perhitungan rasio (Pacing Index, Adherence, Forecast) menggunakan tipe `Decimal` untuk menghindari kesalahan pembulatan biner floating-point.

### Definisi Eligible Expense vs Reward Expense
- **Eligible Expense**: Transaksi aktif (`deleted_at IS NULL`) bertipe `expense` dengan `is_reward = False`. Nilai ini menjadi dasar seluruh perhitungan budget harian, rollover, mingguan, bulanan, KPI, dan forecast.
- **Reward Expense**: Transaksi dengan `is_reward = True` dicatat dan ditampilkan terpisah agar penggunaan reward yang sah tidak mengurangi jatah budget reguler.
- **Reward Belum Dipakai**: Reward allowance yang terbuka tetapi belum dibelanjakan **tidak pernah** dihitung sebagai actual expense.

---

## 2. Daily Budget & Rollover

### Formula Harian (Untuk setiap hari kalender $d$ dalam bulan aktif)
1. `opening_rollover`:
   - Hari ke-1 bulan: `0`
   - Hari ke-$d$ ($d > 1$): `closing_rollover` hari sebelumnya ($d - 1$)
2. `available_before_monthly_cap = daily_base_budget + opening_rollover`
3. `monthly_remaining_before_today = monthly_budget - total_eligible_expenses_sebelum_hari_d`
4. `effective_available_today = min(available_before_monthly_cap, max(0, monthly_remaining_before_today))`
5. `actual_today` = total *eligible expense* pada tanggal $d$ (`0` jika tidak ada transaksi).
6. `closing_rollover = available_before_monthly_cap - actual_today`
   - Positif (`> 0`) = **Buffer** (diteruskan ke hari berikutnya).
   - Negatif (`< 0`) = **Deficit** (mengurangi jatah budget hari berikutnya).
7. Kepatuhan harian (*adherent*): untuk hari yang sudah berjalan (`is_elapsed = True`), dianggap patuh jika `actual_today <= effective_available_today`.

### Contoh Angka 4 Hari Berturut-Turut (`daily_base_budget = Rp100.000`, `monthly_budget = Rp3.000.000`)

| Hari | Daily Base | Opening Rollover | Available Efektif | Actual | Closing Rollover | Keterangan |
|---|---:|---:|---:|---:|---:|---|
| Hari 1 | Rp100.000 | Rp0 | Rp100.000 | Rp70.000 | **+Rp30.000** | Hemat, menghasilkan buffer |
| Hari 2 | Rp100.000 | +Rp30.000 | Rp130.000 | Rp110.000 | **+Rp20.000** | Di atas base, masih dalam buffer |
| Hari 3 | Rp100.000 | +Rp20.000 | Rp120.000 | Rp150.000 | **-Rp30.000** | Overspending, menghasilkan defisit |
| Hari 4 | Rp100.000 | -Rp30.000 | **Rp70.000** | — | — | Defisit otomatis mengurangi jatah Hari 4 |

### Contoh Guardrail Batas Bulanan
Misalkan `monthly_budget = Rp500.000`, `daily_base_budget = Rp100.000`.
- Total belanja Hari 1–5 = `Rp470.000` (sehingga `monthly_remaining_before_today = Rp30.000`) dan `closing_rollover` Hari 5 = `+Rp30.000`.
- Pada Hari 6:
  - `available_before_monthly_cap = Rp100.000 + Rp30.000 = Rp130.000`.
  - Karena `Rp130.000 > Rp30.000` (sisa bulanan), **Guardrail Aktif**:
  - `effective_available_today = Rp30.000` disertai pesan peringatan yang transparan agar pengguna tidak mengira masih boleh belanja Rp130.000.
- Jika sisa bulanan sudah `<= Rp0`, maka `effective_available_today` dibatasi maksimal `Rp0` (tidak pernah positif).

### Perhitungan Ulang Transaksi Historis
Karena sistem menghitung langsung dari tabel `transactions` tanpa cache snapshot, perubahan (edit) atau *soft delete* pada transaksi hari sebelumnya secara otomatis menghitung ulang `opening_rollover`, `effective_available_today`, dan `closing_rollover` untuk seluruh hari setelahnya.

---

## 3. Agregasi Mingguan (Senin–Minggu)

- Menggunakan minggu kalender **Senin sampai Minggu**.
- **Partial Week**: Minggu di awal atau akhir bulan dipotong sesuai batas bulan aktif sehingga hari dari bulan lain tidak pernah masuk ke pengeluaran bulan aktif.
- **Hari Tanpa Transaksi**: Hari yang sudah berlalu tanpa transaksi diperlakukan memiliki `actual = Rp0`.
- **Hari Masa Depan**: Hari setelah tanggal referensi (`as_of_date`) tidak dihitung sebagai *completed day*.

### Formula Mingguan
- `planned_base_budget = sum(daily_base_budget untuk hari di minggu tersebut dalam bulan aktif)`
- `opening_rollover = opening_rollover hari pertama minggu tersebut`
- `total_available = planned_base_budget + opening_rollover`
- `actual_expenses = sum(actual_today untuk hari berjalan di minggu tersebut)`
- `weekly_variance = total_available - actual_expenses`
- `weekly_adherence = (jumlah completed days dengan actual <= effective_available / jumlah completed days) × 100%`

### Contoh Angka Partial Week (November 2026)
- 1 November 2026 jatuh pada hari Minggu → **Minggu 1 (Parsial, 1 hari)**: `planned_base = Rp100.000`, `opening = Rp0`, `total_available = Rp100.000`, `actual = Rp60.000`, `closing = +Rp40.000`, `variance = +Rp40.000`, `adherence = 100%`.
- 2–8 November 2026 (Senin–Minggu) → **Minggu 2 (Penuh, 7 hari)**: `planned_base = Rp700.000`, `opening = +Rp40.000`, `total_available = Rp740.000`.

---

## 4. Ringkasan Bulanan & Forecast Akhir Bulan

### Aturan Tanggal Referensi (`as_of_date`)
- **Bulan selesai** (`as_of_date > tanggal akhir bulan`): `elapsed_days = total_days_in_month` (28, 29 kabisat, 30, atau 31).
- **Bulan berjalan** (`tanggal awal <= as_of_date <= tanggal akhir`): `elapsed_days = as_of_date.day`.
- **Bulan masa depan** (`as_of_date < tanggal awal`): `elapsed_days = 0` (ditangani aman tanpa division-by-zero, tanpa `NaN`, tanpa `Infinity`).

### Formula Bulanan & Forecast
- `remaining_budget = monthly_budget - eligible_monthly_expenses`
- `budget_utilization = (eligible_monthly_expenses / monthly_budget) × 100%`
- `time_elapsed = (elapsed_days / total_days_in_month) × 100%`
- `average_daily_spending = round_half_up(eligible_monthly_expenses / elapsed_days)`
- `required_daily_spending_limit = max(0, remaining_budget) // remaining_days` (pembulatan ke bawah agar konservatif untuk sisa hari)
- `projected_end_of_month_spending`:
  - Bulan berjalan: `round_half_up((eligible_monthly_expenses / elapsed_days) × total_days_in_month)`
  - Bulan selesai: `eligible_monthly_expenses`
  - Bulan masa depan: `0`
- `projected_surplus_or_deficit = monthly_budget - projected_end_of_month_spending` (negatif ditampilkan sebagai **Proyeksi Defisit**).

### Contoh Angka Forecast
Bulan November (30 hari), `monthly_budget = Rp3.000.000`, pada tanggal 10 November (`elapsed_days = 10`), total belanja `Rp1.100.000`:
- `average_daily_spending = Rp1.100.000 / 10 = Rp110.000/hari`
- `projected_end_of_month_spending = Rp110.000 × 30 = Rp3.300.000`
- `projected_surplus_or_deficit = Rp3.000.000 - Rp3.300.000 = -Rp300.000` → **Proyeksi Defisit Rp300.000**.
- `required_daily_spending_limit` untuk sisa 20 hari = `Rp1.900.000 // 20 = Rp95.000/hari`.

---

## 5. KPI Budgeting & Threshold Terpusat

Seluruh threshold disimpan terpusat pada `config/settings.py` dan tabel `application_settings`.

### Pacing Index
Formula: `budget_utilization_pct / time_elapsed_pct` (dihitung eksak dengan `Decimal`: `(expenses × total_days) / (monthly_budget × elapsed_days)`).

| Nilai Pacing Index | Kode Internal | Label Bahasa Indonesia | Status Warna |
|---|---|---|---|
| `<= 0,90` | Ahead | Lebih Hemat dari Rencana | Hijau |
| `> 0,90` dan `<= 1,05` | On Track | Sesuai Rencana | Hijau |
| `> 1,05` dan `<= 1,20` | At Risk | Berisiko | Kuning |
| `> 1,20` | Off Track | Keluar Jalur | Merah |

### Daily & Weekly Adherence
| Persentase Adherence | Label Bahasa Indonesia | Status Warna |
|---|---|---|
| `>= 90%` | Sangat Baik | Hijau |
| `>= 80%` dan `< 90%` | Baik | Hijau |
| `>= 70%` dan `< 80%` | Perlu Dipantau | Kuning |
| `< 70%` | Perlu Tindakan | Merah |

---

## 6. Mekanisme Reward yang Bertanggung Jawab

### 7 Syarat Wajib Agar Reward Terbuka (*Unlocked*)
1. Bulan yang dinilai sudah selesai sepenuhnya (`as_of_date > hari terakhir bulan`).
2. Pengeluaran eligible bulanan tidak melebihi `monthly_budget`.
3. `Daily adherence` minimal `80%` (dapat dikonfigurasi).
4. `verified_monthly_savings` bernilai positif (`> Rp0`).
5. Tidak ada transaksi aktif berstatus *incomplete* (`is_complete = False`).
6. Tidak ada transaksi aktif tanpa kategori (`category_id IS NULL`).
7. Integritas data periode memadai (konfigurasi periode valid, persentase berjumlah 100%, seluruh nominal > 0, dan minimal 1 transaksi tercatat pada periode tersebut).

Jika salah satu syarat tidak terpenuhi, status reward adalah **Terkunci**, `reward_allowance = Rp0`, dan seluruh alasan pengunci ditampilkan secara spesifik.

### Formula Pembagian & Metode Pembulatan Integer Rupiah
- `verified_monthly_savings = monthly_budget - eligible_monthly_expenses`
- Jika `verified_monthly_savings > 0`:
  1. `raw_reward = (verified_monthly_savings × reward_percentage) // 100` (pembulatan ke bawah / *floor*)
  2. `reward_allowance = min(raw_reward, maximum_reward)`
  3. `next_month_buffer = (verified_monthly_savings × next_month_buffer_percentage) // 100`
  4. `savings_allocation = verified_monthly_savings - reward_allowance - next_month_buffer`

**Jaminan Matematis**:
- Sisa pembulatan rupiah (*residual rounding*) dan kelebihan di atas cap `maximum_reward` otomatis masuk ke `savings_allocation`.
- `savings_allocation + reward_allowance + next_month_buffer == verified_monthly_savings` selalu berlaku tepat hingga satuan rupiah.

### Contoh Angka Reward
1. **Normal (di bawah cap Rp100.000)**:
   - `verified_monthly_savings = Rp520.000` (split 80% / 10% / 10%, cap Rp100.000)
   - `reward_allowance = min(52.000, 100.000) = Rp52.000`
   - `next_month_buffer = Rp52.000`
   - `savings_allocation = 520.000 - 52.000 - 52.000 = Rp416.000`
   - Total = `Rp416.000 + Rp52.000 + Rp52.000 = Rp520.000`.
2. **Terkena Cap Rp100.000**:
   - `verified_monthly_savings = Rp2.000.000` (split 80% / 10% / 10%, cap Rp100.000)
   - `raw_reward = Rp200.000` → dibatasi cap menjadi `reward_allowance = Rp100.000`
   - `next_month_buffer = Rp200.000`
   - `savings_allocation = 2.000.000 - 100.000 - 200.000 = Rp1.700.000` (kelebihan Rp100.000 masuk tabungan)
   - Total = `Rp2.000.000`.
3. **Sisa Pembulatan (Residual Rounding)**:
   - `verified_monthly_savings = Rp333.333` (split 80% / 10% / 10%, cap Rp100.000)
   - `reward_allowance = 333.333 × 10 // 100 = Rp33.333`
   - `next_month_buffer = 333.333 × 10 // 100 = Rp33.333`
   - `savings_allocation = 333.333 - 33.333 - 33.333 = Rp266.667` (menyerap +Rp1 sisa pembulatan)
   - Total = `Rp266.667 + Rp33.333 + Rp33.333 = Rp333.333`.
