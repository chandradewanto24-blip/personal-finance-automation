# Alur Kerja Perubahan Kode

Setiap perubahan masuk ke branch `main` (sumber deploy Render) melalui Pull Request dan pemeriksaan CI otomatis.

## Alur PR

```text
1. Buat branch dari main  ->  2. Ubah & commit  ->  3. Buka Pull Request
                                                           |
                                              CI menjalankan pytest & lint
                                                           |
                               ┌───────────────────────────┴──────────────────┐
                            hijau                                           merah
                      4. Merge ke main                           perbaiki di branch yang sama,
                      (squash merge)                             push lagi, CI jalan ulang
```

## Perintah Utama

```bash
# 1. Mulai dari main terbaru, lalu buat branch baru
git switch main && git pull --ff-only origin main
git switch -c fix/nama-singkat-masalah

# 2. Simpan perubahan
git add -A
git commit -m "fix: jelaskan perubahannya singkat"
git push -u origin fix/nama-singkat-masalah

# 3. Buka Pull Request
gh pr create --fill

# 4. Pantau CI lalu merge setelah keduanya hijau
gh pr checks --watch
gh pr merge --squash --delete-branch
```

## Prinsip Kerja & Pagar Kualitas

- **1 perubahan logis = 1 PR.** Perubahan yang berakar dari satu masalah atau satu tujuan utuh digabung dalam 1 PR agar mudah ditinjau dan mudah dibatalkan bila perlu.
- **Pisahkan refactor dari fitur/rumus.** Jangan mencampur perapian struktur kode dengan perubahan perilaku bisnis dalam 1 PR.
- **Tes reproduksi bug wajib ada.** Setiap perbaikan bug wajib disertai minimal 1 tes otomatis yang gagal sebelum perbaikan dan lulus sesudah perbaikan.
- **Anti-jargon UI & bebas tanda strip panjang.** Istilah teknis cukup berada di nama file, fungsi, atau kode internal. Seluruh teks tampilan UI, pesan respons pengguna, dan contoh label dokumentasi wajib memakai bahasa sehari-hari serta **tidak boleh memuat em-dash atau en-dash** (dijaga langsung oleh tes otomatis).
- **Ukuran PR terkendali.** Usahakan perubahan mudah dibaca dalam satu kali review (di luar file lock otomatis seperti `requirements.txt` dan `requirements-dev.txt`).
- **Awalan branch & commit:** `feat/` fitur baru, `fix/` perbaikan bug, `chore/` perawatan atau dokumentasi/cleanup, `docs/` dokumen, `refactor/` perapian kode tanpa mengubah perilaku.
- **Proteksi branch `main` aktif:** kedua status check **`pytest`** (276 tes) dan **`lint`** (`ruff check .`) wajib hijau, branch wajib mutakhir terhadap `main` (`strict: true`), dan berlaku untuk admin (`enforce_admins: true`). Force push serta hapus branch `main` diblokir.
- **Squash merge** menjaga riwayat `main` tetap bersih (1 PR = 1 commit).

## Menjalankan Pemeriksaan Lokal

`requirements.txt` berisi dependency produksi (dipakai di `Dockerfile` dan Render), sedangkan `requirements-dev.txt` mencakup seluruh dependency produksi ditambah `pytest`, `ruff`, dan `pip-tools`.

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -q
```
