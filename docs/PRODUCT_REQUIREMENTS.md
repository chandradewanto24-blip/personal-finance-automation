# Dokumen Kebutuhan Produk - Catatan Keuangan & Budget Harian

## 1. Tujuan Produk

Aplikasi **Catatan Keuangan** membantu pengguna mengatur belanja harian dan memantau saldo rekening dalam satu tempat:
1. Jaga disiplin belanja harian dengan rollover dan **Batas Tambahan Harian**.
2. Pantau semua rekening dan arus kas lewat **Dompet & Saldo**.
3. Percepat pencatatan lewat **Catat Cepat 1 baris** dan **Impor Mutasi CSV**.
4. Siap dipakai di cloud lewat **PostgreSQL / Supabase + Row Level Security (RLS)**.

Semua aturan dasar tetap berlaku tanpa pengecualian:
- Semua angka rupiah memakai bilangan bulat (`int`, tanpa `float`).
- `core_budget_expense`, `reward_expense`, dan `total_cash_outflow` selalu dipisah jelas.
- Penutupan akhir bulan butuh konfirmasi manual, dan bulan yang sudah ditutup terkunci sampai dibuka lagi.

---

## 2. Daftar Fitur di 5 Menu Utama

| No | Menu / Modul | Ringkasan Kemampuan |
|---|---|---|
| 1 | **Ringkasan & Kalender** (`pages/command_center.py`) | Tampilan 2 kolom (65% kiri, 35% kanan). Kolom kiri memuat Catat Cepat 1 baris, kartu utama Sisa Jatah Hari Ini, Kalender Budget Bulanan (Senin sampai Minggu), dan 6 kartu ringkasan arus kas. Kolom kanan memuat Panel Detail Tanggal yang langsung terbuka di hari ini. Saat data kosong (Mulai dari 0), muncul panduan 3 langkah. |
| 2 | **Transaksi** (`pages/transactions_hub.py`) | Tab Catat Cepat & Manual (pengeluaran, reward, pemasukan, transfer + biaya admin), Tab Impor Mutasi CSV (pemetaan kolom fleksibel, tebak kategori otomatis, cegah data ganda `idempotency_hash`, pratinjau wajib), dan Tab Riwayat Transaksi (filter, ubah, hapus, dan pulihkan). |
| 3 | **Dompet & Saldo** (`pages/wallets_ledger.py`) | Total saldo semua akun, saldo siap pakai, tabungan, dompet reward, kartu per akun, catat pemasukan, transfer antar akun + biaya admin, cocokkan saldo aktual, serta tambah/ubah/hapus akun (`bank`, `ewallet`, `cash`, `savings`, `reward_wallet`). |
| 4 | **Analitik & Reward** (`pages/analytics_reward.py`) | Tab Tren & Ringkasan Bulanan (3 grafik Plotly, 8 indikator kesehatan budget, rincian mingguan Senin sampai Minggu, dan rincian harian). Tab Evaluasi Reward & Tutup Periode (konfirmasi akhir bulan, buka lagi periode, pembagian Tabungan/Reward/Cadangan, dan tombol pindah dana ke Tabungan & Dompet Reward). |
| 5 | **Pengaturan** (`pages/settings_hub.py`) | Tab Target Budget (atur, ubah, hapus target bulanan, jatah harian, pembagian 80/10/10, batas maks reward, dan 3 kontrol sisa kemarin), Tab Kategori (tambah, ubah, hapus), dan Tab Data & Reset (tombol permanen **Mulai dari 0** dan tombol **Isi Data Contoh**). |

---

## 3. Rencana Tahap Berikutnya

Fitur yang belum masuk tahap ini dan bisa dikerjakan selanjutnya:
- Scan struk otomatis (OCR), sinkronisasi langsung dengan API bank, bot WhatsApp/Telegram, dan aplikasi mobile.
- Login akun pengguna langsung di antarmuka Supabase dan dukungan multi-mata uang.
