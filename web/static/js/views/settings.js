/* Menu 5: Pengaturan (3 Tab Bersih: Kategori | Tagihan Rutin | Sheets, PIN & Backup) */

import { api } from "../api.js";
import { openCategoryDetailDrawer } from "../components/categoryDrawer.js";
import { openCategoryEditor } from "../components/editors.js";
import { renderRecurringSection } from "../components/recurringSection.js";
import {
  applyPrivacyMask,
  confirmDialog,
  escapeHtml,
  getCurrentTheme,
  isPrivacyMode,
  showToast,
} from "../utils.js";

const SUN_ICON_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"></path></svg>`;
const MOON_ICON_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path></svg>`;

export async function renderSettingsView(container, app) {
  const { state } = app;
  let subTab = state.settingsSubTab || "categories";
  if (!["categories", "recurring", "sheets_export"].includes(subTab)) {
    subTab = "categories";
    state.settingsSubTab = "categories";
  }

  const data = await api.getSettings({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ap = data.active_period;
  const sync = data.sync_status || {
    configured: false,
    connected: false,
    status_label: "SQLite Lokal",
    badge_label: "SQLite Lokal",
    description: data.storage.description,
    apps_script_code: "",
  };

  const syncBadgeClass = sync.configured
    ? sync.syncing
      ? "is-syncing"
      : sync.last_sync_status === "error"
        ? "badge-yellow"
        : "badge-green"
    : "badge-teal";
  const recPendingCount = Number(state.meta?.recurring_reminders_count || 0);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Pengaturan</h1>
        <p class="page-header-sub">Atur kategori, tagihan rutin, tampilan, PIN, serta sinkronisasi Google Sheets & backup data.</p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Submenu Pengaturan">
        <button type="button" class="tab-btn ${subTab === "categories" ? "is-active" : ""}" data-ssub="categories" id="tab-set-categories" role="tab" aria-selected="${subTab === "categories"}">Kategori (${data.categories.length})</button>
        <button type="button" class="tab-btn ${subTab === "recurring" ? "is-active" : ""}" data-ssub="recurring" id="tab-set-recurring" role="tab" aria-selected="${subTab === "recurring"}">
          Tagihan Rutin${recPendingCount > 0 ? ` (${recPendingCount})` : ""}
        </button>
        <button type="button" class="tab-btn ${subTab === "sheets_export" ? "is-active" : ""}" data-ssub="sheets_export" id="tab-set-sheets" role="tab" aria-selected="${subTab === "sheets_export"}">Sheets, PIN & Backup</button>
      </div>
    </div>

    <div id="settings-sub-body"></div>
  `;

  container.querySelectorAll(".tab-btn[data-ssub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.settingsSubTab = btn.dataset.ssub;
      renderSettingsView(container, app);
    });
  });

  const subBody = container.querySelector("#settings-sub-body");
  if (subTab === "recurring") {
    await renderRecurringSection(subBody, app);
  } else if (subTab === "sheets_export") {
    renderSheetsExportTab(subBody, data, sync, syncBadgeClass, ap, app);
  } else {
    renderCategoriesTab(subBody, data, app);
  }
  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}

