# Catatan Keputusan Arsitektur & Desain (ADR) — Phase 1 (Aligned)

Dokumen ini merekam keputusan desain utama Phase 1 serta koreksi penyelarasan aturan produk (*product-rule alignment*), alasan pemilihannya, serta *trade-off* yang perlu diketahui Product Owner.

---

## ADR-001: SQLite Lokal untuk Phase 1 di Balik Repository Interfaces
- **Keputusan**: Menggunakan SQLite untuk Phase 1 di balik kontrak `repositories/interfaces.py`.
- **Alasan**: Bebas kredensial/cloud untuk Phase 1, sekaligus memungkinkan migrasi ke PostgreSQL / Supabase di Phase 2 tanpa menulis ulang `services/`.

## ADR-002: Perhitungan On-the-Fly dari Source Transactions (Tanpa `daily_budget_snapshots`)
- **Keputusan**: Tidak menyimpan tabel `daily_budget_snapshots`; seluruh rollover, mingguan, bulanan, KPI, forecast, dan reward dihitung deterministik dari `transactions` dan `budget_periods`.
- **Alasan**: Menghilangkan risiko *stale derived data* saat transaksi historis diedit atau di-*soft-delete*.

## ADR-003: Integer Rupiah (`int`) dan `Decimal` untuk Seluruh Aritmetika Finansial
- **Keputusan**: Seluruh nominal rupiah bertipe `INTEGER` / `int`; rasio KPI/forecast memakai `Decimal`; input `float` ditolak.
- **Alasan**: Menghilangkan *floating-point drift* pada boundary threshold dan alokasi rupiah.

## ADR-004: Pembulatan Reward Integer Langsung (`amount * percentage // 100`)
- **Keputusan**: Alokasi reward dan *next-month buffer* dihitung dengan pembagian integer langsung (`amount * percentage // 100`), **tidak** dibulatkan ke kelipatan Rp100. Sisa pembulatan (*residual*) dan kelebihan di atas `maximum_reward` masuk ke `savings_allocation`.
- **Contoh**: `Rp333.333 × 10 // 100 = Rp33.333` (bukan `Rp33.300`); total ketiga alokasi selalu tepat sama dengan penghematan terkonfirmasi.

## ADR-005: Pemisahan `core_budget_expense`, `reward_expense`, dan `total_cash_outflow`
- **Keputusan**: Mempertahankan `reward_expense` (`is_reward = True`) di luar `core_budget_expense` agar penggunaan reward tidak menghukum adherence budget utama, namun menambahkan metrik eksplisit `total_cash_outflow = core_budget_expense + reward_expense` pada model harian, mingguan, bulanan, Dashboard, dan grafik.
- **Alasan**: Mencegah *blind spot* arus kas nyata (uang keluar dari reward tetap terlihat sebagai kas keluar tanpa *double counting*).

## ADR-006: Konfirmasi & Penutupan Periode Akhir Bulan (`period_closed`, `closed_at`)
- **Keputusan**: Menambahkan kolom `period_closed` dan `closed_at` melalui migration idempotent `002`, mewajibkan konfirmasi eksplisit pengguna (*"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."*) melalui `BudgetControlService.close_budget_period()`, serta mengunci seluruh mutasi (insert, edit, soft delete, restore, ubah budget) pada periode tertutup hingga dibuka kembali (`reopen_budget_period()`).
- **Alasan**: Minimal 1 transaksi saja tidak membuktikan pencatatan akhir bulan sudah lengkap. Sebelum ditutup, surplus dilabeli **"Surplus berdasarkan transaksi tercatat"**; setelah ditutup, menjadi **"Penghematan periode terkonfirmasi"**.
- **Trade-off**: Menambah 1 langkah konfirmasi pengguna di akhir bulan sebelum reward terbuka — ini disengaja untuk disiplin dan akurasi finansial.

## ADR-007: Weekly Closing Rollover Sebagai Saldo Akhir Minggu (Bukan Penjumlahan)
- **Keputusan**: Mempertahankan formula `closing_rollover = elapsed_days[-1].closing_rollover` (closing rollover hari berjalan terakhir yang relevan dalam minggu) dan mengganti label UI yang berpotensi menyesatkan (*"Akumulasi Rollover"*) menjadi **"Saldo Rollover Akhir Minggu"**.
- **Alasan**: Rollover adalah saldo berjalan (*running balance*), bukan arus harian yang boleh dijumlahkan ulang antarhari.

## ADR-008: Guardrail `effective_available_today` & Rollover UX Tanpa Mengubah Full Rollover Phase 1
- **Keputusan**: Mempertahankan formula *full rollover* di Phase 1, memisahkan tampilan 6 komponen harian secara eksplisit (*Budget Dasar Harian*, *Rollover Awal*, *Kapasitas Efektif Hari Ini*, *Sisa Budget Bulanan*, *Pengeluaran Hari Ini*, *Buffer atau Defisit Penutupan*), dan menambahkan penjelasan bahwa rollover positif adalah kapasitas, bukan rekomendasi untuk dihabiskan seluruhnya.
- **Rencana Phase 2**: *Configurable rollover release percentage*, *maximum usable daily rollover*, dan *protected savings buffer* dicatat sebagai backlog Phase 2.

## ADR-009: Pengaman Reset Database Khusus Dummy/Development
- **Keputusan**: `reset_dummy_database()` menolak path di luar database dummy/development/test melalui `is_safe_dummy_db_path()`.
