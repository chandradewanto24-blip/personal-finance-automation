# Dokumen Kebutuhan Produk — Phase 1 Budget Control MVP (Aligned)

## 1. Tujuan Produk

Aplikasi **Personal Finance Automation (Phase 1)** membangun sistem kontrol budget harian yang dinamis, jujur terhadap arus kas keluar, dan memiliki disiplin konfirmasi akhir bulan menggunakan **dummy data sintetis** pada lingkungan lokal sebelum berlanjut ke Phase 2 (PostgreSQL/Supabase).

---

## 2. Ruang Lingkup Phase 1 (In-Scope & Product-Rule Alignment)

| No | Modul | Ringkasan Kemampuan |
|---|---|---|
| 1 | Dashboard | Menampilkan 6 komponen Rollover UX harian secara terpisah, ringkasan 3 komponen Arus Kas Keluar (*Pengeluaran Budget Utama*, *Pengeluaran Reward*, *Total Arus Kas Keluar*), KPI budgeting, forecast, status reward, dan 3 grafik Plotly interaktif berlabel transparan. |
| 2 | Pengaturan Budget | Konfigurasi `monthly_budget`, `default_daily_budget`, split alokasi (80/10/10), `maximum_reward`, serta tampilan status periode (*Terbuka* vs *Tertutup*). |
| 3 | Pencatatan Pengeluaran | Form pencatatan transaksi harian dengan validasi ketat integer rupiah, kategori wajib, `is_reward`, `is_complete`, serta penolakan otomatis pada periode tertutup. |
| 4 | Riwayat Transaksi | Tabel transaksi terfilter, ringkasan 4 kartu termasuk *Total Arus Kas Keluar*, **Edit Transaksi**, **Soft Delete**, dan **Restore** (ketiganya dikunci saat periode tertutup). |
| 5 | Ringkasan Harian | Audit lengkap 6 komponen harian + guardrail batas bulanan + penjelasan rollover positif sebagai kapasitas (bukan rekomendasi belanja). |
| 6 | Ringkasan Mingguan | Agregasi kalender Senin–Minggu termasuk *partial week*, kolom *Total Arus Kas Keluar*, serta label jelas **Saldo Rollover Akhir Minggu**. |
| 7 | Ringkasan Bulanan & KPI | Ringkasan Arus Kas Keluar bulanan, monitoring 8 KPI budgeting, batas harian sisa bulan, dan forecast akhir bulan. |
| 8 | Evaluasi Reward & Penutupan Periode | Panel konfirmasi akhir bulan (*"Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."*), tombol Tutup & Buka Kembali Periode via service layer, label dinamis (*Surplus berdasarkan transaksi tercatat* vs *Penghematan periode terkonfirmasi*), serta pembulatan integer `amount * percentage // 100`. |
| 9 | Pengaturan & Dummy Data | Pengaturan default sistem (`application_settings`) serta kontrol *init*, *seed*, dan *reset* database dummy (4 skenario periode UAT). |

---

## 3. Batasan Eksplisit (Out-of-Scope Phase 1 — Planned Phase 2+)

Fitur berikut sengaja **belum diimplementasikan pada Phase 1** dan disiapkan untuk evaluasi Phase 2:
- **Kontrol rollover lanjutan**: *configurable rollover release percentage*, *maximum usable daily rollover*, dan *protected savings buffer*
- **Ledger & Saldo**: manajemen *Account & Saldo*, pencatatan *Income*, *Transfer antar-account*, *Reconciliation*, serta buku besar saldo dompet reward lintas bulan
- **Platform Produksi**: migrasi Supabase / PostgreSQL, *Authentication*, *Row Level Security (RLS)*, *Deployment* production
- **Otomasi Lanjutan**: OCR struk, import rekening bank, AI categorization, external API, WhatsApp/Telegram bot, native mobile app, serta penggunaan data finansial pribadi nyata
