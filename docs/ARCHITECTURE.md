# Dokumen Arsitektur — Phase 1 Budget Control MVP

## 1. Prinsip Arsitektur

Arsitektur aplikasi dirancang dengan prinsip **Separation of Concerns** (pemisahan tanggung jawab) dan **Dependency Inversion** (pembalikan ketergantungan) agar:
1. **Business logic tidak bergantung pada Streamlit** — seluruh perhitungan budget, rollover, forecast, KPI, dan reward dapat dijalankan dan diuji lewat Pytest tanpa memuat antarmuka web.
2. **Business logic tidak bergantung pada SQLite** — lapisan layanan (`services/`) hanya berkomunikasi dengan kontrak antarmuka (`repositories/interfaces.py`), bukan query SQLite langsung.
3. **Siap migrasi ke PostgreSQL / Supabase di Phase 2** — mengganti database cukup dengan menulis implementasi repository PostgreSQL baru tanpa menulis ulang aturan bisnis.
4. **Source of Truth tunggal** — tidak ada cache snapshot harian yang berisiko basi (*stale*); seluruh angka dihitung ulang secara deterministik dari `transactions` dan `budget_periods`.

---

## 2. Diagram Lapisan & Arah Dependensi

```mermaid
flowchart TD
    UI["Presentation Layer<br/>(app.py, pages/, components/)"]
    SVC["Application & Domain Services<br/>(services/budget_service.py,<br/>budget_engine.py, reward_engine.py)"]
    MODEL["Domain Models & Validation<br/>(models/domain.py, models/validators.py)"]
    CFG["Centralized Config & Utils<br/>(config/settings.py, utils/)"]
    IFACE["Repository Interfaces<br/>(repositories/interfaces.py)"]
    SQLITE["SQLite Repositories & DB<br/>(repositories/sqlite_repositories.py,<br/>database/connection.py, migrations.py)"]
    PG["Phase 2 Target<br/>(PostgreSQL / Supabase Repositories)"]

    UI --> SVC
    UI --> CFG
    SVC --> MODEL
    SVC --> CFG
    SVC --> IFACE
    SQLITE -. "implements" .-> IFACE
    PG -. "future Phase 2 implements" .-> IFACE
```

---

## 3. Tanggung Jawab Setiap Folder

| Folder / File | Tanggung Jawab |
|---|---|
| `app.py` | Entry point multipage Streamlit menggunakan `st.navigation`, inisialisasi schema idempotent, dan sidebar bersama. |
| `pages/` | 9 halaman antarmuka Streamlit berbahasa Indonesia dengan nama file Bahasa Inggris. Hanya mengelola input/tampilan dan memanggil `BudgetControlService`. |
| `components/` | Komponen visual dapat ulang: stylesheet CSS, kartu metrik, badge status berbasis ikon+teks+warna, grafik Plotly, dan sidebar periode aktif. |
| `services/` | Seluruh aturan bisnis inti (`budget_engine.py`, `reward_engine.py`) dan orkestrasi layanan (`budget_service.py`). Bebas Streamlit. |
| `repositories/` | Kontrak interface repository (`interfaces.py`) dan implementasi SQLite (`sqlite_repositories.py`) dengan parameterized query. |
| `models/` | Dataclass entitas domain & ringkasan laporan (`domain.py`) serta validator ketat integer rupiah (`validators.py`). |
| `database/` | Pengelola koneksi SQLite (`connection.py`), migrasi skema berversi & idempotent (`migrations.py`), generator dummy data aman (`seed.py`), dan CLI (`cli.py`). |
| `config/` | Sumber kebenaran tunggal untuk threshold KPI, kebijakan reward, batas validasi, path database dummy, dan guardrail keamanan reset (`settings.py`). |
| `utils/` | Pemformatan standar Indonesia (`Rp100.000`, persentase aman tanpa NaN/Inf) dan perhitungan kalender (28/29/30/31 hari, minggu Senin–Minggu). |
| `tests/` | Suite uji otomatis Pytest menggunakan temporary database terpisah (`tmp_path`). |
| `docs/` | Dokumentasi produk, arsitektur, aturan bisnis, data model, keputusan desain, dan rencana pengujian. |

---

## 4. Penjelasan Istilah Teknis Penting

- **Separation of Concerns**: Memisahkan kode tampilan (UI), aturan bisnis, dan akses database ke folder terpisah agar mudah dirawat, diuji, dan dikembangkan.
- **Repository Pattern**: Pola desain yang membungkus akses database di balik kontrak antarmuka (interface), sehingga mengganti SQLite ke PostgreSQL/Supabase tidak mengganggu perhitungan budget.
- **Source of Truth**: Sumber data utama yang paling dipercaya (yaitu tabel `transactions` dan `budget_periods`). Data ringkasan harian/mingguan selalu diturunkan langsung dari sumber ini.
- **Deterministic Recalculation**: Perhitungan yang selalu menghasilkan angka persis sama untuk input yang sama, tanpa efek samping tersembunyi.
- **Idempotent Migration**: Proses inisialisasi/migrasi skema database yang aman dijalankan berulang kali tanpa error dan tanpa menimpa data yang sudah ada.
- **Soft Delete**: Menghapus transaksi dengan mengisi kolom `deleted_at` (bukan menghapus baris fisik) agar riwayat tetap dapat diaudit dan dipulihkan bila perlu.

---

## 5. Jalur Migrasi ke Phase 2 (PostgreSQL / Supabase)

Ketika Product Owner menyetujui Phase 2:
1. Tambahkan `repositories/postgres_repositories.py` yang mengimplementasikan `BudgetPeriodRepository`, `CategoryRepository`, `TransactionRepository`, dan `SettingsRepository`.
2. Konversikan migrasi SQLite (`INTEGER`, `TEXT`) ke skema PostgreSQL (`BIGINT`, `DATE`, `TIMESTAMPTZ`, `BOOLEAN`) dengan penambahan kolom `user_id` untuk Row Level Security (RLS).
3. Tambahkan factory `BudgetControlService.from_postgres(...)` di composition root.
4. Seluruh kode di `services/budget_engine.py`, `services/reward_engine.py`, `models/`, `config/`, dan hampir seluruh `pages/` tetap bekerja tanpa penulisan ulang logika inti.