function renderCategoriesTab(subBody, data, app) {
  const keywords = Array.isArray(data.category_keywords) ? data.category_keywords : [];
  const activeCats = (data.categories || []).filter((c) => c.is_active);
  const catOptionsHtml = activeCats
    .map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`)
    .join("");

  subBody.innerHTML = `
    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Kategori Transaksi (${data.categories.length})</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Ketuk nama kategori untuk melihat daftar transaksinya periode ini, atau ubah sifat Harian dan Non-Harian.</p>
        </div>
        <button type="button" class="btn btn-subtle btn-sm" id="btn-set-goto-budget-planner">Atur Budget Periode</button>
      </div>

      <form id="settings-add-cat-form" style="display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap;">
        <input type="text" id="new-cat-name" name="name" class="input" style="flex:1;min-width:200px;" placeholder="Nama kategori baru, misal: Kopi & Nongkrong" required />
        <select id="new-cat-scope" name="budget_scope" class="select" style="width:auto;min-width:155px;" aria-label="Jenis kategori baru">
          <option value="daily">Harian</option>
          <option value="special">Non-Harian</option>
        </select>
        <button type="submit" class="btn btn-primary btn-sm">+ Tambah Kategori</button>
      </form>

      <div class="list-stack settings-cat-list">
        ${data.categories
          .map(
            (cat) => `
          <div class="list-row settings-cat-card">
            <button type="button" class="cat-settings-main-btn" data-open-cat-detail="${cat.id}" aria-label="Lihat transaksi kategori ${escapeHtml(cat.name)}">
              <div class="list-row-title">
                <span class="cat-settings-title">${escapeHtml(cat.name)}</span>
                <span class="badge ${cat.budget_scope === "special" ? "badge-terracotta" : "badge-teal"}">${cat.budget_scope === "special" ? "Non-Harian" : "Harian"}</span>
                ${cat.is_active ? "" : '<span class="badge badge-neutral">Nonaktif</span>'}
              </div>
              <div class="list-row-sub">${cat.usage_count > 0 ? `${cat.usage_count} transaksi | Lihat rincian` : "Belum dipakai"}</div>
            </button>
            <div class="settings-cat-actions">
              <div class="scope-toggle-group" role="group" aria-label="Ubah jenis kategori ${escapeHtml(cat.name)}">
                <button type="button" class="scope-toggle-btn ${cat.budget_scope !== "special" ? "is-active" : ""}" data-toggle-cat-scope="${cat.id}" data-scope-val="daily">Harian</button>
                <button type="button" class="scope-toggle-btn ${cat.budget_scope === "special" ? "is-active" : ""}" data-toggle-cat-scope="${cat.id}" data-scope-val="special">Non-Harian</button>
              </div>
              <div class="settings-cat-btn-group">
                <button type="button" class="btn btn-subtle btn-xs" data-edit-cat="${cat.id}">Edit</button>
                <button type="button" class="btn btn-danger-soft btn-xs" data-del-cat="${cat.id}">Hapus</button>
              </div>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    </section>

    <section class="section-block card" id="settings-keywords-card">
      <div class="card-title-row">
        <div>
          <h2>Kamus Kata Otomatis (${keywords.length})</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Aturan kata pribadi yang diprioritaskan oleh Catat Cepat agar transaksi otomatis masuk ke kategori tepat.</p>
        </div>
      </div>

      <form id="settings-add-kw-form" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <input type="text" id="new-kw-text" name="keyword" class="input" style="flex:1;min-width:180px;" placeholder="Kata kunci, misal: kopken atau shopee" required />
        <select id="new-kw-cat" name="category_id" class="select" style="min-width:180px;" required>${catOptionsHtml}</select>
        <button type="submit" class="btn btn-primary btn-sm">+ Simpan Kata</button>
      </form>

      ${
        keywords.length
          ? `<div class="kw-dict-list">
              ${keywords
                .map(
                  (kw) => `
                <div class="kw-dict-row" data-kw-row-id="${kw.id}">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                    <span class="badge badge-neutral">${escapeHtml(kw.keyword)}</span>
                    <span class="text-muted">&rarr;</span>
                    <span class="badge badge-teal">${escapeHtml(kw.category_name || "Kategori")}</span>
                  </div>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-kw="${kw.id}">Hapus</button>
                </div>
              `
                )
                .join("")}
            </div>`
          : `<p class="text-muted" style="font-size:var(--fs-subhead);margin:12px 0 0;">Belum ada aturan kata otomatis. Tambah di sini atau lewat tombol simpan saat mengganti kategori transaksi.</p>`
      }
    </section>
  `;

  subBody.querySelector("#btn-set-goto-budget-planner")?.addEventListener("click", () => {
    app.navigate("budget", { budgetSubTab: "planner" });
  });

  subBody.querySelectorAll("[data-open-cat-detail]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cid = Number(btn.dataset.openCatDetail);
      if (cid) {
        openCategoryDetailDrawer({
          categoryId: cid,
          app,
          onMutated: () => app.refreshAll(),
        });
      }
    });
  });

  subBody.querySelector("#settings-add-cat-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const input = subBody.querySelector("#new-cat-name");
    const scopeSel = subBody.querySelector("#new-cat-scope");
    try {
      const res = await api.createCategory({
        name: input.value.trim(),
        budget_scope: scopeSel ? scopeSel.value : "daily",
      });
      showToast(res.message, { type: "success" });
      input.value = "";
      if (scopeSel) scopeSel.value = "daily";
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  subBody.querySelectorAll("[data-toggle-cat-scope]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cat = data.categories.find((c) => c.id === Number(btn.dataset.toggleCatScope));
      const nextScope = btn.dataset.scopeVal;
      if (!cat || !nextScope || cat.budget_scope === nextScope) return;
      btn.disabled = true;
      try {
        const res = await api.updateCategory(cat.id, { budget_scope: nextScope });
        showToast(res.message || "Jenis kategori diperbarui.", { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  subBody.querySelectorAll("[data-edit-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cat = data.categories.find((c) => c.id === Number(btn.dataset.editCat));
      if (cat) openCategoryEditor(cat, { onSaved: () => app.refreshAll() });
    });
  });

  subBody.querySelectorAll("[data-del-cat]").forEach((btn) => {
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

  subBody.querySelector("#settings-add-kw-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const kwInput = subBody.querySelector("#new-kw-text");
    const catSel = subBody.querySelector("#new-kw-cat");
    if (!kwInput || !catSel || !catSel.value) return;
    try {
      const res = await api.saveCategoryKeyword({
        keyword: kwInput.value.trim(),
        category_id: Number(catSel.value),
      });
      showToast(res.message || "Kata otomatis tersimpan.", { type: "success" });
      kwInput.value = "";
      await app.refreshAll();
    } catch (err) {
      showToast(err.message || "Gagal menyimpan kata.", { type: "error" });
    }
  });

  subBody.querySelectorAll("[data-del-kw]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const kwId = Number(btn.dataset.delKw);
      if (!kwId) return;
      btn.disabled = true;
      try {
        const res = await api.deleteCategoryKeyword(kwId);
        showToast(res.message || "Kata otomatis dihapus.", { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message || "Gagal menghapus kata.", { type: "error" });
        btn.disabled = false;
      }
    });
  });
}

function renderSheetsExportTab(subBody, data, sync, syncBadgeClass, ap, app) {
  const { state } = app;
  const storage = data.storage;
  const pinEnabled = Boolean(data.pin_enabled);
  const currentTheme = getCurrentTheme();
  const scanner = data.receipt_scanner || { configured: false, model: "gemini-3.5-flash-lite" };
  const aiConfig = data.ai_config || {
    configured: Boolean(scanner.configured),
    default_model: "gemini-3.5-flash-lite",
    active_model: scanner.model || "gemini-3.5-flash-lite",
    model_override: "",
    fallback_models: ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
  };

  subBody.innerHTML = `
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Tampilan</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Pilih tema warna yang paling nyaman di matamu.</p>
          </div>
        </div>
        <div class="theme-choice-grid" role="group" aria-label="Pilih tema tampilan">
          <button type="button" class="theme-choice-card ${currentTheme === "light" ? "is-active" : ""}" data-theme-choice="light" id="btn-theme-choice-light">
            <span class="theme-choice-icon">${SUN_ICON_SVG}</span>
            <span class="theme-choice-title">Mode Terang</span>
            <span class="theme-choice-desc">Bersih &amp; teduh untuk siang hari</span>
          </button>
          <button type="button" class="theme-choice-card ${currentTheme === "dark" ? "is-active" : ""}" data-theme-choice="dark" id="btn-theme-choice-dark">
            <span class="theme-choice-icon">${MOON_ICON_SVG}</span>
            <span class="theme-choice-title">Mode Gelap</span>
            <span class="theme-choice-desc">Nyaman &amp; hemat mata di malam hari</span>
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Keamanan PIN</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Lindungi catatan keuangan dengan kunci PIN opsional.</p>
          </div>
          <span class="badge ${pinEnabled ? "badge-green" : "badge-neutral"}">${pinEnabled ? "Aktif" : "Nonaktif"}</span>
        </div>
        <p class="text-secondary" style="font-size:var(--fs-body);line-height:1.45;margin-top:4px;">
          ${
            pinEnabled
              ? "Kunci PIN aktif melalui konfigurasi server (APP_PIN). Tekan tombol di bawah untuk mengunci aplikasi kapan saja."
              : "Kunci PIN belum diaktifkan. Tambahkan variabel lingkungan APP_PIN (4 sampai 6 digit) di pengaturan server bila ingin mengunci akses layar."
          }
        </p>
        ${
          pinEnabled
            ? `<div style="margin-top:12px;">
                <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-lock-now">Kunci Aplikasi Sekarang</button>
              </div>`
            : ""
        }
      </div>
    </section>

    <section class="section-block grid-2">
      <div class="card" id="card-storage-sync">
        <div class="card-title-row">
          <div>
            <h2>Penyimpanan &amp; Google Sheets</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">${escapeHtml(storage.mode_label)} (${escapeHtml(storage.db_location)})</p>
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
                  ? "Siap sinkron 2 arah otomatis ke Google Sheets."
                  : "Aplikasi berjalan lancar di SQLite lokal tanpa butuh koneksi Google Sheets."
            }
          </span>
          ${
            sync.sheet_url
              ? `<a href="${escapeHtml(sync.sheet_url)}" target="_blank" rel="noopener noreferrer" style="font-weight:700;">Buka Google Sheets</a>`
              : ""
          }
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="btn-sync-sheets-now" ${sync.configured ? "" : "title='Pasang GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON dulu'"}>
            Sinkronkan Sekarang
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Ekspor Excel</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Unduh laporan keuangan ke file .xlsx (presisi 2 desimal).</p>
          </div>
        </div>

        <div class="form-grid" style="align-items:end;">
          <div class="field">
            <label for="excel-scope-select">Unduh Laporan Excel (.xlsx)</label>
            <select id="excel-scope-select" class="select">
              <option value="active">Periode Aktif (${escapeHtml(ap.label)})</option>
              <option value="all">Semua Periode Tersimpan</option>
            </select>
          </div>
          <div class="field">
            <button type="button" class="btn btn-anchor btn-block" id="btn-export-excel">
              Unduh Excel (.xlsx)
            </button>
          </div>
        </div>
      </div>
    </section>

    <details class="section-block card settings-advanced-details" id="settings-advanced-details">
      <summary class="settings-advanced-summary">Pengaturan Lanjutan (Model AI, Webhook, Data Contoh)</summary>
      <div class="settings-advanced-body">
        <div class="settings-advanced-section" id="card-ai-config">
          <div class="card-title-row">
            <div>
              <h3>Override Model AI</h3>
              <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Status Gemini Vision dan pilihan model alternatif untuk scan struk.</p>
            </div>
            <span class="badge ${aiConfig.configured ? "badge-green" : "badge-neutral"}" id="settings-ai-status-badge">
              ${aiConfig.configured ? "AI Aktif" : "AI Belum Diatur"}
            </span>
          </div>

          <div class="callout ${aiConfig.configured ? "callout-ok" : ""}" style="margin-bottom:10px;">
            ${
              aiConfig.configured
                ? `Model aktif: <strong>${escapeHtml(aiConfig.active_model)}</strong> (Cadangan otomatis: ${escapeHtml((aiConfig.fallback_models || []).join(", ") || "tidak ada")}).`
                : `Pasang variabel lingkungan <code>GEMINI_API_KEY</code> (default <code>${escapeHtml(aiConfig.default_model)}</code>) di pengaturan server untuk mengaktifkan scan otomatis.`
            }
          </div>

          <form id="settings-ai-form" class="form-grid" style="align-items:end;">
            <div class="field">
              <label for="ai-model-override">Override Model AI (Opsional)</label>
              <input id="ai-model-override" name="model_override" type="text" class="input" value="${escapeHtml(aiConfig.model_override || "")}" placeholder="Kosong = default (${escapeHtml(aiConfig.default_model)})" />
            </div>
            <div class="field">
              <button type="submit" class="btn btn-subtle btn-block" id="btn-save-ai-config">Simpan Model AI</button>
            </div>
          </form>
        </div>

        <div class="settings-advanced-section" id="card-apps-script">
          <div class="card-title-row">
            <div>
              <h3>Google Apps Script &amp; Webhook (Edit Sheets Real-Time)</h3>
              <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">
                Pasang di Google Sheets agar edit manual pada tab langsung ikut tersinkron ke aplikasi web.
              </p>
            </div>
            <button type="button" class="btn btn-subtle btn-sm" id="btn-copy-apps-script">
              Salin Script
            </button>
          </div>
          <ol class="sync-steps">
            <li>Siapkan Google Spreadsheet, lalu bagikan akses <b>Editor</b> ke alamat <code>client_email</code> Service Account kamu.</li>
            <li>Pasang <code>GOOGLE_SHEET_ID</code>, <code>GOOGLE_SERVICE_ACCOUNT_JSON</code>, dan <code>SYNC_SECRET</code> di server.</li>
            <li>Di Google Sheets, buka <b>Extensions &rarr; Apps Script</b>, tempel kode di bawah, lalu cocokkan <code>SYNC_SECRET</code>.</li>
            <li>Buka <b>Triggers</b> &rarr; <b>Add Trigger</b> &rarr; fungsi <code>onEditSync</code>, sumber <b>From spreadsheet</b>, jenis <b>On edit</b> &rarr; <b>Save</b>.</li>
          </ol>
          <pre class="code-snippet-box"><code id="apps-script-code">${escapeHtml(sync.apps_script_code)}</code></pre>
        </div>

        <div class="settings-advanced-section adv-danger-zone-inline">
          <div class="card-title-row">
            <div>
              <h3>Data Contoh &amp; Reset Database</h3>
              <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Isi 4 bulan data simulasi untuk mencoba fitur, atau kosongkan seluruh angka ke 0.</p>
            </div>
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px;">
            <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-load-demo" ${storage.can_reset_sandbox ? "" : "disabled"}>
              Isi Data Contoh (4 Bulan)
            </button>
            <button type="button" class="btn btn-danger-soft btn-sm" id="btn-settings-reset-zero" ${storage.can_reset_sandbox ? "" : "disabled"}>
              Reset ke 0 (Mode Bersih)
            </button>
          </div>
        </div>
      </div>
    </details>
  `;

  subBody.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.setTheme(btn.dataset.themeChoice);
    });
  });
  subBody.querySelector("#btn-settings-lock-now")?.addEventListener("click", () => app.handleLockNow());

  subBody.querySelector("#btn-export-excel")?.addEventListener("click", () => {
    const scope = subBody.querySelector("#excel-scope-select").value;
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
    showToast("File Excel sedang diunduh.", { type: "success" });
  });

  subBody.querySelector("#settings-ai-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = subBody.querySelector("#btn-save-ai-config");
    const overrideVal = (subBody.querySelector("#ai-model-override")?.value || "").trim();
    if (btn) btn.disabled = true;
    try {
      const res = await api.saveAiConfig({ model_override: overrideVal });
      showToast(res.message || "Pengaturan model AI berhasil disimpan.", { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  subBody.querySelector("#btn-sync-sheets-now")?.addEventListener("click", async (ev) => {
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

  subBody.querySelector("#btn-copy-apps-script")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const code = subBody.querySelector("#apps-script-code")?.textContent || sync.apps_script_code || "";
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

  subBody.querySelector("#btn-settings-reset-zero")?.addEventListener("click", () => app.handleResetZero());
  subBody.querySelector("#btn-settings-load-demo")?.addEventListener("click", () => app.handleLoadDemo());
}
