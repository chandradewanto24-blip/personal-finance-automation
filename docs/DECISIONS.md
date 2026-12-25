# Catatan Keputusan Desain (ADR)

Dokumen ini mencatat keputusan arsitektur dan produk penting dari fondasi awal sampai versi final.

---

## ADR-001 s.d. ADR-009 (Aturan Dasar)
- **ADR-001**: SQLite lokal dipasang di balik Repository Interfaces (`repositories/interfaces.py`).
- **ADR-002**: Perhitungan budget dihitung langsung dari data transaksi tanpa tabel snapshot harian terpisah.
- **ADR-003**: Seluruh rasio dihitung memakai `Decimal`; nominal uang awalnya integer rupiah dan sejak migrasi `005` diperluas untuk mendukung presisi 2 angka desimal/sen (`REAL` di SQLite, `NUMERIC(18, 2)` di PostgreSQL).
- **ADR-004**: Pembulatan reward memakai pembagian bulat `amount * percentage // 100` (sisa pembulatan dan kelebihan batas masuk ke `savings_allocation`).
- **ADR-005**: Pemisahan jelas antara `core_budget_expense`, `reward_expense`, dan `total_cash_outflow`.
- **ADR-006**: Penutupan akhir periode (`period_closed`, `closed_at`) butuh konfirmasi manual dan mengunci perubahan transaksi sampai dibuka kembali.
- **ADR-007**: Sisa akhir minggu mengambil `closing_rollover` hari terakhir yang sudah berjalan dalam minggu tersebut.
- **ADR-008**: Batas bulanan selalu menahan jatah harian (`effective_available_today <= max(0, monthly_remaining_before_today)`).
- **ADR-009**: Pengaman `is_safe_dummy_db_path()` memastikan operasi reset menolak database produksi.

---

## ADR-010: Pengaman Rollover Hanya Menahan Sisa Lebih (Minus Tetap 100%)
- **Keputusan**: `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer` hanya membatasi sisa lebih (`opening_rollover > 0`). Bila hari sebelumnya minus (`opening_rollover < 0`), minus tetap terbawa penuh.
- **Alasan**: Mencegah sisa hemat memicu belanja berlebihan sambil menjaga angka tetap jujur saat ada defisit.

## ADR-011: Hitung Ulang Saldo Otomatis & Tautan Biaya Admin Transfer
- **Keputusan**: `accounts.current_balance` selalu dihitung ulang dari rumus tunggal pada transaksi, pemasukan, transfer, rekonsiliasi, automasi rekening, utang/piutang, mutasi aset, dan setoran target. Biaya admin transfer (`fee_amount > 0`) ditautkan lewat `fee_transaction_id`.
- **Alasan**: Mencegah selisih saldo saat transaksi diubah atau dihapus serta menghindari pemotongan saldo ganda.

## ADR-012: Cegah Data Ganda CSV Lewat `idempotency_hash`
- **Keputusan**: Hash SHA-256 dibentuk dari `kind | account_id | date | amount | normalized_description | occurrence_index` dengan partial unique index di SQLite dan PostgreSQL.
- **Alasan**: Dua pembelian identik di hari yang sama dalam satu file tetap tercatat, tetapi unggah ulang file CSV yang sama otomatis melewati baris ganda.

## ADR-013: Lazy Adapter PostgreSQL untuk Kesiapan Opsional
- **Keputusan**: `repositories/postgres_repositories.py` memuat driver `psycopg` / `psycopg2` hanya saat `DATABASE_URL` benar-benar digunakan, disertai skema `database/postgres_schema.sql` dengan RLS.
- **Alasan**: Pemakaian SQLite lokal dan produksi skala 1 pengguna tetap ringan tanpa beban dependency driver cloud.

## ADR-014: Migrasi Frontend ke FastAPI + SPA Tanpa Reload
- **Keputusan**: Mengganti Streamlit sepenuhnya dengan FastAPI (`web/`) dan SPA HTML/Vanilla CSS/Vanilla JS (`web/static/`) tanpa CDN grafik, serta `Dockerfile` dan `render.yaml`. (Tampilan visual selanjutnya berevolusi ke sistem desain Bento pada ADR-019.)
- **Alasan**: Menghilangkan reload penuh saat berpindah menu dan menjaga logika domain tetap terpisah di `services/`.

