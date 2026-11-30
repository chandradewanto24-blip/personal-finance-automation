# Dokumen Kebutuhan Produk — Phase 1 Budget Control MVP

## 1. Tujuan Produk

Aplikasi **Personal Finance Automation (Phase 1)** bertujuan membangun sistem kontrol budget harian yang dinamis, transparan, dan dapat diaudit menggunakan **dummy data sintetis** pada lingkungan lokal sebelum berlanjut ke Phase 2 (cloud/PostgreSQL).

Masalah utama yang diselesaikan:
- Budget bulanan statis sulit diterjemahkan ke batas belanja harian yang realistis.
- Pengguna perlu melihat konsekuensi langsung apabila berhemat hari ini (menjadi *buffer* besok) atau melebihi batas hari ini (menjadi *deficit* yang mengurangi jatah besok).
- Reward finansial perlu dirancang secara bertanggung jawab agar penghematan tidak langsung dihabiskan seluruhnya, melainkan mayoritas masuk ke tabungan.

---

## 2. Ruang Lingkup Phase 1 (In-Scope)

| No | Modul | Ringkasan Kemampuan |
|---|---|---|
| 1 | Dashboard | Menampilkan 10 metrik inti harian/bulanan/forecast/reward dan 3 grafik interaktif Plotly. |
| 2 | Pengaturan Budget | Konfigurasi `monthly_budget`, `default_daily_budget`, split alokasi (80/10/10), dan `maximum_reward` per bulan. |
| 3 | Pencatatan Pengeluaran | Form pencatatan transaksi pengeluaran harian dengan validasi ketat integer rupiah, kategori wajib, dan penanda `is_reward`. |
| 4 | Riwayat Transaksi | Tabel transaksi terfilter, **Edit Transaksi** (memicu hitung ulang rollover), **Soft Delete**, dan **Restore**. |
| 5 | Ringkasan Harian | Audit lengkap hari demi hari (base budget, opening rollover, guardrail bulanan, effective available, actual, closing rollover). |
| 6 | Ringkasan Mingguan | Agregasi minggu kalender Senin–Minggu dengan penanganan *partial week* awal & akhir bulan. |
| 7 | Ringkasan Bulanan & KPI | Monitoring 8 KPI budgeting utama, batas belanja harian sisa bulan, dan forecast akhir bulan. |
| 8 | Evaluasi Reward | Verifikasi 7 syarat *unlock*, alasan *lock* yang jelas, serta pemisahan *verified savings*, *savings allocation*, *reward allowance*, dan *next-month buffer*. |
| 9 | Pengaturan & Dummy Data | Pengaturan nilai default sistem di `application_settings` serta kontrol *init*, *seed*, dan *reset* database dummy. |
| 10 | Automated Tests | Suite Pytest terisolasi pada temporary database yang mencakup seluruh aturan bisnis inti dan kasus batas (*edge cases*). |
| 11 | Dokumentasi | Dokumentasi produk, arsitektur, formula budgeting, data model, keputusan desain, dan rencana uji dalam Bahasa Indonesia. |

---

## 3. Batasan Eksplisit (Out-of-Scope Phase 1)

Fitur-fitur berikut **sengaja tidak diimplementasikan** pada Phase 1 dan dijadwalkan untuk evaluasi Phase 2:
- Supabase / PostgreSQL / cloud database
- Deployment production
- Authentication dan multi-user
- Account/wallet saldo, pencatatan income, transfer antar-account, dan rekonsiliasi saldo
- OCR struk dan unggah gambar bukti pembayaran
- Import mutasi rekening bank
- AI categorization dan integrasi external API
- Native mobile application
- Integrasi WhatsApp atau Telegram
- Penggunaan data finansial pribadi nyata

---

## 4. Alur Pengguna Utama (User Journey)

1. Memilih bulan aktif dan tanggal referensi (`as_of_date`) pada sidebar.
2. Menentukan `monthly_budget` dan `default_daily_budget` di halaman **Pengaturan Budget**.
3. Mencatat pengeluaran simulasi (dummy) pada tanggal tertentu lengkap dengan kategori, deskripsi, dan status `is_reward`.
4. Melihat perubahan langsung pada `daily_base_budget`, `opening_rollover`, `effective_available_today`, `actual_today`, dan `closing_rollover`.
5. Memantau akumulasi mingguan (Senin–Minggu) serta serapan budget bulanan.
6. Memantau 8 KPI budgeting dan forecast pengeluaran akhir bulan.
7. Memeriksa status kelayakan reward (*Terbuka* atau *Terkunci*) beserta alasan spesifik apabila reward masih terkunci.
8. Meninjau, mengubah, atau menghapus lembut (*soft delete*) transaksi di **Riwayat Transaksi** dan memastikan seluruh rollover dan KPI langsung terhitung ulang.

---

## 5. Quality Gates & Definition of Done

Phase 1 dinyatakan selesai apabila seluruh syarat berikut terbukti berjalan:
1. Aplikasi Streamlit dapat dijalankan dan seluruh halaman terbuka tanpa error.
2. Database dapat diinisialisasi secara idempotent dan dummy data dapat dimuat/di-reset dengan aman.
3. Pencatatan pengeluaran dummy tersimpan persisten dan bertahan setelah halaman di-refresh.
4. Positive rollover, negative deficit, guardrail batas bulanan, agregasi mingguan, agregasi bulanan, forecast, 8 KPI, dan mekanisme reward berfungsi akurat.
5. Seluruh automated test Pytest lulus (0 failed).
6. Tidak ada secret, credential, data nyata, atau file database development yang ter-track di Git.
7. Dokumentasi lengkap tersedia, feature branch `feat/phase-1-budget-control` sudah di-push, Pull Request disiapkan, dan branch `main` belum di-merge.
