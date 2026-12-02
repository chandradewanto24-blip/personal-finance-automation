# Dokumen Kebutuhan Produk — Phase 2 Personal Auto-Finance

## 1. Tujuan Produk

**Personal Auto-Finance (Phase 2)** memperluas MVP Kontrol Budget Phase 1 menjadi sistem manajemen keuangan pribadi end-to-end yang memadukan:
1. Disiplin kontrol belanja harian berbasis **Rollover Guardrails**
2. Pencatatan kekayaan & arus kas nyata melalui **Multi-Account Personal Ledger**
3. Otomatisasi pencatatan cepat via **Smart Quick-Input** & **Batch Auto-Import CSV**
4. Kesiapan migrasi cloud melalui **PostgreSQL / Supabase + Row Level Security (RLS)**

Seluruh aturan inti Phase 1 tetap berlaku tanpa pengecualian: integer rupiah murni tanpa `float`, pemisahan `core_budget_expense` vs `reward_expense` vs `total_cash_outflow`, penutupan & konfirmasi periode akhir bulan, dan kunci mutasi periode tertutup.

---

## 2. Ruang Lingkup Fungsional (Phase 1 + Phase 2)

| No | Modul | Ringkasan Kemampuan |
|---|---|---|
| 1 | Dashboard | 6 komponen Rollover UX harian + peringatan Rollover Guardrails + 6 kartu Arus Kas (Core, Reward, Total Outflow, Cash Inflow, Net Cash Flow, Net Worth Ledger) + KPI + Forecast + Status Reward + 3 grafik Plotly. |
| 2 | Pengaturan Budget & Rollover Guardrails | Target `monthly_budget`, `default_daily_budget`, split 80/10/10, `maximum_reward`, serta 3 kontrol rollover Phase 2 (`rollover_release_percentage`, `max_daily_rollover_cap`, `protected_savings_buffer`). |
| 3 | Pencatatan Pengeluaran | Input integer rupiah dengan kategori wajib, opsional tautan **Akun Sumber Dana**, `is_reward`, `is_complete`, dan kunci periode tertutup. |
| 4 | Auto-Input & Batch Import | **Smart Quick-Input** bahasa alami Indonesia (pengeluaran, reward, pemasukan, transfer + biaya admin) dengan pratinjau 1-klik editable; **Batch Auto-Import CSV** dengan pemetaan kolom fleksibel, auto-kategorisasi, deduplikasi `idempotency_hash`, dan dry-run preview wajib. |
| 5 | Riwayat Transaksi | Filter kategori/jenis/terhapus, kolom Akun, edit (termasuk ganti akun dengan recalculation saldo otomatis), soft delete, dan restore. |
| 6 | Akun & Saldo (Personal Ledger) | Net worth & saldo likuid/tabungan/reward wallet, CRUD akun (`bank`, `ewallet`, `cash`, `savings`, `reward_wallet`), pencatatan pemasukan, transfer antar-akun + biaya admin, dan rekonsiliasi saldo aktual. |
| 7 | Ringkasan Harian, Mingguan & Bulanan/KPI | Audit rollover & guardrail harian, agregasi Senin–Minggu (*Saldo Rollover Akhir Minggu*), 8 KPI, batas harian sisa bulan, dan forecast akhir bulan. |
| 8 | Evaluasi Reward & Penyaluran | Penutupan & konfirmasi akhir bulan, reopen periode, pembulatan reward integer langsung, serta tombol **Salurkan Alokasi ke Tabungan & Dompet Reward** (sekali per periode tertutup & *unlocked*). |
| 9 | Pengaturan, Cloud Readiness & Dummy Data | Default `application_settings` (termasuk default rollover guardrails), status backend `SQLite` vs `DATABASE_URL` PostgreSQL/Supabase, dan manajemen *init*/*seed*/*reset* dummy DB. |

---

## 3. Batasan & Roadmap Selanjutnya (Phase 3+)

Fitur di luar Phase 2 (kandidat Phase 3+):
- OCR struk berbasis vision API, sinkronisasi langsung API bank/open banking, bot WhatsApp/Telegram, dan aplikasi mobile native.
- Autentikasi UI login Supabase end-to-end & multi-currency.
