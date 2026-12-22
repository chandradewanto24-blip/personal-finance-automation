# Alur Kerja Perubahan Kode

Prinsipnya mirip quality gate di lini produksi: setiap perubahan lewat satu pos pemeriksaan otomatis dulu sebelum masuk ke `main` (versi yang di-deploy ke Render).

## Alurnya

```text
1. Buat branch      →  2. Ubah & commit  →  3. Buka Pull Request
                                                   │
                                          CI menjalankan lint & semua tes
                                                   │
                         ┌─────────────────────────┴───────────────┐
                       hijau ✅                                  merah ❌
                  4. Merge ke main                     perbaiki di branch yang sama,
                  (Render deploy otomatis)             push lagi, CI jalan ulang
```

## Perintah yang dipakai

```bash
# 1. Mulai dari main terbaru, lalu buat branch baru
git switch main && git pull
git switch -c fix/nama-singkat-masalah

# 2. Simpan perubahan
git add -A
git commit -m "fix: jelaskan perubahannya singkat"
git push -u origin fix/nama-singkat-masalah

# 3. Buka Pull Request
gh pr create --fill

# 4. Setelah CI hijau
gh pr merge --squash --delete-branch
```

## Aturan praktis

- **Satu perubahan logis yang saling berkaitan (satu akar masalah) = satu PR.** Tidak harus kaku "3 bug = 3 PR"; selama perubahan masih satu akar masalah yang saling terkait, gabungkan dalam 1 PR yang utuh agar mudah dilacak dan bila bermasalah cukup batalkan satu PR itu tanpa mengganggu yang lain.
- **3 aturan pagar PR:**
  1. **Jangan campur refactor (merapikan kode) dengan perubahan fitur/rumus dalam 1 PR**, pisahkan agar review tetap fokus dan sumber perubahan perilaku langsung terlihat jelas.
  2. **Setiap perbaikan bug wajib disertai minimal 1 tes yang mereproduksi bugnya** (gagal sebelum fix, lolos sesudah fix) supaya bug yang sama tidak muncul lagi di kemudian hari.
  3. **Jaga ukuran PR tetap terkendali** (idealnya di bawah ~400-500 baris kode tulisan manusia, di luar file lock otomatis seperti `requirements.txt` dan `requirements-dev.txt`) agar mudah direview.
- **Awalan nama branch & commit:** `feat/` fitur baru, `fix/` perbaikan bug, `chore/` perawatan (dependency, CI), `docs/` dokumen, `refactor/` merapikan kode tanpa mengubah perilaku.
- **Jangan merge kalau CI merah.** Buka tab *Actions* atau tautan *Details* di PR untuk melihat tes mana yang gagal.
- **Squash merge** membuat 1 PR jadi 1 commit di `main`, jadi riwayat tetap rapi dan mudah dilacak atau dibatalkan (`git revert`).

## Menjalankan tes di lokal (opsional)

`requirements.txt` khusus dependency produksi (dipakai di `Dockerfile` / Render), sedangkan `requirements-dev.txt` mencakup seluruh dependency produksi ditambah `pytest`, `ruff`, dan `pip-tools`.

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -q
```
