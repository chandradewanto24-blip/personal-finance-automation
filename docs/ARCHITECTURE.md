# Dokumen Arsitektur — Phase 2 Personal Auto-Finance

## 1. Prinsip Arsitektur

Arsitektur aplikasi mempertahankan **Layered Architecture**, **Separation of Concerns**, dan **Dependency Inversion**:
1. **Business logic bebas Streamlit**: seluruh perhitungan budget, rollover guardrails, ledger, parser bahasa alami, dan CSV importer berjalan di `services/` dan teruji penuh oleh Pytest.
2. **Backend-agnostic via Repository Interfaces**: `services/budget_service.py` hanya bergantung pada 8 kontrak abstrak di `repositories/interfaces.py`.
3. **Dual Backend Ready (SQLite Default + PostgreSQL/Supabase Lazy Adapter)**:
   - Lokal tanpa `DATABASE_URL`: memakai `repositories/sqlite_repositories.py` tanpa perlu driver PostgreSQL.
   - Cloud dengan `DATABASE_URL=postgresql://...`: `BudgetControlService.from_env()` otomatis memakai `repositories/postgres_repositories.py` (lazy import `psycopg`/`psycopg2`).
4. **Source of Truth & Deterministic Recalculation**:
   - Seluruh metrik budget/rollover/KPI dihitung deterministik dari `transactions`, `income_entries`, dan `budget_periods`.
   - `accounts.current_balance` selalu dihitung ulang secara deterministik dari `initial_balance + active_incomes - active_expenses - transfers_out + transfers_in + reconciliation_discrepancies`.

---

## 2. Diagram Arsitektur Phase 2

```mermaid
flowchart TD
    UI["Presentation Layer (5 Workspace Fokus + Kalender Budget)<br/>app.py, pages/, components/, utils/ui_theme.py"]
    AUTO["Automation Services<br/>services/smart_parser.py<br/>services/statement_importer.py"]
    SVC["Core Application & Domain Services<br/>services/budget_service.py<br/>budget_engine.py, reward_engine.py"]
    MODEL["Domain Models & Strict Validators<br/>models/domain.py, models/validators.py"]
    CFG["Centralized Config & Env Detection<br/>config/settings.py, utils/"]
    IFACE["8 Repository Interfaces<br/>repositories/interfaces.py"]
    SQLITE["SQLite Backend (Default Lokal + Cold-Boot Bootstrap)<br/>repositories/sqlite_repositories.py<br/>database/migrations.py (001-003), database/bootstrap.py"]
    PG["PostgreSQL / Supabase Backend (DATABASE_URL)<br/>repositories/postgres_repositories.py<br/>database/postgres_schema.sql (RLS)"]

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

## 3. Tanggung Jawab Modul Utama Phase 2 & UI/UX Overhaul

| Modul | Tanggung Jawab |
|---|---|
| `services/smart_parser.py` | Mengurai kalimat singkat Indonesia (pengeluaran, reward, pemasukan, transfer + admin fee) dengan aritmetika `Decimal` → `int` serta *keyword auto-categorization*. |
| `services/statement_importer.py` | Dry-run preview CSV mutasi bank/e-wallet fleksibel (Debit/Kredit atau Amount+Tipe), deduplikasi SHA-256 `idempotency_hash`, dan commit aman lewat `BudgetControlService`. |
| `repositories/postgres_repositories.py` | Implementasi lengkap 8 kontrak repository untuk PostgreSQL / Supabase dengan lazy loading `psycopg`/`psycopg2`. |
| `database/postgres_schema.sql` | DDL PostgreSQL/Supabase dengan tipe `BIGINT` untuk rupiah, `UUID user_id`, indeks unik `idempotency_hash`, dan kebijakan **Row Level Security (RLS)** per pengguna. |
| `database/bootstrap.py` | Auto-seed cold-boot idempotent saat SQLite masih kosong (memastikan aplikasi langsung siap di Streamlit Cloud tanpa pesan kosong). |
| `components/budget_calendar.py` | Kalender Budget Bulanan Interaktif (Sen–Min) dengan klasifikasi status harian, ikon reward `★`, dan panel drill-down + tambah transaksi per tanggal. |
| `utils/ui_theme.py` & `utils/period_selection.py` | Design system fintech tenang (`#F8FAFC`, `#FFFFFF`, `#0F766E`, `tabular-nums`) dan pemilih otomatis periode `open` terbaru. |
| `pages/command_center.py` .. `pages/settings_hub.py` | 5 workspace fokus: **Ringkasan & Kalender**, **Transaksi & Auto-Input**, **Dompet & Saldo**, **Analitik & Reward**, dan **Pengaturan**. |
