# Dokumen Kebutuhan Produk - Catatan Keuangan & Budget Harian

## 1. Tujuan Produk

Aplikasi web **Catatan Keuangan** membantu pengguna mengatur belanja harian dan memantau saldo rekening dengan cepat di HP maupun desktop:
1. Jaga disiplin belanja harian dengan rollover dan **Batas Tambahan Harian**.
2. Pantau semua rekening dan arus kas lewat menu **Dompet**.
3. Percepat pencatatan lewat **Catat Cepat 1 baris** dan **Impor Mutasi CSV**.
4. Ekspor laporan lengkap ke **Excel 6 sheet (`.xlsx`)** dan siap deploy gratis di **Render.com** (serta opsional **PostgreSQL / Supabase + RLS**).

Semua aturan dasar tetap berlaku tanpa pengecualian:
- Semua angka rupiah memakai bilangan bulat (`int`, tanpa `float`).
- `core_budget_expense`, `reward_expense`, dan `total_cash_outflow` selalu dipisah jelas.
- Penutupan akhir bulan butuh konfirmasi manual, dan bulan yang sudah ditutup terkunci sampai dibuka lagi.
- Aplikasi mulai dalam kondisi awal bersih `Rp0` dan tetap kosong setelah refresh sampai pengguna mengisi data sendiri atau menekan **Isi Data Contoh**.

---

## 2. Daftar Fitur di 5 Menu Utama

| No | Menu | Ringkasan Kemampuan |
|---|---|---|
| 1 | **Dashboard** | Tab **Ringkasan & Grafik** (Hero Sisa Jatah Hari Ini, panduan 3 langkah saat Rp0, Catat Cepat 1 baris, 6 kartu ringkasan budget, ringkasan saldo dompet, dan 3 grafik SVG interaktif crosshair) serta Tab **Analitik & Reward** (8 indikator kesehatan budget, perkiraan akhir bulan, rincian mingguan & harian, tutup/buka periode, evaluasi reward, dan pindah dana ke Tabungan & Dompet Reward). |
| 2 | **Kalender** | Grid bulanan interaktif (Senin sampai Minggu) dengan 5 status warna (`Hemat`, `Rp0`, `Mepet`, `Lewat`, `Nanti`) dan tanda `★` untuk hari reward. Klik tanggal mana saja membuka panel samping geser (desktop) atau bottom sheet (HP) berisi detail hari, daftar transaksi dengan Edit/Hapus langsung, dan form tambah pengeluaran cepat. |
| 3 | **Transaksi** | Catat Cepat 1 baris, Catat Manual, Impor Mutasi CSV 3 langkah (pratinjau wajib, pemetaan kolom fleksibel, cegah ganda SHA-256), serta Riwayat Transaksi dengan pencarian, filter, tombol Edit langsung (slide-over / bottom sheet), Hapus (+ toast Urungkan), dan Pulihkan. |
| 4 | **Dompet** | 4 kartu ringkasan saldo, kartu akun berwarna per tipe dengan tombol Edit & Hapus langsung di kartu, plus tab Pemasukan (catat & hapus), Transfer Antar Akun (+ biaya admin), Cocokkan Saldo, dan Tambah Akun Baru. |
| 5 | **Pengaturan** | Ekspor Excel 6 sheet (`.xlsx`) untuk Bulan Aktif atau Semua Bulan, tombol **Reset ke 0** (permanen saat refresh), **Isi Data Contoh**, info status penyimpanan (SQLite Lokal vs Mode Cloud), kelola Target Budget (+ rollover guardrails & edit/hapus periode), Kategori Pengeluaran (tambah/edit/hapus), dan Pengaturan Bawaan Bulan Baru. |

---

## 3. Rencana Tahap Berikutnya

Fitur yang belum masuk tahap ini dan bisa dikerjakan selanjutnya:
- Scan struk otomatis (OCR), sinkronisasi langsung dengan API bank, bot WhatsApp/Telegram.
- Login akun pengguna langsung di antarmuka Supabase dan dukungan multi-mata uang.
