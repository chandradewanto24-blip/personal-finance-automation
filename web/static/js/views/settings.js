/* Menu 5: Pengaturan (Target Budget, Kategori, Bawaan, Reset ke 0, Data Contoh, Ekspor Excel 6 Sheet) */

import { api } from "../api.js";
import { renderBudgetPlanner } from "../components/budgetPlanner.js";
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
  const pinEnabled = Boolean(data.pin_enabled);
  const sync = data.sync_status || {
    configured: false,
    connected: false,
    status_label: "SQLite Lokal",
    badge_label: "SQLite Lokal",
    description: storage.description,
    apps_script_code: "",
    tabs: [
      "Ringkasan",
      "Kalender_Harian",
      "Transaksi",
      "Dompet_Akun",
      "Pengaturan",
      "Alokasi_Budget",
      "Talangan_Split",
      "Kekayaan_NetWorth",
    ],
  };

  const syncBadgeClass = sync.configured
    ? sync.syncing
      ? "is-syncing"
      : sync.last_sync_status === "error"
        ? "badge-yellow"
        : "badge-green"
    : "badge-teal";

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Pengaturan & Data</h1>
        <p class="page-header-sub">Atur Visual Budget Planner, keamanan PIN, kategori, sinkronisasi Google Sheets 8 tab, ekspor Excel, dan data trial.</p>
      </div>
      <span class="badge ${syncBadgeClass}" id="settings-storage-badge">${escapeHtml(sync.badge_label)}</span>
    </div>

    <!-- 0. Visual Budget Planner Langsung dari Pengaturan -->
    <section id="settings-planner-slot"></section>

    <!-- 1. Ekspor Excel + Data Trial & Penyimpanan (Google Sheets / SQLite Lokal) -->
    <section class="section-block grid-2">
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

        <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border-subtle);">
          <div class="card-title-row" style="margin-bottom:6px;">
            <h3>Keamanan Kunci PIN Opsional</h3>
            <span class="badge ${pinEnabled ? "badge-green" : "badge-neutral"}">${pinEnabled ? "PIN Aktif" : "Nonaktif"}</span>
          </div>
          <p class="text-muted" style="font-size:0.78rem;line-height:1.45;">
            ${
              pinEnabled
                ? "Kunci PIN sedang aktif lewat variabel lingkungan APP_PIN. Kamu bisa mengunci layar kapan saja dengan tombol di bawah."
                : "Untuk mengaktifkan layar kunci PIN otomatis, cukup tambahkan variabel lingkungan APP_PIN (misal 4 sampai 6 digit) di Render atau file env lokal."
            }
          </p>
          ${
            pinEnabled
              ? `<div style="margin-top:10px;">
                  <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-lock-now">🔒 Kunci Aplikasi Sekarang</button>
                </div>`
              : ""
          }
        </div>
      </div>

      <div class="card" id="card-storage-sync">
        <div class="card-title-row">
          <div>
            <h2>Data Trial & Penyimpanan</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">${escapeHtml(storage.mode_label)} (${escapeHtml(storage.db_location)})</p>
          </div>
          <span class="badge ${syncBadgeClass}" id="sync-connection-pill">${escapeHtml(sync.badge_label)}</span>
        </div>

        <div class="callout ${sync.configured && sync.last_sync_status === "error" ? "callout-warn" : sync.configured ? "callout-ok" : ""}" style="margin-bottom:10px;">
          ${escapeHtml(sync.description)}
        </div>

        <div class="sync-meta-row">
          <span id="sync-last-info">
            ${
              sync.last_sync_at
                ? `Sinkron terakhir: <strong>${escapeHtml(sync.last_sync_at)}</strong> (${escapeHtml(sync.last_sync_message || "")})`
                : sync.configured
                  ? "Siap sinkron 2 arah (8 tab otomatis termasuk Alokasi_Budget, Talangan_Split, dan Kekayaan_NetWorth)."
                  : "Mode fallback aktif: aplikasi berjalan lancar di SQLite lokal tanpa butuh Google Sheets."
            }
          </span>
          ${
            sync.sheet_url
              ? `<a href="${escapeHtml(sync.sheet_url)}" target="_blank" rel="noopener noreferrer" style="font-weight:700;">Buka Google Sheets →</a>`
              : ""
          }
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="btn-sync-sheets-now" ${sync.configured ? "" : "title='Pasang GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON dulu'"}>
            Sinkronkan Sekarang
          </button>
          <button type="button" class="btn btn-danger-soft btn-sm" id="btn-settings-reset-zero" ${storage.can_reset_sandbox ? "" : "disabled"}>
            Reset ke 0 (Mode Bersih)
          </button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-load-demo" ${storage.can_reset_sandbox ? "" : "disabled"}>
            Isi Data Contoh (4 Bulan)
          </button>
        </div>
      </div>
    </section>

    <!-- 1B. Panduan & Google Apps Script (Sinkron Otomatis dari Google Sheets ke Web) -->
    <section class="section-block card" id="card-apps-script">
      <div class="card-title-row">
        <div>
          <h2>Sinkron Otomatis dari Google Sheets ke Web (Apps Script)</h2>
          <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">
            Pasang script ini di Google Sheets supaya setiap edit manual di tab <b>Transaksi</b>, <b>Dompet_Akun</b>, <b>Pengaturan</b>, <b>Alokasi_Budget</b>, <b>Talangan_Split</b>, atau <b>Kekayaan_NetWorth</b> langsung ikut ter-update real-time.
          </p>
        </div>
        <button type="button" class="btn btn-subtle btn-sm" id="btn-copy-apps-script">
          Salin Script
        </button>
      </div>

      <ol class="sync-steps">
        <li>Siapkan Google Spreadsheet kosong, lalu bagikan akses <b>Editor</b> ke alamat <code>client_email</code> Service Account kamu.</li>
        <li>Pasang environment variable <code>GOOGLE_SHEET_ID</code> (ID atau URL Sheets), <code>GOOGLE_SERVICE_ACCOUNT_JSON</code>, dan <code>SYNC_SECRET</code> di Render atau lokal.</li>
        <li>Di Google Sheets, buka <b>Extensions -&gt; Apps Script</b>, tempel kode di bawah, lalu ganti <code>SYNC_SECRET</code> agar sama dengan server.</li>
        <li>Buka menu <b>Triggers</b> (ikon jam) -&gt; <b>Add Trigger</b> -&gt; pilih fungsi <code>onEditSync</code>, sumber <b>From spreadsheet</b>, jenis <b>On edit</b>, lalu klik <b>Save</b>.</li>
      </ol>

      <pre class="code-snippet-box"><code id="apps-script-code">${escapeHtml(sync.apps_script_code)}</code></pre>
    </section>

    <!-- 2. Target Budget Bulanan & Daftar Periode -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Form Cepat Target ${escapeHtml(ap.label)}</h2>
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

  // Mount Visual Budget Planner di Pengaturan
  await renderBudgetPlanner(container.querySelector("#settings-planner-slot"), app, { idPrefix: "set-bp" });

  // Kunci PIN Sekarang
  container.querySelector("#btn-settings-lock-now")?.addEventListener("click", () => app.handleLockNow());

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

  // Sinkronkan Google Sheets Sekarang
  container.querySelector("#btn-sync-sheets-now")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    if (!sync.configured) {
      showToast(
        sync.config_error ||
          "Google Sheets belum dihubungkan. Pasang GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON dulu.",
        { type: "error" }
      );
      return;
    }
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Menyinkronkan...";
    try {
      const res = await api.syncNow({ direction: "pull", as_of_date: state.asOfDate });
      showToast(res.message || "Sinkronisasi Google Sheets berhasil.", { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message || "Sinkronisasi Google Sheets gagal.", { type: "error" });
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  // Salin Google Apps Script ke Clipboard
  container.querySelector("#btn-copy-apps-script")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const code = container.querySelector("#apps-script-code")?.textContent || sync.apps_script_code || "";
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(code);
        copied = true;
      }
    } catch (_clipErr) {
      copied = false;
    }

    if (!copied) {
      try {
        const ta = document.createElement("textarea");
        ta.value = code;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        copied = document.execCommand("copy");
        ta.remove();
      } catch (_fallbackErr) {
        copied = false;
      }
    }

    if (copied) {
      const orig = btn.textContent;
      btn.textContent = "Tersalin!";
      showToast("Google Apps Script berhasil disalin ke clipboard.", { type: "success" });
      setTimeout(() => {
        btn.textContent = orig;
      }, 1800);
    } else {
      showToast("Gagal menyalin otomatis. Kamu bisa blok teks script dan salin manual.", { type: "error" });
    }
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