## ADR-015: Cold-Boot Bersih `Rp0` di Web App
- **Keputusan**: `ensure_clean_database_ready()` di `database/bootstrap.py` membuat database baru langsung terbuka bersih (`Rp0`, `sandbox_mode = "clean"`), sementara tombol **Isi Data Contoh** hanya aktif pada mode non-produksi.
- **Alasan**: Pengguna baru langsung bisa mencatat data pribadi tanpa menghapus data simulasi terlebih dahulu.

## ADR-016: Periode Berantai Lintas Bulan di Atas Slot `(year, month)`
- **Keputusan**: Menambahkan `effective_start_date` (migrasi `006`) dan `effective_end_date` (migrasi `012`) pada `budget_periods`, ditambah fungsi `start_new_period` dengan pemotongan otomatis periode sebelumnya yang masih terbuka dan validasi anti-overlap, tanpa membongkar kunci unik `(year, month)`.
- **Alasan**: Mendukung siklus gajian atau periode fleksibel lintas bulan sambil menghindari risiko migrasi ulang kunci utama dan foreign key pada database pengguna.

## ADR-017: Penyederhanaan Pos Terkunci ke Harian vs Non-Harian & Penghapusan Gimmick
- **Keputusan**: Mengganti konsep UI Pos Terkunci dengan pembagian sederhana **Harian vs Non-Harian** (`categories.budget_scope` pada migrasi `011` dan pengecualian per transaksi), serta menghapus elemen UI yang membingungkan seperti *Kas 3 Lapis*, *Evaluasi Reward*, *Salurkan Tabungan*, dan *Indikator Kinerja Budget*. Tabel `locked_pockets`, endpoint `/api/locked-pockets`, dan tab Sheets `Pos_Terkunci` tetap dipertahankan demi kompatibilitas data historis.
- **Alasan**: Memperjelas angka harian utama tanpa merusak riwayat transaksi atau sinkronisasi Google Sheets pengguna lama.

## ADR-018: Pemecahan `budget_service.py` Menjadi 7 Domain Mixin
- **Keputusan**: Memecah `services/budget_service.py` menjadi orkestrator ringkas (~208 baris) dengan 7 mixin di `services/mixins/` (`core`, `ledger`, `planner`, `debt_split`, `wealth`, `recurring`, `analytics`) ditambah `_shared.py`.
- **Alasan**: Mempermudah pemeliharaan, review PR, dan pengujian tanpa mengubah kontrak method publik maupun perilaku bisnis.

## ADR-019: Desain Ergonomis Bento 3 Kolom, Palet Ramah Mata & Anti-Jargon (`DESIGN.md`)
- **Keputusan**: Mengadopsi **Top Pill Navigation** di desktop, **Bottom Bar dengan tombol `+` di tengah** di mobile, tata letak **Bento 3 kolom** pada Ringkasan, palet off-white `#F5F6F4` dengan aksen emerald `#0F766E` (Harian) vs terracotta `#C2410C` (Non-Harian) dan anchor charcoal `#1C2120` (serta mode gelap `#121514`) yang memenuhi WCAG AA, serta 4 grafik statistika dalam bahasa sehari-hari bebas em-dash/en-dash.
- **Alasan**: Mengurangi kelelahan mata saat meninjau angka lama, mempercepat pencatatan di HP, dan memastikan wawasan statistik langsung dipahami tanpa istilah teknis.

## ADR-020: SQLite WAL + Google Sheets 2 Arah + Golden Master Test untuk Proyek Pribadi 1 Pengguna
- **Keputusan**: Memilih **SQLite WAL** sebagai penyimpanan utama yang dipasangkan dengan **Google Sheets 2 arah (10 tab) + backup WAL & rollback otomatis**, serta **Golden Master test lintas 2 periode** di `pytest`. Migrasi ke **PostgreSQL / Supabase** diparkir sebagai opsi pasca-pakai, sedangkan **Playwright CI** dan **Uptime Ping** dicoret.
- **Alasan**: Untuk aplikasi pribadi 1 pengguna, kombinasi SQLite WAL + Sheets sudah memberi ketahanan data dan biaya operasional minimal tanpa kompleksitas infrastruktur berlebih.
