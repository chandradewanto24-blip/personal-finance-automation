# Alur Kerja Perubahan Kode

Prinsipnya mirip quality gate di lini produksi: setiap perubahan lewat satu pos pemeriksaan otomatis dulu sebelum masuk ke `main` (versi yang di-deploy ke Render).

## Alurnya

```text
1. Buat branch      →  2. Ubah & commit  →  3. Buka Pull Request
                                                   │
                                          CI menjalankan semua tes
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

- **Satu branch = satu masalah.** Kalau ada 3 bug, buat 3 PR kecil. Kalau ada yang bermasalah, cukup batalkan satu PR itu tanpa mengganggu yang lain.
- **Awalan nama branch & commit:** `feat/` fitur baru, `fix/` perbaikan bug, `chore/` perawatan (dependency, CI), `docs/` dokumen, `refactor/` merapikan kode tanpa mengubah perilaku.
- **Jangan merge kalau CI merah.** Buka tab *Actions* atau tautan *Details* di PR untuk melihat tes mana yang gagal.
- **Squash merge** membuat 1 PR jadi 1 commit di `main`, jadi riwayat tetap rapi dan mudah dilacak atau dibatalkan (`git revert`).

## Menjalankan tes di lokal (opsional)

```bash
pip install -r requirements.txt
pytest -q
```
