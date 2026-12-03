# Catatan Keputusan Desain (ADR)

Dokumen ini mencatat keputusan penting dalam perancangan aplikasi, mulai dari fondasi aturan akuntansi sampai perombakan frontend ke FastAPI dan web modern.

---

## ADR-001 s.d. ADR-009 (Aturan Dasar yang Tetap Berlaku)
- **ADR-001**: SQLite lokal dipasang di balik Repository Interfaces (`repositories/interfaces.py`).
- **ADR-002**: Perhitungan budget dihitung langsung dari data transaksi tanpa tabel snapshot harian terpisah.
- **ADR-003**: Semua uang memakai bilangan bulat rupiah (`int` / `BIGINT`) dan `Decimal` untuk rasio; `float` ditolak.
- **ADR-004**: Pembulatan reward memakai pembagian bulat `amount * percentage // 100` (sisa pembulatan dan kelebihan batas masuk ke `savings_allocation`).
- **ADR-005**: Pemisahan jelas antara `core_budget_expense`, `reward_expense`, dan `total_cash_outflow = core + reward`.
- **ADR-006**: Penutupan akhir bulan (`period_closed`, `closed_at`) butuh konfirmasi manual dan mengunci perubahan transaksi sampai dibuka lagi.
- **ADR-007**: Sisa akhir minggu mengambil `closing_rollover` hari terakhir yang sudah berjalan dalam minggu itu (bukan penjumlahan tiap hari).
- **ADR-008**: Batas bulanan selalu menahan jatah harian (`effective_available_today <= max(0, monthly_remaining_before_today)`).
- **ADR-009**: Pengaman `is_safe_dummy_db_path()` memastikan operasi reset menolak database produksi.

---

## ADR-010: Batas Tambahan Harian Hanya Menahan Sisa Lebih (Minus Tetap 100%)
- **Keputusan**: `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer` hanya membatasi sisa lebih (`opening_rollover > 0`) dan mengurangi sisa bulanan yang boleh dibelanjakan (`monthly_remaining - protected_savings_buffer`). Kalau hari sebelumnya minus (`opening_rollover < 0`), minusnya tidak pernah dikurangi.
- **Alasan**: Mencegah sisa hemat memicu belanja berlebihan, sambil tetap jujur kalau ada minus yang harus ditutup.

## ADR-011: Hitung Ulang Saldo Otomatis & Tautan Biaya Admin Transfer
- **Keputusan**: `accounts.current_balance` selalu dihitung ulang dari rumus tunggal (`initial_balance + incomes - expenses - transfers_out + transfers_in + reconciliations`). Saat ada transfer dengan biaya admin (`fee_amount > 0`), pokok transfer disimpan di `account_transfers`, sedangkan biaya admin otomatis dicatat sebagai satu baris `transactions` yang tertaut lewat `fee_transaction_id`.
- **Alasan**: Mencegah selisih saldo saat transaksi diubah, dihapus, atau dipulihkan; menghindari pemotongan saldo ganda; dan memastikan hanya biaya admin nyata yang masuk `core_budget_expense`.

## ADR-012: Cegah Data Ganda CSV Lewat `idempotency_hash` dengan Indeks Kemunculan
- **Keputusan**: Hash SHA-256 dibentuk dari `kind | account_id | date | amount | normalized_description | occurrence_index`, ditambah partial unique index di SQLite dan PostgreSQL.
- **Alasan**: Dua pembelian yang sama persis di hari yang sama dalam satu file mutasi tetap bisa masuk keduanya, tapi unggah ulang file CSV yang sama otomatis melewati semua baris ganda.

## ADR-013: Lazy Adapter PostgreSQL untuk Kesiapan Cloud / Supabase
- **Keputusan**: `repositories/postgres_repositories.py` memuat `psycopg` (v3) atau `psycopg2` (v2) hanya ketika koneksi Postgres benar-benar dibuka lewat `DATABASE_URL`, disertai skema `database/postgres_schema.sql` dengan Row Level Security (RLS).
- **Alasan**: Pemakaian lokal dengan SQLite tetap ringan tanpa butuh driver Postgres, sementara pindah ke Supabase / PostgreSQL cukup mengatur `DATABASE_URL` dan memasang `psycopg[binary]`.

## ADR-014: Migrasi Frontend ke FastAPI + SPA Mobile-First (Tanpa Mengubah Rumus Inti)
- **Keputusan**: Mengganti Streamlit sepenuhnya dengan FastAPI (`web/`) dan SPA HTML/Vanilla CSS/Vanilla JS (`web/static/`) yang memakai tema bawaan Bank Indonesia Light + toggle TradingView Dark, grafik SVG tanpa CDN eksternal, panel samping geser (desktop) / bottom sheet (HP), ekspor Excel 6 sheet (`openpyxl`), serta `Dockerfile` + `render.yaml` (`--workers 1` dan `RLock` untuk SQLite). Versi Streamlit lama diarsipkan di tag git `backup-streamlit`.
- **Alasan**: Menghilangkan reload halaman penuh saat klik tombol/tab, memberi pengalaman instan di HP maupun desktop, memisahkan utilitas kalender ke `utils/budget_calendar.py`, dan menjaga 100% rumus di `services/`, `models/`, dan `repositories/` tetap utuh.

## ADR-015: Cold-Boot Bersih 0 di Web App + Kompatibilitas Test Lama
- **Keputusan**: Menambahkan `ensure_clean_database_ready()` di `database/bootstrap.py` yang dipanggil oleh `lifespan` FastAPI agar database baru langsung mulai bersih dari `Rp0` (`sandbox_mode = "clean"`) dan tetap kosong saat refresh, sambil mempertahankan `ensure_database_ready()` untuk kompatibilitas backward test lama.
- **Alasan**: Pengguna baru bisa langsung mengisi data pribadinya dari nol tanpa perlu menghapus data demo dulu, sementara tombol **Isi Data Contoh** tetap tersedia 1 klik untuk simulasi.
