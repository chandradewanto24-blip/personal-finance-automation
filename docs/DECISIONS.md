# Catatan Keputusan Arsitektur & Desain (ADR) — Phase 1 & Phase 2

Dokumen ini merekam keputusan desain inti Phase 1 dan seluruh keputusan arsitektur baru pada Phase 2 (*Personal Auto-Finance*).

---

## ADR-001 s.d. ADR-009 (Baseline Phase 1 — Tetap Berlaku)
- **ADR-001**: SQLite lokal di balik Repository Interfaces (`repositories/interfaces.py`).
- **ADR-002**: Perhitungan *on-the-fly* deterministik tanpa tabel `daily_budget_snapshots`.
- **ADR-003**: Integer rupiah (`int` / `BIGINT`) dan `Decimal` untuk rasio/konversi; `float` ditolak.
- **ADR-004**: Pembulatan reward integer langsung `amount * percentage // 100` (residual & kelebihan cap → `savings_allocation`).
- **ADR-005**: Pemisahan `core_budget_expense`, `reward_expense`, dan `total_cash_outflow = core + reward`.
- **ADR-006**: Konfirmasi & penutupan periode akhir bulan (`period_closed`, `closed_at`) dengan kunci mutasi periode tertutup.
- **ADR-007**: Weekly closing rollover = `closing_rollover` hari berjalan terakhir dalam minggu (bukan penjumlahan).
- **ADR-008**: Guardrail `effective_available_today <= max(0, monthly_remaining_before_today)` & 6 komponen Rollover UX.
- **ADR-009**: Pengaman `is_safe_dummy_db_path()` agar `reset_dummy_database()` menolak database produksi.

---

## ADR-010: Rollover Guardrails Phase 2 Hanya Membatasi Rollover Positif (Defisit Tetap 100%)
- **Keputusan**: `rollover_release_percentage`, `max_daily_rollover_cap`, dan `protected_savings_buffer` hanya membatasi `opening_rollover > 0` serta mengurangi kapasitas sisa bulanan yang boleh dibelanjakan (`monthly_remaining - protected_savings_buffer`). Defisit (`opening_rollover < 0`) tidak pernah diperkecil.
- **Alasan**: Mencegah surplus harian memicu *lifestyle creep*, sekaligus menjaga disiplin pemulihan defisit tetap jujur dan 100% backward-compatible saat default (`100%`, `None`, `0`) digunakan.

## ADR-011: Perhitungan Saldo Akun Deterministik & Penautan Biaya Admin Transfer
- **Keputusan**: `accounts.current_balance` selalu dihitung ulang dari rumus sumber tunggal (`initial_balance + incomes - expenses - transfers_out + transfers_in + reconciliations`). Untuk transfer berbiaya admin (`fee_amount > 0`), pokok transfer disimpan pada `account_transfers`, sementara biaya admin otomatis dicatat sebagai satu baris `transactions` tertaut (`fee_transaction_id`).
- **Alasan**: Menghilangkan *balance drift* saat transaksi diedit/dihapus/dipulihkan, mencegah pengurangan ganda pada akun asal, dan memastikan hanya biaya admin nyata (bukan pokok transfer) yang dihitung dalam `core_budget_expense`.

## ADR-012: Deduplikasi Impor CSV via `idempotency_hash` dengan Indeks Kemunculan Intra-File
- **Keputusan**: Hash SHA-256 dibentuk dari `kind | account_id | date | amount | normalized_description | occurrence_index` dengan `occurrence_index` menghitung kemunculan identik dalam file CSV yang sama, ditambah partial unique index di SQLite dan PostgreSQL.
- **Alasan**: Dua pembelian identik yang sah di hari yang sama dalam satu mutasi bank tetap dapat diimpor keduanya, namun mengunggah ulang file CSV yang sama akan otomatis melewatkan 100% baris duplikat.

## ADR-013: Lazy PostgreSQL Driver Adapter untuk Kesiapan Cloud / Supabase
- **Keputusan**: `repositories/postgres_repositories.py` memuat `psycopg` (v3) atau `psycopg2` (v2) secara lazy hanya ketika koneksi Postgres dibuka melalui `DATABASE_URL`, disertai skema `database/postgres_schema.sql` lengkap dengan Row Level Security (RLS).
- **Alasan**: Pengembangan lokal dengan SQLite tetap ringan tanpa ketergantungan driver Postgres, sementara transisi ke Supabase / PostgreSQL cukup mengatur `DATABASE_URL` dan menginstal `psycopg[binary]`.
