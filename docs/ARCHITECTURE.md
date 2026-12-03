# Dokumen Arsitektur - Catatan Keuangan & Budget Harian

## 1. Prinsip Utama

Struktur kode dipisah per lapisan supaya rapi, mudah diuji, dan tidak terikat ke satu jenis database:
1. **Aturan hitung terpisah dari Streamlit**: semua perhitungan budget, rollover, saldo rekening, parser kalimat, dan impor CSV ada di `services/` sehingga bisa diuji langsung lewat Pytest.
2. **Bebas pindah database lewat Repository Interfaces**: `services/budget_service.py` hanya bicara dengan 8 kontrak di `repositories/interfaces.py`.
3. **Dua pilihan database (SQLite lokal & PostgreSQL/Supabase cloud)**:
   - Tanpa `DATABASE_URL`: memakai `repositories/sqlite_repositories.py` tanpa perlu driver PostgreSQL.
   - Dengan `DATABASE_URL=postgresql://...`: `BudgetControlService.from_env()` otomatis memakai `repositories/postgres_repositories.py` (memuat `psycopg` atau `psycopg2` hanya saat dipakai).
4. **Satu sumber data & hitung ulang otomatis**:
   - Semua angka budget, rollover, dan indikator dihitung langsung dari `transactions`, `income_entries`, dan `budget_periods`.
   - `accounts.current_balance` selalu dihitung ulang dari `initial_balance + active_incomes - active_expenses - transfers_out + transfers_in + reconciliation_discrepancies`.

---

## 2. Diagram Arsitektur

```mermaid
flowchart TD
    UI["Lapisan Tampilan (5 Menu Utama + Kalender Budget)<br/>app.py, pages/, components/, utils/ui_theme.py"]
    AUTO["Layanan Otomatisasi<br/>services/smart_parser.py<br/>services/statement_importer.py"]
    SVC["Layanan Inti & Rumus<br/>services/budget_service.py<br/>budget_engine.py, reward_engine.py"]
    MODEL["Model Data & Validator<br/>models/domain.py, models/validators.py"]
    CFG["Pengaturan & Deteksi Env<br/>config/settings.py, utils/"]
    IFACE["8 Kontrak Repository<br/>repositories/interfaces.py"]
    SQLITE["Backend SQLite (Mode Simulasi & Pribadi Lokal)<br/>repositories/sqlite_repositories.py<br/>database/migrations.py (001-003), database/bootstrap.py"]
    PG["Backend PostgreSQL / Supabase (DATABASE_URL)<br/>repositories/postgres_repositories.py<br/>database/postgres_schema.sql (RLS)"]

    UI --> SVC
    UI --> AUTO
    AUTO --> SVC
    SVC --> MODEL
    SVC --> CFG
    SVC --> IFACE
    SQLITE -. "implements" .-> IFACE
    PG -. "implements (lazy driver)" .-> IFACE
```

---

## 3. Peran Modul Utama

| Modul | Peran |
|---|---|
| `services/smart_parser.py` | Mengurai kalimat singkat bahasa Indonesia (pengeluaran, reward, pemasukan, transfer + biaya admin) memakai `Decimal` ke `int`, serta menebak kategori otomatis. |
| `services/statement_importer.py` | Membuat pratinjau CSV mutasi bank/e-wallet (Debit/Kredit atau Nominal + Tipe), mencegah data ganda lewat SHA-256 `idempotency_hash`, dan menyimpan lewat `BudgetControlService`. |
| `repositories/postgres_repositories.py` | Implementasi 8 kontrak repository untuk PostgreSQL / Supabase dengan lazy loading `psycopg` / `psycopg2`. |
| `database/postgres_schema.sql` | Skema PostgreSQL/Supabase memakai `BIGINT` untuk rupiah, `UUID user_id`, indeks unik `idempotency_hash`, dan aturan **Row Level Security (RLS)** per pengguna. |
| `database/bootstrap.py` | Menyiapkan database lokal saat pertama dibuka (isi data contoh saat mode simulasi, atau biarkan kosong saat pengguna memilih Mulai dari 0). |
| `components/budget_calendar.py` | Kalender Budget Bulanan (Senin sampai Minggu) beserta status harian, tanda reward `★`, dan Panel Detail Tanggal + form tambah cepat. |
| `components/__init__.py` | Ekspor komponen secara lazy lewat `__getattr__` agar tidak memicu circular import antar modul UI. |
| `utils/ui_theme.py` & `utils/period_selection.py` | Tema tampilan modern (`#F8FAFC`, `#FFFFFF`, `#0F766E`, angka rapi `tabular-nums`) dan pemilih otomatis bulan aktif terbaru. |
| `pages/command_center.py` .. `pages/settings_hub.py` | 5 halaman utama: **Ringkasan & Kalender**, **Transaksi**, **Dompet & Saldo**, **Analitik & Reward**, dan **Pengaturan**. |
