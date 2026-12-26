# Dokumen Kebutuhan Produk (PRD) - Catatan Keuangan

## 1. Tujuan Produk

**Catatan Keuangan** adalah aplikasi web pribadi untuk mengontrol belanja harian, memantau saldo rekening, mengelola utang/piutang serta Split Bill, dan melihat pertumbuhan kekayaan dengan cepat di desktop maupun mobile:
1. Menjaga ritme belanja harian lewat **Periode Berantai lintas bulan** dan **sisa kemarin**.
2. Memisahkan jelas pengeluaran **Harian** vs **Non-Harian** tanpa angka yang membingungkan.
3. Menyajikan **analitik 4 grafik berbasis statistika** dalam bahasa sehari-hari plus kartu **Perlu Dicek 1-klik**.
4. Menjaga akurasi saldo lintas banyak dompet, termasuk pencairan utang, talangan, Split Bill, automasi bunga/biaya bank, dan **Samakan dengan Bank**.
5. Menyimpan data aman lewat **SQLite WAL**, **Google Sheets 2 arah (10 tab) + backup WAL**, ekspor **Excel 6 sheet (`.xlsx`)**, serta pengaman produksi (`APP_ENV=production`, `APP_PIN`, `APP_SECRET_KEY`).

Aturan inti yang berlaku di seluruh aplikasi:
- Nominal mendukung presisi hingga **2 angka desimal/sen** (`Decimal`, menolak `bool`/`NaN`/>2 desimal).
- Database baru selalu mulai bersih dari `Rp0` (`sandbox_mode = "clean"`).
- Mengunci periode yang sudah selesai dilakukan secara manual (`Kunci Periode`), dan periode terkunci tidak bisa diubah sampai dibuka kembali.
- Seluruh label UI memakai bahasa Indonesia sehari-hari tanpa jargon statistik maupun karakter strip panjang (em-dash / en-dash).

---

## 2. Daftar Menu Utama & Kemampuan

| Menu | Sub-Tab | Kemampuan Utama |
|---|---|---|
| **Ringkasan** | **Ringkasan**, **Analitik** | Bento 3 kolom (*Boleh Belanja Hari Ini*, dompet mini, batas harian periode, 4 kartu metrik, grafik laju belanja ringkas), pengingat tagihan rutin, kartu **Perlu Dicek** 1-klik (maks. 3 kartu di Ringkasan), *Terpakai vs Rencana*, *Aktivitas Terakhir*, 4 grafik statistika lengkap, 5 pengeluaran terbesar, dan **Kunci Periode**. |
| **Budget** | **Kalender Harian**, **Atur Budget** | Grid bulanan interaktif dengan status harian, penanda Non-Harian, dan override jatah per tanggal; pengaturan target periode (manual atau dari saldo akun), slider persentase **Harian** (maks. 100%), dan nominal Rp bebas untuk **Non-Harian**. |
| **Transaksi** | **Riwayat**, **Utang & Piutang**, **Split Bill** | Catat Cepat 1 baris (+ shortcut `/` dan tombol `+` tengah di mobile), input manual (*Jangan potong jatah hari ini*), filter dompet/kategori/jenis/bunga otomatis, impor mutasi CSV (SHA-256), pencairan utang masuk dompet vs ditalangin teman, cicilan/pelunasan, impas/netting per kontak, dan Split Bill per item (+ scan struk opsional). |
| **Dompet** | **Rekening**, **Samakan dengan Bank** | Daftar kartu rekening, drawer mutasi ala m-Banking, pemasukan, transfer antar akun beserta biaya admin, automasi bunga & biaya admin rekening, serta rekonsiliasi saldo aktual (termasuk saldo negatif). |
| **Kekayaan** | **Kekayaan Bersih**, **Arus Kas**, **Progress Bulanan** | Pencatatan aset kas likuid, investasi, aset tetap (top-up, tarik, revaluasi), kewajiban, target finansial & setoran, diagram arus kas, dan snapshot bulanan Net Worth (didukung engine 6 rasio Financial Checkup). |
| **Pengaturan** *(ikon roda gigi)* | **Kategori**, **Tagihan Rutin**, **Sheets, PIN & Backup** | Kelola kategori **Harian** vs **Non-Harian** (`categories_seeded` mencegah kategori terhapus muncul lagi), template tagihan/pemasukan rutin 1-klik, status Google Sheets 10 tab & Apps Script, kunci PIN, tema terang/gelap, ekspor Excel 6 sheet, serta reset/data contoh khusus mode non-produksi. |

---

## 3. Cakupan Opsional Pasca-Pakai

Hal yang sengaja diparkir untuk proyek pribadi 1 pengguna saat ini:
- Migrasi ke **PostgreSQL / Supabase** dengan login pengguna penuh (skema RLS sudah disiapkan sebagai opsi bila nanti dibutuhkan multi-pengguna).
- Integrasi langsung API mutasi bank atau bot pesan (WhatsApp/Telegram).
- Playwright CI dan layanan Uptime Ping eksternal (tidak diperlukan untuk pemakaian pribadi 1 pengguna).
