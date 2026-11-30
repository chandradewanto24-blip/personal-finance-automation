# Catatan Keputusan Arsitektur & Desain (ADR) — Phase 1

Dokumen ini merekam keputusan desain utama Phase 1, alasan pemilihannya, alternatif yang dipertimbangkan, serta *trade-off* yang perlu diketahui Product Owner.

---

## ADR-001: SQLite Lokal untuk Phase 1 di Balik Repository Interfaces

- **Keputusan**: Menggunakan SQLite (`sqlite3` bawaan Python) untuk Phase 1 dengan kontrak antarmuka repository (`repositories/interfaces.py`) dan implementasi terpisah (`repositories/sqlite_repositories.py`).
- **Alasan**: Memenuhi batasan Phase 1 (zero external dependency/credential, mudah didemonstrasikan lokal menggunakan dummy data), sekaligus memisahkan *business logic* dari SQLite agar migrasi ke PostgreSQL / Supabase pada Phase 2 tidak memerlukan penulisan ulang `services/`.
- **Trade-off**: SQLite lokal belum mendukung *multi-user concurrency* tinggi maupun Row Level Security (RLS), yang memang secara sadar ditunda ke Phase 2.

---

## ADR-002: Perhitungan On-the-Fly dari Source Transactions (Tanpa `daily_budget_snapshots`)

- **Keputusan**: Tidak menyimpan tabel turunan `daily_budget_snapshots` pada Phase 1; seluruh rollover harian, agregasi mingguan, bulanan, forecast, KPI, dan reward dihitung secara deterministik dari tabel `transactions` dan `budget_periods`.
- **Alasan**: Mencegah bug *stale snapshot* ketika pengguna mengedit atau menghapus lembut (*soft delete*) transaksi masa lalu. Skala data personal finance (ratusan baris per bulan) dapat dihitung dalam < 1 ms.
- **Trade-off**: Jika di masa depan riwayat lintas beberapa tahun dengan ribuan transaksi perlu dianalisis secara simultan, caching/materialisasi snapshot dapat ditambahkan di Phase 2/3 bersama mekanisme rebuild deterministik.

---

## ADR-003: Integer Rupiah (`int`) dan `Decimal` untuk Seluruh Aritmetika Finansial

- **Keputusan**: Seluruh nominal rupiah disimpan sebagai `INTEGER` di database dan `int` di Python; seluruh pembagian rasio (Pacing Index, Adherence, Forecast) menggunakan `Decimal`, dan input `float` ditolak oleh validator.
- **Alasan**: Menghilangkan *binary floating-point error* (misalnya `1.0500000000000003` yang dapat merusak klasifikasi boundary threshold `<= 1.05` atau selisih 1 rupiah pada pembagian alokasi).
- **Trade-off**: Pengguna tidak dapat memasukkan nominal desimal/sen (yang memang tidak relevan untuk mata uang Rupiah harian).

---

## ADR-004: Pembulatan Reward dengan `floor (// 100)` dan Residual ke `savings_allocation`

- **Keputusan**: `reward_allowance = min((verified_savings * reward_pct) // 100, maximum_reward)`, `next_month_buffer = (verified_savings * buffer_pct) // 100`, dan `savings_allocation = verified_savings - reward_allowance - next_month_buffer`.
- **Alasan**:
  1. Konservatif: reward tidak pernah dibulatkan ke atas melebihi persentase atau cap yang ditetapkan.
  2. Matematis konsisten: untuk segala angka ganjil dan segala kombinasi persentase yang berjumlah 100%, `savings_allocation` tidak pernah negatif dan total ketiga alokasi selalu tepat sama dengan `verified_monthly_savings`.
  3. Kelebihan dana di atas cap `maximum_reward` otomatis memperkuat porsi tabungan.
- **Trade-off**: Nilai `reward_allowance` bisa lebih rendah maksimal Rp1 dibanding *round-half-up* pada angka ganjil — keputusan konservatif ini selaras dengan prinsip perilaku finansial sehat.

---

## ADR-005: Pemisahan `is_reward` dari Eligible Expenses Budget Reguler

- **Keputusan**: Transaksi dengan `is_reward = True` dicatat dan ditampilkan terpisah dari *eligible expenses* budget reguler (`is_reward = False`), sementara reward allowance yang belum terpakai tidak pernah dianggap actual expense.
- **Alasan**: Mencegah *double penalty* ketika pengguna membelanjakan reward yang memang sudah diperoleh secara sah pada bulan sebelumnya.
- **Trade-off**: Pelacakan saldo kumulatif dompet reward lintas bulan (reward ledger balance) akan disempurnakan bersamaan dengan modul *Account & Saldo* di Phase 2.

---

## ADR-006: Guardrail `effective_available_today` Terhadap Sisa Budget Bulanan

- **Keputusan**: `effective_available_today = min(available_before_monthly_cap, max(0, monthly_remaining_before_today))`, sementara `closing_rollover = available_before_monthly_cap - actual_today` tetap menggunakan rantai rollover murni.
- **Alasan**: Mencegah aplikasi memberi ilusi pengguna masih boleh belanja Rp130.000 saat sisa budget bulanan tinggal Rp30.000 (atau sudah minus), sembari mempertahankan invarian aljabar rantai rollover harian. Ketika cap aktif, pesan guardrail ditampilkan eksplisit.
- **Trade-off**: Pada kasus `default_daily_budget × jumlah_hari > monthly_budget`, angka `effective_available_today` bisa berbeda dengan `available_before_monthly_cap` di akhir bulan; keduanya ditampilkan berdampingan di halaman Ringkasan Harian agar transparan.

---

## ADR-007: `st.navigation` dengan Nama File Bahasa Inggris & Label UI Bahasa Indonesia

- **Keputusan**: Menggunakan `st.navigation` dan `st.Page` di `app.py` sehingga seluruh file di `pages/` tetap menggunakan konvensi `snake_case` Bahasa Inggris (`dashboard.py`, `record_expense.py`, dst.), sementara seluruh label navigasi dan antarmuka tampil dalam Bahasa Indonesia yang alami.
- **Alasan**: Memenuhi sekaligus standar penamaan kode Bahasa Inggris dan standar pengalaman pengguna Bahasa Indonesia tanpa kompromi.

---

## ADR-008: Edit Transaksi & Soft Delete Disertakan di Phase 1

- **Keputusan**: Menyertakan fitur Edit Transaksi, Soft Delete (`deleted_at`), dan Restore pada halaman Riwayat Transaksi.
- **Alasan**: Memungkinkan pengujian langsung aturan bisnis #10 (perubahan transaksi masa lalu memicu hitung ulang rollover) dan uji #28 (transaksi *soft-deleted* tidak masuk perhitungan) tanpa mengganggu stabilitas core Phase 1.

---

## ADR-009: Pengaman Reset Database Khusus Dummy/Development

- **Keputusan**: `reset_dummy_database()` hanya mengizinkan penghapusan file apabila nama file mengandung penanda dummy/dev/test (`dummy`, `test`, `demo`, `sandbox`, `phase1`) atau berada di direktori `/tmp/` untuk pytest.
- **Alasan**: Mencegah kehilangan data tidak sengaja apabila aplikasi kelak dikonfigurasi mengarah ke database non-dummy.
