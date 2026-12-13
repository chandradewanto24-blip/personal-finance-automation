/* Menu 5: Pengaturan Bersih (Budget & Periode, Kategori, Tampilan, Keamanan PIN, serta Accordion Pengaturan Lanjutan & Data) */

import { api } from "../api.js";
import { renderBudgetPlanner } from "../components/budgetPlanner.js";
import { openBudgetPeriodEditor, openCategoryEditor } from "../components/editors.js";
import {
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  getCurrentTheme,
  parseNominal,
  showToast,
} from "../utils.js";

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
  const periodExists = Boolean(data.period_exists);
  const def = data.defaults;
  const storage = data.storage;
  const pinEnabled = Boolean(data.pin_enabled);
  const scanner = data.receipt_scanner || { configured: false, model: "gemini-3.5-flash-lite" };
  const aiConfig = data.ai_config || {
    configured: Boolean(scanner.configured),
    default_model: "gemini-3.5-flash-lite",
    active_model: scanner.model || "gemini-3.5-flash-lite",
    model_override: "",
    fallback_models: ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
  };
  const currentTheme = getCurrentTheme();
  const apMm = String(ap.month).padStart(2, "0");
  const apMaxDay = String(new Date(ap.year, ap.month, 0).getDate()).padStart(2, "0");
  const apMinDate = `${ap.year}-${apMm}-01`;
  const apMaxDate = `${ap.year}-${apMm}-${apMaxDay}`;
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
      "Pos_Terkunci",
      "Utang_Piutang",
      "Split_Bill",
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
        <h1>Pengaturan</h1>
        <p class="page-header-sub">Atur target budget bulanan, kategori transaksi, tema tampilan, dan keamanan aplikasi.</p>
      </div>
    </div>

    <!-- 1. Budget & Periode -->
    <section class="grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Budget & Periode (${escapeHtml(ap.label)})</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">
              ${
                periodExists
                  ? "Target bulan ini sudah aktif. Kamu bisa sesuaikan kapan saja selama periode terbuka."
                  : "Belum diatur. Isi target bulanan dan harian di bawah untuk mengaktifkan jatah harian."
              }
            </p>
          </div>
          <span class="badge ${ap.period_closed ? "badge-neutral" : periodExists ? "badge-green" : "badge-yellow"}">
            ${ap.period_closed ? "Tertutup" : periodExists ? "Aktif" : "Belum Diatur"}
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
              <input id="sp-monthly" name="monthly_budget" type="text" class="input num" value="${periodExists ? formatNominalInputValue(ap.monthly_budget, { keepZero: false }) : ""}" placeholder="Contoh: 3.000.000" inputmode="decimal" data-nominal required />
            </div>
            <div class="field">
              <label for="sp-daily">Budget Harian (Rp)</label>
              <input id="sp-daily" name="default_daily_budget" type="text" class="input num" value="${periodExists ? formatNominalInputValue(ap.default_daily_budget, { keepZero: false }) : ""}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal required />
            </div>
            <div class="field field-full">
              <label for="sp-eff-start">Mulai Efektif Periode (Cutoff Tanggal Mulai, Opsional)</label>
              <input id="sp-eff-start" name="effective_start_date" type="date" class="input" min="${apMinDate}" max="${apMaxDate}" value="${escapeHtml(ap.effective_start_date || "")}" />
              <div class="form-hint">Kosongkan untuk mulai dari tanggal 1. Tanggal sebelum cutoff tidak memicu rollover maupun burn rate.</div>
            </div>
          </div>

          <details style="margin-top:12px;">
            <summary style="cursor:pointer;font-weight:700;font-size:0.82rem;color:var(--text-secondary);">
              Aturan Rollover & Pembagian Sisa (Opsional)
            </summary>
            <div class="form-grid" style="margin-top:10px;">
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
                <input id="sp-maxrew" name="maximum_reward" type="text" class="input num" value="${periodExists ? formatNominalInputValue(ap.maximum_reward) : ""}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal />
              </div>
              <div class="field">
                <label for="sp-roll-pct">Pelepasan Rollover (%)</label>
                <input id="sp-roll-pct" name="rollover_release_percentage" type="number" class="input num" value="${ap.rollover_release_percentage}" min="0" max="100" required />
              </div>
              <div class="field">
                <label for="sp-roll-cap">Batas Tambahan Harian (kosong=bebas)</label>
                <input id="sp-roll-cap" name="max_daily_rollover_cap" type="text" class="input num" value="${periodExists && ap.max_daily_rollover_cap ? formatNominalInputValue(ap.max_daily_rollover_cap, { keepZero: false }) : ""}" placeholder="Contoh: 150.000" inputmode="decimal" data-nominal />
              </div>
              <div class="field field-full">
                <label for="sp-prot">Dana Tabungan Dikunci (Rp)</label>
                <input id="sp-prot" name="protected_savings_buffer" type="text" class="input num" value="${periodExists && ap.protected_savings_buffer ? formatNominalInputValue(ap.protected_savings_buffer, { keepZero: false }) : ""}" placeholder="Contoh: 500.000 (opsional)" inputmode="decimal" data-nominal />
              </div>
            </div>
          </details>

          <div class="form-actions" style="justify-content:space-between;flex-wrap:wrap;">
            <button type="button" class="btn btn-subtle btn-sm" id="btn-toggle-visual-planner">
              Buka Budget Planner Visual
            </button>
            <button type="submit" class="btn btn-primary btn-sm" ${ap.period_closed ? "disabled" : ""}>Simpan Target Budget</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Periode Tersimpan (${data.periods.length})</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">Kelola target budget bulan yang sudah pernah kamu simpan.</p>
          </div>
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
                        Bulanan ${escapeHtml(p.monthly_budget_formatted)} | Harian ${escapeHtml(p.default_daily_budget_formatted)}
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
                <p style="margin:0;">Belum ada target budget bulanan tersimpan. Isi form di samping untuk mulai mengatur budget pertamamu.</p>
              </div>`
        }
      </div>
    </section>

    <!-- Slot Budget Planner Visual (dibuka saat pengguna menekan tombol) -->
    <section id="settings-planner-slot" class="section-block" hidden></section>

    <!-- 2. Kategori Transaksi -->
    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Kategori Transaksi (${data.categories.length})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">Tambah, ubah nama, nonaktifkan, atau hapus kategori yang belum dipakai.</p>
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

    <!-- 3. Tampilan & Keamanan PIN (Ringkas untuk pemakaian harian) -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Tampilan</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">Pilih tema warna yang paling nyaman di matamu.</p>
          </div>
        </div>
        <div class="theme-choice-grid" role="group" aria-label="Pilih tema tampilan">
          <button type="button" class="theme-choice-card ${currentTheme === "light" ? "is-active" : ""}" data-theme-choice="light" id="btn-theme-choice-light">
            <span class="theme-choice-icon" aria-hidden="true">☀️</span>
            <span class="theme-choice-title">Mode Terang</span>
            <span class="theme-choice-desc">Bersih & cerah untuk siang hari</span>
          </button>
          <button type="button" class="theme-choice-card ${currentTheme === "dark" ? "is-active" : ""}" data-theme-choice="dark" id="btn-theme-choice-dark">
            <span class="theme-choice-icon" aria-hidden="true">🌙</span>
            <span class="theme-choice-title">Mode Gelap</span>
            <span class="theme-choice-desc">Nyaman & hemat mata di malam hari</span>
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Keamanan PIN</h2>
            <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">Lindungi catatan keuangan dengan kunci PIN opsional.</p>
          </div>
          <span class="badge ${pinEnabled ? "badge-green" : "badge-neutral"}">${pinEnabled ? "Aktif" : "Nonaktif"}</span>
        </div>
        <p class="text-secondary" style="font-size:0.84rem;line-height:1.5;margin-top:4px;">
          ${
            pinEnabled
              ? "Kunci PIN aktif melalui konfigurasi server (APP_PIN). Tekan tombol di bawah untuk mengunci aplikasi kapan saja."
              : "Kunci PIN belum diaktifkan. Tambahkan variabel lingkungan APP_PIN (4 sampai 6 digit) di pengaturan server bila ingin mengunci akses layar."
          }
        </p>
        ${
          pinEnabled
            ? `<div style="margin-top:12px;">
                <button type="button" class="btn btn-subtle btn-sm" id="btn-settings-lock-now">🔒 Kunci Aplikasi Sekarang</button>
              </div>`
            : ""
        }
      </div>
    </section>

    <!-- 4. Satu Panel Lipat: Pengaturan Lanjutan & Data (Default Tertutup) -->
    <section class="section-block">
      <details class="card settings-advanced-accordion" id="settings-advanced-accordion">
        <summary class="settings-advanced-summary" id="settings-advanced-summary">
          <div class="settings-advanced-head">
            <span class="settings-advanced-title">Pengaturan Lanjutan & Data</span>
            <span class="settings-advanced-sub">Sinkronisasi Google Sheets, Apps Script, status AI Scan Struk, unduh Excel, data contoh & reset</span>
          </div>
          <span class="badge ${syncBadgeClass}" id="settings-storage-badge">${escapeHtml(sync.badge_label)}</span>
        </summary>

        <div class="settings-advanced-body">
          <!-- A. Sinkronisasi Google Sheets / SQLite & Status AI Scan Struk -->
          <div class="grid-2">
            <div class="adv-subcard" id="card-storage-sync">
              <div class="card-title-row">
                <div>
                  <h3>Penyimpanan & Google Sheets</h3>
                  <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">${escapeHtml(storage.mode_label)} (${escapeHtml(storage.db_location)})</p>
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
                        ? "Siap sinkron 2 arah (10 tab otomatis termasuk Pos_Terkunci, Utang_Piutang, Split_Bill, dan Kekayaan)."
                        : "Aplikasi berjalan lancar di SQLite lokal tanpa butuh koneksi Google Sheets."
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
              </div>
            </div>

            <div class="adv-subcard">
              <div class="card-title-row">
                <div>
                  <h3>AI Scan Struk & Ekspor Excel</h3>
                  <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Status Gemini Vision & unduh laporan .xlsx (10 sheet, presisi 2 desimal).</p>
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

              <form id="settings-ai-form" class="form-grid" style="align-items:end;margin-bottom:12px;">
                <div class="field">
                  <label for="ai-model-override">Override Model AI (Opsional)</label>
                  <input id="ai-model-override" name="model_override" type="text" class="input" value="${escapeHtml(aiConfig.model_override || "")}" placeholder="Kosong = default (${escapeHtml(aiConfig.default_model)})" />
                </div>
                <div class="field">
                  <button type="submit" class="btn btn-subtle btn-block" id="btn-save-ai-config">Simpan Model AI</button>
                </div>
              </form>

              <div class="form-grid" style="align-items:end;">
                <div class="field">
                  <label for="excel-scope-select">Unduh Laporan Excel (.xlsx)</label>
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
          </div>

          <!-- B. Google Apps Script & Webhook -->
          <div class="adv-subcard" id="card-apps-script">
            <div class="card-title-row">
              <div>
                <h3>Google Apps Script & Webhook (Edit Sheets Real-Time)</h3>
                <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">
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
              <li>Di Google Sheets, buka <b>Extensions -&gt; Apps Script</b>, tempel kode di bawah, lalu cocokkan <code>SYNC_SECRET</code>.</li>
              <li>Buka <b>Triggers</b> -&gt; <b>Add Trigger</b> -&gt; fungsi <code>onEditSync</code>, sumber <b>From spreadsheet</b>, jenis <b>On edit</b> -&gt; <b>Save</b>.</li>
            </ol>
            <pre class="code-snippet-box"><code id="apps-script-code">${escapeHtml(sync.apps_script_code)}</code></pre>
          </div>

          <!-- C. Pengaturan Bawaan Bulan Baru -->
          <div class="adv-subcard">
            <div class="card-title-row">
              <div>
                <h3>Parameter Bawaan Bulan Baru</h3>
                <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Nilai acuan sistem saat membuat periode budget baru.</p>
              </div>
            </div>
            <form id="settings-defaults-form" style="margin-top:10px;">
              <div class="form-grid-3">
                <div class="field"><label>Budget Bulanan Bawaan (Rp)</label><input name="default_monthly_budget" type="text" class="input num" value="${formatNominalInputValue(def.default_monthly_budget)}" placeholder="Contoh: 3.000.000" inputmode="decimal" data-nominal required /></div>
                <div class="field"><label>Budget Harian Bawaan (Rp)</label><input name="default_daily_budget" type="text" class="input num" value="${formatNominalInputValue(def.default_daily_budget)}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal required /></div>
                <div class="field"><label>Maksimal Reward (Rp)</label><input name="default_maximum_reward" type="text" class="input num" value="${formatNominalInputValue(def.default_maximum_reward)}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal required /></div>
                <div class="field"><label>Tabungan (%)</label><input name="default_savings_percentage" type="number" class="input num" value="${def.default_savings_percentage}" min="0" max="100" required /></div>
                <div class="field"><label>Reward (%)</label><input name="default_reward_percentage" type="number" class="input num" value="${def.default_reward_percentage}" min="0" max="100" required /></div>
                <div class="field"><label>Cadangan (%)</label><input name="default_next_month_buffer_percentage" type="number" class="input num" value="${def.default_next_month_buffer_percentage}" min="0" max="100" required /></div>
                <div class="field"><label>Minimal Konsistensi Reward (%)</label><input name="reward_min_adherence_pct" type="number" step="0.5" class="input num" value="${def.reward_min_adherence_pct}" min="0" max="100" required /></div>
                <div class="field"><label>Pelepasan Rollover (%)</label><input name="default_rollover_release_percentage" type="number" class="input num" value="${def.default_rollover_release_percentage}" min="0" max="100" required /></div>
                <div class="field"><label>Batas Tambahan Harian (Rp)</label><input name="default_max_daily_rollover_cap" type="text" class="input num" value="${def.default_max_daily_rollover_cap ? formatNominalInputValue(def.default_max_daily_rollover_cap, { keepZero: false }) : ""}" placeholder="Contoh: 0 (bebas)" inputmode="decimal" data-nominal /></div>
                <div class="field"><label>Tabungan Dikunci (Rp)</label><input name="default_protected_savings_buffer" type="text" class="input num" value="${def.default_protected_savings_buffer ? formatNominalInputValue(def.default_protected_savings_buffer, { keepZero: false }) : ""}" placeholder="Contoh: 0" inputmode="decimal" data-nominal /></div>
              </div>
              <div class="form-actions">
                <button type="submit" class="btn btn-primary btn-sm">Simpan Pengaturan Bawaan</button>
              </div>
            </form>
          </div>

          <!-- D. Data Contoh & Reset ke 0 -->
          <div class="adv-subcard adv-danger-zone">
            <div class="card-title-row">
              <div>
                <h3>Data Contoh & Reset Database</h3>
                <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Isi 4 bulan data simulasi untuk mencoba fitur, atau kosongkan seluruh angka ke 0.</p>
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
    </section>
  `;

  // Toggle Visual Budget Planner on-demand agar halaman Pengaturan awal tetap bersih & ringan
  let plannerMounted = false;
  const plannerSlot = container.querySelector("#settings-planner-slot");
  const togglePlannerBtn = container.querySelector("#btn-toggle-visual-planner");
  togglePlannerBtn?.addEventListener("click", async () => {
    const willOpen = plannerSlot.hidden;
    plannerSlot.hidden = !willOpen;
    togglePlannerBtn.textContent = willOpen ? "Tutup Budget Planner Visual" : "Buka Budget Planner Visual";
    if (willOpen && !plannerMounted) {
      plannerMounted = true;
      await renderBudgetPlanner(plannerSlot, app, { idPrefix: "set-bp" });
    }
  });

  // Pemilih Tema Terang / Gelap
  container.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.setTheme(btn.dataset.themeChoice);
    });
  });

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
    showToast("File Excel 10 sheet sedang diunduh.", { type: "success" });
  });

  // Simpan Override Model AI Scan Struk
  container.querySelector("#settings-ai-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = container.querySelector("#btn-save-ai-config");
    const overrideVal = (container.querySelector("#ai-model-override")?.value || "").trim();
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
    const monthlyVal = parseNominal(fd.get("monthly_budget"));
    const dailyVal = parseNominal(fd.get("default_daily_budget"));
    if (!monthlyVal || monthlyVal <= 0 || !dailyVal || dailyVal <= 0) {
      showToast("Target bulanan dan budget harian wajib lebih dari Rp0.", { type: "error" });
      return;
    }
    const maxRewRaw = String(fd.get("maximum_reward") || "").trim();
    const rollCapRaw = String(fd.get("max_daily_rollover_cap") || "").trim();
    const protRaw = String(fd.get("protected_savings_buffer") || "").trim();
    const effStartRaw = String(fd.get("effective_start_date") || "").trim();
    try {
      const res = await api.saveBudgetPeriod(targetYear, targetMonth, {
        monthly_budget: monthlyVal,
        default_daily_budget: dailyVal,
        savings_percentage: Number(fd.get("savings_percentage") || 80),
        reward_percentage: Number(fd.get("reward_percentage") || 10),
        next_month_buffer_percentage: Number(fd.get("next_month_buffer_percentage") || 10),
        maximum_reward: maxRewRaw ? (parseNominal(maxRewRaw) ?? 0) : Number(ap.maximum_reward || 100000),
        rollover_release_percentage: Number(fd.get("rollover_release_percentage") || 100),
        max_daily_rollover_cap: rollCapRaw ? (parseNominal(rollCapRaw) ?? 0) : 0,
        protected_savings_buffer: protRaw ? (parseNominal(protRaw) ?? 0) : 0,
        effective_start_date: effStartRaw || null,
        update_effective_start_date: true,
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
      if (p) openBudgetPeriodEditor({ ...p, exists: true }, { onSaved: () => app.refreshAll() });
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
    const rollCapRaw = String(fd.get("default_max_daily_rollover_cap") || "").trim();
    const protRaw = String(fd.get("default_protected_savings_buffer") || "").trim();
    try {
      const res = await api.saveDefaults({
        default_monthly_budget: parseNominal(fd.get("default_monthly_budget")) ?? 0,
        default_daily_budget: parseNominal(fd.get("default_daily_budget")) ?? 0,
        default_savings_percentage: Number(fd.get("default_savings_percentage") || 80),
        default_reward_percentage: Number(fd.get("default_reward_percentage") || 10),
        default_next_month_buffer_percentage: Number(fd.get("default_next_month_buffer_percentage") || 10),
        default_maximum_reward: parseNominal(fd.get("default_maximum_reward")) ?? 0,
        reward_min_adherence_pct: Number(fd.get("reward_min_adherence_pct") || 80),
        default_rollover_release_percentage: Number(fd.get("default_rollover_release_percentage") || 100),
        default_max_daily_rollover_cap: rollCapRaw ? (parseNominal(rollCapRaw) ?? 0) : 0,
        default_protected_savings_buffer: protRaw ? (parseNominal(protRaw) ?? 0) : 0,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}
