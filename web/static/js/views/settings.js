/* Menu 5: Pengaturan (Target Budget, Kategori, Bawaan, Reset ke 0, Data Contoh, Ekspor Excel 6 Sheet) */

import { api } from "../api.js";
import { openBudgetPeriodEditor, openCategoryEditor } from "../components/editors.js";
import { confirmDialog, escapeHtml, showToast } from "../utils.js";

const MONTHS_ID = [
  "Januari", "Februari", "Maret", "April", "Mei", "Juni",
  "Juli", "Agustus", "September", "Oktober", "November", "Desember",
];

export async function renderSettingsView(container, app) {
  const { state } = app;
  const data = await api.getSettings({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ap = data.active_period;
  const def = data.defaults;
  const storage = data.storage;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Pengaturan & Data</h1>
        <p class="page-header-sub">Atur target budget, kelola kategori, unduh laporan Excel 6 sheet, atau reset data ke 0.</p>
      </div>
      <span class="badge ${storage.backend === "postgres" ? "badge-green" : "badge-teal"}">${escapeHtml(storage.badge_label)}</span>
    </div>

    <!-- 1. Ekspor Excel + Data & Penyimpanan -->
    <section class="grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Ekspor Laporan Excel (.xlsx)</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">
              Berisi 6 sheet rapi dengan format Rupiah: Ringkasan Bulan, Rincian Harian, Pengeluaran, Pemasukan, Transfer, dan Saldo Dompet.
            </p>
          </div>
        </div>
        <div class="form-grid" style="align-items:end;margin-top:12px;">
          <div class="field">
            <label for="excel-scope-select">Ruang Lingkup Data</label>
            <select id="excel-scope-select" class="select">
              <option value="active">Bulan Aktif (${escapeHtml(ap.label)})</option>
              <option value="all">Semua Bulan Tersimpan</option>
            </select>
          </div>
          <div class="field">
            <button type="button" class="btn btn-navy btn-block" id="btn-export-excel">
              Unduh Excel (.xlsx)
            </button>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Data Trial & Penyimpanan</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">${escapeHtml(storage.mode_label)} (${escapeHtml(storage.db_location)})</p>
          </div>
        </div>
        <div class="callout" style="margin-bottom:12px;">${escapeHtml(storage.description)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-danger-soft btn-sm" id="btn-settings-reset-zero" ${storage.can_reset_sandbox ? "" : "disabled"}>
            Reset ke 0 (Mode Bersih)
          </button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-load-demo" ${storage.can_reset_sandbox ? "" : "disabled"}>
            Isi Data Contoh (4 Bulan)
          </button>
        </div>
      </div>
    </section>

    <!-- 2. Target Budget Bulanan & Daftar Periode -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Target Budget ${escapeHtml(ap.label)}</h2>
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">
              ${data.period_exists ? "Sudah tersimpan. Kamu bisa ubah nilainya kapan saja selama bulan masih terbuka." : "Belum diatur. Simpan target di bawah untuk mengaktifkan jatah harian."}
            </p>
          </div>
          <span class="badge ${ap.period_closed ? "badge-neutral" : data.period_exists ? "badge-green" : "badge-yellow"}">
            ${ap.period_closed ? "Tertutup" : data.period_exists ? "Aktif" : "Belum Diatur"}
          </span>
        </div>

        <form id="settings-period-form">
          <div class="form-grid">
            <div class="field">
              <label for="sp-month">Bulan</label>
              <select id="sp-month" name="month" class="select">
                ${MONTHS_ID.map((name, idx) => `<option value="${idx + 1}" ${idx + 1 === ap.month ? "selected" : ""}>${name}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label for="sp-year">Tahun</label>
              <input id="sp-year" name="year" type="number" class="input num" value="${ap.year}" min="2000" max="2100" required />
            </div>
            <div class="field">
              <label for="sp-monthly">Target Bulanan (Rp)</label>
              <input id="sp-monthly" name="monthly_budget" type="text" class="input num" value="${ap.monthly_budget}" inputmode="numeric" required />
            </div>
            <div class="field">
              <label for="sp-daily">Budget Dasar Harian (Rp)</label>
              <input id="sp-daily" name="default_daily_budget" type="text" class="input num" value="${ap.default_daily_budget}" inputmode="numeric" required />
            </div>
            <div class="field">
              <label for="sp-sav">Porsi Tabungan (%)</label>
              <input id="sp-sav" name="savings_percentage" type="number" class="input num" value="${ap.savings_percentage}" min="0" max="100" required />
            </div>
            <div class="field">
              <label for="sp-rew">Porsi Reward (%)</label>
              <input id="sp-rew" name="reward_percentage" type="number" class="input num" value="${ap.reward_percentage}" min="0" max="100" required />
            </div>
            <div class="field">
              <label for="sp-buf">Cadangan Bulan Depan (%)</label>
              <input id="sp-buf" name="next_month_buffer_percentage" type="number" class="input num" value="${ap.next_month_buffer_percentage}" min="0" max="100" required />
            </div>
            <div class="field">
              <label for="sp-maxrew">Maksimal Reward (Rp)</label>
              <input id="sp-maxrew" name="maximum_reward" type="text" class="input num" value="${ap.maximum_reward}" inputmode="numeric" required />
            </div>
            <div class="field">
              <label for="sp-roll-pct">Pelepasan Rollover (%)</label>
              <input id="sp-roll-pct" name="rollover_release_percentage" type="number" class="input num" value="${ap.rollover_release_percentage}" min="0" max="100" required />
            </div>
            <div class="field">
              <label for="sp-roll-cap">Batas Tambahan Harian (0=bebas)</label>
              <input id="sp-roll-cap" name="max_daily_rollover_cap" type="text" class="input num" value="${ap.max_daily_rollover_cap}" inputmode="numeric" />
            </div>
            <div class="field field-full">
              <label for="sp-prot">Dana Tabungan Dikunci (Rp)</label>
              <input id="sp-prot" name="protected_savings_buffer" type="text" class="input num" value="${ap.protected_savings_buffer}" inputmode="numeric" />
            </div>
          </div>
          <div class="form-actions">
            <button type="submit" class="btn btn-primary btn-sm" ${ap.period_closed ? "disabled" : ""}>Simpan Target Budget</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-title-row">
          <h2>Periode Tersimpan (${data.periods.length})</h2>
        </div>
        ${
          data.periods.length
            ? `<div class="list-stack">
                ${data.periods
                  .map(
                    (p) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(p.label)}</span>
                        <span class="badge ${p.period_closed ? "badge-neutral" : "badge-green"}">${p.period_closed ? "Tertutup" : "Terbuka"}</span>
                      </div>
                      <div class="list-row-sub">
                        Bulanan ${escapeHtml(p.monthly_budget_formatted)} | Harian ${escapeHtml(p.default_daily_budget_formatted)} | Rollover ${p.rollover_release_percentage}%
                      </div>
                    </div>
                    <div class="row-actions">
                      <button type="button" class="btn btn-subtle btn-xs" data-edit-period="${p.year}-${p.month}" ${p.period_closed ? "disabled" : ""}>Edit</button>
                      <button type="button" class="btn btn-danger-soft btn-xs" data-del-period="${p.year}-${p.month}" ${p.period_closed ? "disabled" : ""}>Hapus</button>
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px;">
                <p style="margin:0;">Belum ada target budget bulanan tersimpan. Isi form di samping untuk menyimpan target bulan pertamamu.</p>
              </div>`
        }
      </div>
    </section>

    <!-- 3. Kategori Pengeluaran -->
    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Kategori Pengeluaran (${data.categories.length})</h2>
          <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Tambah, ubah nama, nonaktifkan, atau hapus kategori yang belum dipakai transaksi.</p>
        </div>
      </div>

      <form id="settings-add-cat-form" style="display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap;">
        <input type="text" id="new-cat-name" name="name" class="input" style="flex:1;min-width:200px;" placeholder="Nama kategori baru, misal: Kopi & Nongkrong" required />
        <button type="submit" class="btn btn-primary btn-sm">+ Tambah Kategori</button>
      </form>

      <div class="grid-3">
        ${data.categories
          .map(
            (cat) => `
          <div class="list-row" style="padding:10px 12px;">
            <div class="list-row-main">
              <div class="list-row-title">
                <span>${escapeHtml(cat.name)}</span>
                ${cat.is_active ? "" : '<span class="badge badge-neutral">Nonaktif</span>'}
              </div>
              <div class="list-row-sub">${cat.usage_count > 0 ? `${cat.usage_count} transaksi` : "Belum dipakai"}</div>
            </div>
            <div class="row-actions">
              <button type="button" class="btn btn-subtle btn-xs" data-edit-cat="${cat.id}">Edit</button>
              <button type="button" class="btn btn-danger-soft btn-xs" data-del-cat="${cat.id}">Hapus</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    </section>

    <!-- 4. Pengaturan Bawaan Bulan Baru -->
    <section class="section-block card">
      <details>
        <summary style="cursor:pointer;font-weight:700;font-size:0.96rem;">
          Pengaturan Bawaan untuk Bulan Baru & Parameter Sistem
        </summary>
        <form id="settings-defaults-form" style="margin-top:14px;">
          <div class="form-grid-3">
            <div class="field"><label>Budget Bulanan Bawaan (Rp)</label><input name="default_monthly_budget" type="text" class="input num" value="${def.default_monthly_budget}" inputmode="numeric" required /></div>
            <div class="field"><label>Budget Harian Bawaan (Rp)</label><input name="default_daily_budget" type="text" class="input num" value="${def.default_daily_budget}" inputmode="numeric" required /></div>
            <div class="field"><label>Maksimal Reward (Rp)</label><input name="default_maximum_reward" type="text" class="input num" value="${def.default_maximum_reward}" inputmode="numeric" required /></div>
            <div class="field"><label>Tabungan (%)</label><input name="default_savings_percentage" type="number" class="input num" value="${def.default_savings_percentage}" min="0" max="100" required /></div>
            <div class="field"><label>Reward (%)</label><input name="default_reward_percentage" type="number" class="input num" value="${def.default_reward_percentage}" min="0" max="100" required /></div>
            <div class="field"><label>Cadangan (%)</label><input name="default_next_month_buffer_percentage" type="number" class="input num" value="${def.default_next_month_buffer_percentage}" min="0" max="100" required /></div>
            <div class="field"><label>Minimal Konsistensi Reward (%)</label><input name="reward_min_adherence_pct" type="number" step="0.5" class="input num" value="${def.reward_min_adherence_pct}" min="0" max="100" required /></div>
            <div class="field"><label>Pelepasan Rollover (%)</label><input name="default_rollover_release_percentage" type="number" class="input num" value="${def.default_rollover_release_percentage}" min="0" max="100" required /></div>
            <div class="field"><label>Batas Tambahan Harian (Rp)</label><input name="default_max_daily_rollover_cap" type="text" class="input num" value="${def.default_max_daily_rollover_cap}" inputmode="numeric" /></div>
            <div class="field"><label>Tabungan Dikunci (Rp)</label><input name="default_protected_savings_buffer" type="text" class="input num" value="${def.default_protected_savings_buffer}" inputmode="numeric" /></div>
          </div>
          <div class="form-actions">
            <button type="submit" class="btn btn-primary btn-sm">Simpan Pengaturan Bawaan</button>
          </div>
        </form>
      </details>
    </section>
  `;

  // Ekspor Excel
  container.querySelector("#btn-export-excel")?.addEventListener("click", () => {
    const scope = container.querySelector("#excel-scope-select").value;
    const url = api.exportExcelUrl({
      scope,
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
    });
    const link = document.createElement("a");
    link.href = url;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    link.remove();
    showToast("File Excel 6 sheet sedang diunduh.", { type: "success" });
  });

  // Reset ke 0 & Isi Data Contoh
  container.querySelector("#btn-settings-reset-zero")?.addEventListener("click", () => app.handleResetZero());
  container.querySelector("#btn-settings-load-demo")?.addEventListener("click", () => app.handleLoadDemo());

  // Simpan Target Budget
  container.querySelector("#settings-period-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const targetYear = Number(fd.get("year"));
    const targetMonth = Number(fd.get("month"));
    try {
      const res = await api.saveBudgetPeriod(targetYear, targetMonth, {
        monthly_budget: String(fd.get("monthly_budget") || ""),
        default_daily_budget: String(fd.get("default_daily_budget") || ""),
        savings_percentage: Number(fd.get("savings_percentage") || 80),
        reward_percentage: Number(fd.get("reward_percentage") || 10),
        next_month_buffer_percentage: Number(fd.get("next_month_buffer_percentage") || 10),
        maximum_reward: String(fd.get("maximum_reward") || "100000"),
        rollover_release_percentage: Number(fd.get("rollover_release_percentage") || 100),
        max_daily_rollover_cap: String(fd.get("max_daily_rollover_cap") || "0"),
        protected_savings_buffer: String(fd.get("protected_savings_buffer") || "0"),
      });
      state.year = targetYear;
      state.month = targetMonth;
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  // Edit / Hapus Periode Tersimpan
  container.querySelectorAll("[data-edit-period]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const [yStr, mStr] = btn.dataset.editPeriod.split("-");
      const p = data.periods.find((item) => item.year === Number(yStr) && item.month === Number(mStr));
      if (p) openBudgetPeriodEditor(p, { onSaved: () => app.refreshAll() });
    });
  });

  container.querySelectorAll("[data-del-period]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const [yStr, mStr] = btn.dataset.delPeriod.split("-");
      const y = Number(yStr);
      const m = Number(mStr);
      const ok = await confirmDialog({
        title: `Hapus target budget ${MONTHS_ID[m - 1]} ${y}?`,
        message: "Target budget bulan ini akan dihapus. Transaksi yang sudah tercatat tidak ikut terhapus.",
        okLabel: "Hapus Target",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteBudgetPeriod(y, m);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  // Kategori: Tambah / Edit / Hapus
  container.querySelector("#settings-add-cat-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const input = container.querySelector("#new-cat-name");
    try {
      const res = await api.createCategory({ name: input.value.trim() });
      showToast(res.message, { type: "success" });
      input.value = "";
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  container.querySelectorAll("[data-edit-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cat = data.categories.find((c) => c.id === Number(btn.dataset.editCat));
      if (cat) openCategoryEditor(cat, { onSaved: () => app.refreshAll() });
    });
  });

  container.querySelectorAll("[data-del-cat]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cat = data.categories.find((c) => c.id === Number(btn.dataset.delCat));
      if (!cat) return;
      const ok = await confirmDialog({
        title: `Hapus kategori "${cat.name}"?`,
        message:
          cat.usage_count > 0
            ? `Kategori ini masih dipakai pada ${cat.usage_count} transaksi. Nonaktifkan lewat tombol Edit jika tidak ingin dipakai lagi.`
            : "Kategori ini akan dihapus permanen.",
        okLabel: "Hapus Kategori",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteCategory(cat.id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  // Pengaturan Bawaan 10 field
  container.querySelector("#settings-defaults-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    try {
      const res = await api.saveDefaults({
        default_monthly_budget: String(fd.get("default_monthly_budget") || ""),
        default_daily_budget: String(fd.get("default_daily_budget") || ""),
        default_savings_percentage: Number(fd.get("default_savings_percentage") || 80),
        default_reward_percentage: Number(fd.get("default_reward_percentage") || 10),
        default_next_month_buffer_percentage: Number(fd.get("default_next_month_buffer_percentage") || 10),
        default_maximum_reward: String(fd.get("default_maximum_reward") || "100000"),
        reward_min_adherence_pct: Number(fd.get("reward_min_adherence_pct") || 80),
        default_rollover_release_percentage: Number(fd.get("default_rollover_release_percentage") || 100),
        default_max_daily_rollover_cap: String(fd.get("default_max_daily_rollover_cap") || "0"),
        default_protected_savings_buffer: String(fd.get("default_protected_savings_buffer") || "0"),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}
