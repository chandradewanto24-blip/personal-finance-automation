/* Menu 1: Dashboard Harian (Hero Full-Width, Posisi Kas 3 Lapis, Proyeksi Nyata 2 Skenario, Kategori Drill-Down, Dompet, & Analitik MoM) */

import { api } from "../api.js";
import { openAccountMutationsDrawer } from "../components/accountMutationsDrawer.js";
import { renderCashThreeLayersCard } from "../components/cashLayersCard.js";
import { openCategoryDetailDrawer } from "../components/categoryDrawer.js";
import { openDebtFormDrawer } from "../components/debtLedger.js";
import { openBudgetPeriodEditor } from "../components/editors.js";
import { openLockedPocketModal } from "../components/lockedPocketsPanel.js";
import { renderQuickInputWidget } from "../components/quickInput.js";
import {
  renderCategoryAnalyticsDistribution,
  renderCategoryTrendChart,
  renderDailyTrendChart,
  renderWeeklyBarChart,
} from "../charts.js";
import {
  badgeClass,
  confirmDialog,
  escapeHtml,
  formatSignedRupiah,
  showToast,
} from "../utils.js";

export async function renderDashboardView(container, app) {
  const { state } = app;
  const data = await api.getDashboard({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const activeTab = state.dashboardTab === "analytics" ? "analytics" : "summary";
  state.dashboardTab = activeTab;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Dashboard ${escapeHtml(data.monthly_summary.month_label)}</h1>
        <p class="page-header-sub">Acuan tanggal: ${escapeHtml(data.reference_date_label)}</p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Tampilan Dashboard">
        <button type="button" class="tab-btn ${activeTab === "summary" ? "is-active" : ""}" data-dtab="summary" id="tab-dash-summary">Ringkasan</button>
        <button type="button" class="tab-btn ${activeTab === "analytics" ? "is-active" : ""}" data-dtab="analytics" id="tab-dash-analytics">Analitik & Reward</button>
      </div>
    </div>

    <div id="dash-body-slot"></div>
  `;

  container.querySelectorAll("[data-dtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dashboardTab = btn.dataset.dtab;
      renderDashboardView(container, app);
    });
  });

  const body = container.querySelector("#dash-body-slot");
  if (activeTab === "analytics") {
    renderDashboardAnalyticsTab(body, data, container, app);
  } else {
    renderDashboardSummaryTab(body, data, container, app);
  }
}

function renderDashboardSummaryTab(body, data, rootContainer, app) {
  const { state } = app;
  const hero = data.hero;
  const ms = data.monthly_summary;
  const proj = data.projection || {};
  const ledger = data.ledger_summary || {};
  const cl = data.cash_three_layers || {};
  const cashProj = cl.cash_projection || {};

  const heroValueClass =
    hero.remaining_today < 0
      ? "color:#FCA5A5;"
      : hero.status_tone === "yellow"
        ? "color:#FDE68A;"
        : "";

  const heroContextLine = !data.period_exists
    ? `Atur target budget ${escapeHtml(ms.month_label)} agar jatah harian aktif.`
    : ms.effective_start_date_label
      ? `Periode efektif mulai ${escapeHtml(ms.effective_start_date_label)} (${ms.active_days_in_month} hari aktif).`
      : "";

  const depletionOnce = proj.estimated_depletion_label
    ? {
        label: "Estimasi Habis Budget",
        value: proj.estimated_depletion_label,
        subPrefix: "Proyeksi akhir:",
        subAmount: proj.projected_end_balance_formatted || "Rp0",
      }
    : {
        label: "Proyeksi Akhir Bulan",
        value: proj.projected_end_balance_formatted || "Rp0",
        subPrefix: proj.status_tone === "green" ? "Ritme belanja aman" : "Pantau belanja harian",
        subAmount: "",
      };

  const catSort = state.categorySort === "allocated" ? "allocated" : "spent";
  state.categorySort = catSort;
  const sortedCategories = [...(data.unified_categories || [])].sort((a, b) => {
    if (catSort === "allocated") {
      return (b.allocated_amount - a.allocated_amount) || (b.spent_amount - a.spent_amount);
    }
    return (b.spent_amount - a.spent_amount) || (b.allocated_amount - a.allocated_amount);
  });

  const showAllCats = Boolean(state.showAllDashCats);
  const visibleCategories = showAllCats ? sortedCategories : sortedCategories.slice(0, 5);
  const hasMoreCats = sortedCategories.length > 5;

  const walletFilter = state.walletFilter || "all";
  state.walletFilter = walletFilter;
  const allAccounts = ledger.accounts || [];
  const filteredAccounts = allAccounts.filter((acc) => {
    if (walletFilter === "liquid") return ["bank", "ewallet", "cash"].includes(acc.account_type);
    if (walletFilter === "savings") return acc.account_type === "savings";
    if (walletFilter === "reward") return acc.account_type === "reward_wallet";
    return true;
  });

  body.innerHTML = `
    <!-- 1. Hero Jatah Hari Ini (Full-Width Presisi + 4 Metrik Inti) -->
    <section class="hero-card is-precision" aria-label="Ringkasan jatah hari ini">
      <div class="hero-top-bar">
        <div class="hero-focus">
          <div class="hero-title-row">
            <span class="hero-kicker">Sisa Jatah Hari Ini (${escapeHtml(hero.focus_date_label)})</span>
            <span class="${badgeClass(hero.status_tone)}">${escapeHtml(hero.status_label)}</span>
          </div>
          <div class="hero-focus-amount" style="${heroValueClass}">${escapeHtml(hero.remaining_today_formatted)}</div>
          ${heroContextLine ? `<p class="hero-focus-note">${heroContextLine}</p>` : ""}
        </div>
        <div class="hero-actions-row">
          <button type="button" class="btn hero-btn-primary btn-sm" id="btn-hero-planner">Atur Budget</button>
          <button type="button" class="btn hero-btn-ghost btn-sm" id="btn-hero-edit-target">Edit Target</button>
        </div>
      </div>

      ${hero.guardrail_message ? `<div class="hero-guardrail-bar">${escapeHtml(hero.guardrail_message)}</div>` : ""}

      <div class="hero-metric-strip">
        <div class="hero-metric-cell">
          <span class="hero-metric-label">Jatah Hari Ini</span>
          <span class="hero-metric-val">${escapeHtml(hero.effective_available_formatted)}</span>
        </div>
        <div class="hero-metric-cell">
          <span class="hero-metric-label">Terpakai Hari Ini</span>
          <span class="hero-metric-val">${escapeHtml(hero.actual_today_formatted)}</span>
        </div>
        <div class="hero-metric-cell">
          <span class="hero-metric-label">Budget Dasar</span>
          <span class="hero-metric-val">${escapeHtml(hero.daily_base_formatted)}</span>
        </div>
        <div class="hero-metric-cell">
          <span class="hero-metric-label">Rollover Kemarin</span>
          <span class="hero-metric-val">${escapeHtml(hero.usable_opening_formatted)}</span>
        </div>
      </div>
    </section>

    <!-- Aksi Cepat Harian (1-2 Klik dari Layar Utama) -->
    <section class="daily-action-strip" aria-label="Aksi cepat harian">
      <button type="button" class="daily-action-btn is-primary" id="btn-dash-act-expense">+ Pengeluaran</button>
      <button type="button" class="daily-action-btn" id="btn-dash-act-income">+ Pemasukan</button>
      <button type="button" class="daily-action-btn" id="btn-dash-act-transfer">Transfer</button>
      <button type="button" class="daily-action-btn" id="btn-dash-act-debt">Utang / Piutang</button>
    </section>

    ${
      Array.isArray(data.recurring?.reminders) && data.recurring.reminders.length > 0
        ? `<section class="section-block recurring-reminder-strip" id="dash-recurring-reminders" aria-label="Pengingat transaksi rutin">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <div>
                <strong style="font-size:0.9rem;">Pengingat Transaksi Rutin (${data.recurring.reminders.length})</strong>
                <span class="text-muted" style="font-size:0.78rem;margin-left:6px;">Tagihan / jadwal rutin yang mendekati atau melewati jatuh tempo.</span>
              </div>
              <button type="button" class="btn btn-subtle btn-xs" id="btn-dash-manage-recurring">Kelola Rutin</button>
            </div>
            <div class="list-stack">
              ${data.recurring.reminders
                .map((it) => {
                  const tpl = it.template;
                  const urgCls =
                    it.urgency === "overdue"
                      ? "badge-red"
                      : it.urgency === "due_today" || it.urgency === "due_soon"
                        ? "badge-amber"
                        : "badge-neutral";
                  return `
                <div class="recurring-reminder-item" data-dash-rec-item="${tpl.id}">
                  <div class="list-row-main">
                    <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                      <span>${escapeHtml(tpl.name)}</span>
                      <span class="badge ${urgCls}">${escapeHtml(it.urgency_label)}</span>
                    </div>
                    <div class="list-row-sub">
                      ${escapeHtml(tpl.tx_type_label)} | Jatuh tempo ${escapeHtml(it.due_date_label)} | ${escapeHtml(tpl.account_name || "Tanpa Akun")}
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <strong class="tx-amount ${tpl.tx_type === "pemasukan" ? "text-pos" : ""}">${escapeHtml(tpl.amount_formatted)}</strong>
                    <button type="button" class="btn btn-primary btn-xs" data-dash-rec-record="${tpl.id}">Catat Bulan Ini</button>
                    <button type="button" class="btn btn-subtle btn-xs" data-dash-rec-skip="${tpl.id}">Lewati Bulan Ini</button>
                  </div>
                </div>
              `;
                })
                .join("")}
            </div>
          </section>`
        : ""
    }

    <!-- 2. Catat Cepat 1 Baris -->
    <section class="section-block" id="dash-quick-input-slot"></section>

    <!-- 3. Posisi Kas Nyata 3 Lapis (Stacked Bar, Pos Terkunci, Saldo Efektif, Cash Runway, Net Cashflow) -->
    <div id="dash-cash-layers-slot"></div>

    <!-- 4. Proyeksi Otomatis (+ Proyeksi Saldo Kas Nyata 2 Skenario) & Ringkasan Budget -->
    <section class="section-block grid-2">
      <div class="card" id="dash-projection-card">
        <div class="card-title-row">
          <div>
            <h2>Proyeksi Otomatis</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">${escapeHtml(proj.detail_text || proj.headline || "Prediksi ritme belanja bulan berjalan.")}</p>
          </div>
          <span class="${badgeClass(proj.status_tone || "neutral")}">${escapeHtml(ms.pacing_status_label)}</span>
        </div>
        <div class="compact-stat-strip">
          <div class="compact-stat-box">
            <div class="compact-stat-label">Jatah Aman Adaptif/hari</div>
            <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(proj.adaptive_daily_limit_formatted || "Rp0")}</span></div>
            <div class="compact-stat-sub">${proj.days_remaining_including_today ?? ms.remaining_days} hari tersisa</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Burn Rate/hari</div>
            <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(proj.burn_rate_daily_formatted || "Rp0/hari")}</span></div>
            <div class="compact-stat-sub"><span class="nowrap-val">${Number(proj.burn_rate_pct_of_daily_budget || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span> dari dasar</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">${escapeHtml(depletionOnce.label)}</div>
            <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(depletionOnce.value)}</span></div>
            <div class="compact-stat-sub">
              ${
                depletionOnce.subAmount
                  ? `<span class="nowrap-val">${escapeHtml(depletionOnce.subPrefix)} ${escapeHtml(depletionOnce.subAmount)}</span>`
                  : escapeHtml(depletionOnce.subPrefix)
              }
            </div>
          </div>
        </div>

        <div class="cash-proj-compare" id="dash-cash-eom-compare" aria-label="Proyeksi saldo kas nyata akhir bulan">
          <div class="cash-proj-scenario is-safe">
            <div class="compact-stat-label">Proyeksi Kas Akhir Bulan (Patuh Sisa Budget)</div>
            <div class="compact-stat-value ${Number(cashProj.projected_end_patuh_budget || 0) < 0 ? "text-neg" : "text-pos"}">
              <span class="nowrap-val">${escapeHtml(cashProj.projected_end_patuh_budget_formatted || cl.total_saldo_kas_formatted || "Rp0")}</span>
            </div>
            <div class="compact-stat-sub">Jika menghabiskan maks <span class="nowrap-val">${escapeHtml(cashProj.projected_spend_patuh_budget_formatted || "Rp0")}</span> lagi</div>
          </div>
          <div class="cash-proj-scenario is-burn">
            <div class="compact-stat-label">Proyeksi Kas Akhir Bulan (Lanjut Burn Rate)</div>
            <div class="compact-stat-value ${Number(cashProj.projected_end_burn_rate || 0) < 0 ? "text-neg" : ""}">
              <span class="nowrap-val">${escapeHtml(cashProj.projected_end_burn_rate_formatted || cl.total_saldo_kas_formatted || "Rp0")}</span>
            </div>
            <div class="compact-stat-sub">Selisih vs patuh budget: <span class="nowrap-val">${escapeHtml(cashProj.delta_patuh_vs_burn_formatted || "Rp0")}</span></div>
          </div>
        </div>
      </div>

      <div class="card" id="dash-budget-summary-card">
        <div class="card-title-row">
          <div>
            <h2>Ringkasan Budget</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">
              ${ms.elapsed_days} dari ${ms.active_days_in_month} hari aktif (${escapeHtml(ms.time_elapsed_formatted)})
              ${ms.locked_pocket_expense > 0 ? ` | Pos Terkunci: <span class="nowrap-val">${escapeHtml(ms.locked_pocket_expense_formatted)}</span>` : ""}
            </p>
          </div>
          <span class="badge ${ms.budget_utilization_pct > 100 ? "badge-red" : "badge-teal"} num nowrap-val">${escapeHtml(ms.budget_utilization_formatted)}</span>
        </div>
        <div class="compact-stat-strip">
          <div class="compact-stat-box">
            <div class="compact-stat-label">Target Bulanan</div>
            <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(ms.monthly_budget_formatted)}</span></div>
            <div class="compact-stat-sub"><span class="nowrap-val">Rollover: ${escapeHtml(ms.accumulated_rollover_formatted)}</span></div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Terpakai Operasional</div>
            <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(ms.core_budget_expense_formatted)}</span></div>
            <div class="compact-stat-sub">${ms.active_transaction_count} transaksi | <span class="nowrap-val">Reward ${escapeHtml(ms.reward_expense_formatted)}</span></div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Sisa Budget Bulan Ini</div>
            <div class="compact-stat-value ${ms.remaining_budget < 0 ? "text-neg" : "text-pos"}"><span class="nowrap-val">${escapeHtml(ms.remaining_budget_formatted)}</span></div>
            <div class="compact-stat-sub"><span class="nowrap-val">Pemasukan ${escapeHtml(ms.total_cash_inflow_formatted)}</span></div>
          </div>
        </div>
      </div>
    </section>

    <!-- 5. Kategori Terpadu (Ringkas 5 Teratas + Klik untuk Drill-Down Transaksi) -->
    <section class="section-block card" id="dashboard-categories-unified">
      <div class="card-title-row">
        <div>
          <h2>Kategori: Realisasi & Rencana (${sortedCategories.length})</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Ketuk baris kategori mana saja untuk membuka daftar transaksinya.</p>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <div class="cat-sort-group" role="group" aria-label="Urutkan kategori">
            <button type="button" class="tab-btn ${catSort === "spent" ? "is-active" : ""}" data-cat-sort="spent">Realisasi Terbesar</button>
            <button type="button" class="tab-btn ${catSort === "allocated" ? "is-active" : ""}" data-cat-sort="allocated">Alokasi</button>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-cat-adjust-slider">Sesuaikan Slider</button>
        </div>
      </div>

      ${
        visibleCategories.length
          ? `<div class="cat-unified-list">
              ${visibleCategories
                .map((c) => {
                  const pctBar = c.allocated_amount > 0 ? Math.min(100, c.used_pct) : (c.spent_amount > 0 ? 100 : 0);
                  const fillCls = c.is_over ? "is-over" : c.used_pct >= 85 ? "is-tight" : "";
                  const remCls = c.remaining_amount < 0 ? "text-neg" : "text-pos";
                  const clickableAttr = c.category_id ? `data-dash-cat-id="${c.category_id}"` : "";
                  return `
                    <button type="button" class="cat-unified-row ${c.category_id ? "is-clickable" : ""}" ${clickableAttr} ${c.category_id ? "" : "disabled"}>
                      <div class="cat-unified-top">
                        <div class="cat-unified-name-wrap">
                          <span class="cat-unified-name">${escapeHtml(c.category_name)}</span>
                          <span class="cat-tx-count">${c.transaction_count}x</span>
                        </div>
                        <div class="cat-unified-amounts num nowrap-val">
                          <span>${escapeHtml(c.spent_formatted)}</span>
                          <span class="text-muted"> / ${escapeHtml(c.allocated_formatted)}</span>
                        </div>
                      </div>
                      <div class="cat-thin-track" role="progressbar" aria-valuenow="${Math.round(pctBar)}" aria-valuemin="0" aria-valuemax="100">
                        <div class="cat-thin-fill ${fillCls}" style="width:${pctBar}%;"></div>
                      </div>
                      <div class="cat-unified-meta">
                        <span>Porsi ${Number(c.pct_of_spending || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% belanja (${Number(c.used_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% target) | Jatah <span class="nowrap-val">${escapeHtml(c.daily_formatted)}/hari</span></span>
                        <span class="${remCls} nowrap-val" style="font-weight:700;">Sisa ${escapeHtml(c.remaining_formatted)}</span>
                      </div>
                    </button>
                  `;
                })
                .join("")}
            </div>
            ${
              hasMoreCats
                ? `<div style="display:flex;justify-content:center;margin-top:10px;">
                    <button type="button" class="btn btn-subtle btn-sm" id="btn-dash-toggle-cats">
                      ${showAllCats ? "Tampilkan 5 teratas" : `Lihat semua (${sortedCategories.length})`}
                    </button>
                  </div>`
                : ""
            }`
          : `<div class="empty-state" style="padding:18px;">
              <h3>Belum ada pengeluaran atau alokasi kategori</h3>
              <p>Atur alokasi kategori di Budget Planner atau catat transaksi pertamamu.</p>
            </div>`
      }
    </section>

    <!-- 6. Saldo Dompet & Rekening Interaktif (1 Link Kelola Dompet di Pojok Kanan) -->
    <section class="section-block card" id="dashboard-wallets-card">
      <div class="card-title-row">
        <div>
          <h2>Saldo Dompet & Rekening</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Ketuk rekening mana saja untuk melihat Mutasi Rekening.</p>
        </div>
        <button type="button" class="btn btn-ghost btn-xs dash-card-link" id="btn-dash-qa-wallets">Kelola Dompet -></button>
      </div>

      <div class="wallet-kpi-grid" style="margin-bottom:12px;">
        <button type="button" class="wallet-kpi-card ${walletFilter === "all" ? "is-selected" : ""}" data-dw-filter="all">
          <span class="wallet-kpi-label">Total Saldo</span>
          <span class="wallet-kpi-val num nowrap-val">${escapeHtml(ledger.total_net_worth_formatted || "Rp0")}</span>
          <span class="wallet-kpi-sub">${ledger.active_account_count || 0} akun aktif</span>
        </button>
        <button type="button" class="wallet-kpi-card ${walletFilter === "liquid" ? "is-selected" : ""}" data-dw-filter="liquid">
          <span class="wallet-kpi-label">Dana Cair</span>
          <span class="wallet-kpi-val num nowrap-val">${escapeHtml(ledger.liquid_balance_formatted || "Rp0")}</span>
          <span class="wallet-kpi-sub">Bebas pos: <span class="nowrap-val">${escapeHtml(ledger.free_liquid_balance_formatted || "Rp0")}</span></span>
        </button>
        <button type="button" class="wallet-kpi-card ${walletFilter === "savings" ? "is-selected" : ""}" data-dw-filter="savings">
          <span class="wallet-kpi-label">Tabungan</span>
          <span class="wallet-kpi-val num nowrap-val">${escapeHtml(ledger.savings_balance_formatted || "Rp0")}</span>
          <span class="wallet-kpi-sub">Pos Terkunci: <span class="nowrap-val">${escapeHtml(ledger.locked_savings_buffer_total_formatted || "Rp0")}</span></span>
        </button>
        <button type="button" class="wallet-kpi-card ${walletFilter === "reward" ? "is-selected" : ""}" data-dw-filter="reward">
          <span class="wallet-kpi-label">Dompet Reward</span>
          <span class="wallet-kpi-val num nowrap-val text-amber">${escapeHtml(ledger.reward_wallet_balance_formatted || "Rp0")}</span>
          <span class="wallet-kpi-sub">Hadiah terpisah harian</span>
        </button>
      </div>

      ${
        filteredAccounts.length
          ? `<div class="grid-3">
              ${filteredAccounts
                .map((acc) => {
                  const hasLocked = Number(acc.locked_amount || 0) > 0 || Number(acc.linked_pocket_count || 0) > 0;
                  return `
                <button type="button" class="list-row dash-acc-btn wallet-card-interactive" data-dash-acc-mutasi="${acc.id}" style="padding:10px 12px;width:100%;text-align:left;">
                  <div class="list-row-main">
                    <div class="list-row-title">${escapeHtml(acc.name)}</div>
                    <div class="list-row-sub">
                      ${escapeHtml(acc.account_type_label)}
                      ${
                        hasLocked
                          ? ` | Terkunci ${escapeHtml(acc.locked_amount_formatted)} | Bebas ${escapeHtml(acc.free_amount_formatted)}`
                          : " | Lihat Mutasi"
                      }
                    </div>
                  </div>
                  <strong class="num nowrap-val">${escapeHtml(acc.current_balance_formatted)}</strong>
                </button>
              `;
                })
                .join("")}
            </div>`
          : `<p class="text-muted" style="font-size:0.82rem;margin:0;">Tidak ada akun di filter ini. Ketuk <b>Kelola Dompet -></b> untuk menambah akun.</p>`
      }
    </section>

    <!-- 7. Grafik Tren Harian & Ringkasan Mingguan -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Tren Belanja Harian</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Sentuh atau arahkan kursor ke batang tanggal untuk melihat detail.</p>
          </div>
        </div>
        <div id="dash-daily-chart-slot"></div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Ringkasan Mingguan</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Perbandingan rencana vs realisasi tiap minggu Senin sampai Minggu.</p>
          </div>
        </div>
        <div id="dash-weekly-chart-slot"></div>
      </div>
    </section>
  `;

  renderCashThreeLayersCard(body.querySelector("#dash-cash-layers-slot"), data.cash_three_layers, {
    title: "Posisi Kas Nyata (3 Lapis)",
    subtitle: "Menghubungkan saldo rekening nyata, sisa budget operasional, pos terkunci, dan dana bebas murni.",
    compact: true,
    onLockFund: () =>
      openLockedPocketModal({
        pocket: null,
        cashLayers: data.cash_three_layers,
        accounts: allAccounts,
        state,
        onSaved: () => app.refreshAll(),
      }),
    onNavigateBudget: () => app.navigate("budget", { budgetSubTab: "planner" }),
    onNavigatePockets: () => app.navigate("budget", { budgetSubTab: "pockets" }),
    onNavigateDebts: () => app.navigate("transactions", { txSubTab: "talangan" }),
  });

  body.querySelectorAll("[data-dash-cat-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cid = Number(btn.dataset.dashCatId);
      if (cid) {
        openCategoryDetailDrawer({
          categoryId: cid,
          app,
          onMutated: () => app.refreshAll(),
        });
      }
    });
  });

  body.querySelector("#btn-dash-toggle-cats")?.addEventListener("click", () => {
    state.showAllDashCats = !state.showAllDashCats;
    renderDashboardSummaryTab(body, data, rootContainer, app);
  });

  body.querySelectorAll("[data-dash-acc-mutasi]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openAccountMutationsDrawer({
        accountId: Number(btn.dataset.dashAccMutasi),
        app,
        onMutated: () => app.refreshAll(),
      });
    });
  });

  body.querySelector("#btn-hero-planner")?.addEventListener("click", () => {
    app.navigate("budget", { budgetSubTab: "planner" });
  });
  body.querySelector("#btn-hero-edit-target")?.addEventListener("click", () => {
    openBudgetPeriodEditor(data.period, { onSaved: () => app.refreshAll() });
  });
  body.querySelector("#btn-dash-act-expense")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "expense" });
  });
  body.querySelector("#btn-dash-act-income")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "income" });
  });
  body.querySelector("#btn-dash-act-transfer")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "transfer" });
  });
  body.querySelector("#btn-dash-act-debt")?.addEventListener("click", () => {
    openDebtFormDrawer({
      state,
      accounts: state.meta?.accounts || [],
      categories: state.meta?.categories || [],
      knownPeople: state.meta?.known_people || [],
      onSaved: () => app.refreshAll(),
    });
  });

  renderQuickInputWidget(body.querySelector("#dash-quick-input-slot"), {
    state,
    inputId: "dash-quick-input",
    onSaved: () => app.refreshAll(),
  });

  body.querySelectorAll("[data-cat-sort]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.categorySort = btn.dataset.catSort;
      renderDashboardSummaryTab(body, data, rootContainer, app);
    });
  });
  body.querySelector("#btn-cat-adjust-slider")?.addEventListener("click", () => {
    app.navigate("budget", { budgetSubTab: "planner" });
  });

  body.querySelectorAll("[data-dw-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletFilter = btn.dataset.dwFilter;
      renderDashboardSummaryTab(body, data, rootContainer, app);
    });
  });
  body.querySelector("#btn-dash-qa-wallets")?.addEventListener("click", () => {
    app.navigate("wallets", { walletSubTab: "accounts" });
  });

  body.querySelector("#btn-dash-manage-recurring")?.addEventListener("click", () => {
    app.navigate("settings", { settingsSubTab: "recurring" });
  });

  body.querySelectorAll("[data-dash-rec-record]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.dashRecRecord);
      btn.disabled = true;
      try {
        const res = await api.recordRecurring(id, {
          year: state.year,
          month: state.month,
          action_date: state.asOfDate,
        });
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  body.querySelectorAll("[data-dash-rec-skip]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.dashRecSkip);
      btn.disabled = true;
      try {
        const res = await api.skipRecurring(id, {
          year: state.year,
          month: state.month,
          action_date: state.asOfDate,
        });
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  renderDailyTrendChart(body.querySelector("#dash-daily-chart-slot"), data.charts.daily, data.period_exists);
  renderWeeklyBarChart(body.querySelector("#dash-weekly-chart-slot"), data.charts.weekly, data.period_exists);
}

function renderDashboardAnalyticsTab(body, data, rootContainer, app) {
  const { state } = app;
  const rw = data.reward;
  const kpis = data.kpis || [];
  const weekly = data.weekly_rows || [];
  const ca = data.category_analytics || {};
  const catRows = ca.categories || [];
  const mom = ca.mom_summary || {};

  state.catTrendMode = state.catTrendMode || "monthly";
  if (!Array.isArray(state.catTrendFilterIds)) {
    state.catTrendFilterIds = [];
  }

  const momDeltaText = mom.has_prev_month_data
    ? `${mom.delta_amount_formatted || "Rp0"} (${mom.delta_pct !== null && mom.delta_pct !== undefined ? `${mom.delta_pct > 0 ? "+" : ""}${Number(mom.delta_pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%` : "0%"})`
    : "Belum ada data bulan lalu";

  const momBadge = !mom.has_prev_month_data
    ? `<span class="badge badge-neutral">Belum ada pembanding</span>`
    : mom.direction === "up"
      ? `<span class="badge badge-red num nowrap-val">Naik ${Number(mom.delta_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span>`
      : mom.direction === "down"
        ? `<span class="badge badge-green num nowrap-val">Hemat ${Math.abs(Number(mom.delta_pct || 0)).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span>`
        : `<span class="badge badge-neutral">Stabil</span>`;

  const openCatDrawer = (catId) => {
    if (!catId) return;
    openCategoryDetailDrawer({
      categoryId: catId,
      app,
      onMutated: () => app.refreshAll(),
    });
  };

  body.innerHTML = `
    <!-- 1. Analitik Kategori & Perbandingan Antar Bulan (MoM) -->
    <section class="card" id="dash-category-analytics-card">
      <div class="card-title-row">
        <div>
          <h2>Analitik Kategori & Perbandingan MoM (${escapeHtml(ca.month_label || data.monthly_summary.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">Ketuk potongan donat atau baris kategori untuk melihat daftar transaksi rinciannya.</p>
        </div>
        ${momBadge}
      </div>

      <div class="compact-stat-strip" style="margin-bottom:14px;">
        <div class="compact-stat-box">
          <div class="compact-stat-label">Belanja Operasional Bulan Ini</div>
          <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(mom.current_total_formatted || ca.total_spent_formatted || "Rp0")}</span></div>
          <div class="compact-stat-sub">Bulan lalu (${escapeHtml(mom.prev_month_label || "-")}): <span class="nowrap-val">${escapeHtml(mom.prev_total_formatted || "Rp0")}</span></div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Selisih Antar Bulan (MoM)</div>
          <div class="compact-stat-value ${mom.has_prev_month_data ? (mom.direction === "up" ? "text-neg" : "text-pos") : ""}"><span class="nowrap-val">${escapeHtml(momDeltaText)}</span></div>
          <div class="compact-stat-sub">${mom.has_prev_month_data ? "Perbandingan total pengeluaran operasional" : "Data bulan sebelumnya masih kosong"}</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Sorotan Perubahan Terbesar</div>
          <div class="compact-stat-value" style="font-size:0.84rem;white-space:normal;">
            ${
              mom.top_gainer
                ? `Naik: ${escapeHtml(mom.top_gainer.category_name)} (${escapeHtml(mom.top_gainer.mom_delta_formatted)})`
                : mom.top_saver
                  ? `Hemat: ${escapeHtml(mom.top_saver.category_name)} (${escapeHtml(mom.top_saver.mom_delta_formatted)})`
                  : "Belum ada selisih signifikan"
            }
          </div>
          <div class="compact-stat-sub">
            ${mom.top_saver && mom.top_gainer ? `Hemat: ${escapeHtml(mom.top_saver.category_name)} (${escapeHtml(mom.top_saver.mom_delta_formatted)})` : "Berdasarkan histori kategori aktif"}
          </div>
        </div>
      </div>

      <div id="dash-cat-distribution-slot"></div>
    </section>

    <!-- 2. Realisasi vs Alokasi Budget + Tren Kategori -->
    <section class="section-block grid-2">
      <div class="card" id="dash-cat-alloc-vs-actual">
        <div class="card-title-row">
          <div>
            <h2>Realisasi vs Alokasi Budget</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Status pemakaian terhadap porsi target kategori bulan ini.</p>
          </div>
        </div>
        ${
          catRows.length
            ? `<div class="cat-ranking-list">
                ${catRows
                  .map((c) => {
                    const statusBadge =
                      c.allocation_status === "over_limit"
                        ? `<span class="badge badge-red">Lewat Batas</span>`
                        : c.allocation_status === "near_limit"
                          ? `<span class="badge badge-amber">Mendekati Batas</span>`
                          : c.allocation_status === "safe"
                            ? `<span class="badge badge-green">Aman</span>`
                            : `<span class="badge badge-neutral">Tanpa Alokasi</span>`;
                    const pct = c.allocated_amount > 0 ? Math.min(100, Number(c.budget_utilization_pct || 0)) : (c.total_spent > 0 ? 100 : 0);
                    const barColor =
                      c.allocation_status === "over_limit"
                        ? "var(--tone-red-bar)"
                        : c.allocation_status === "near_limit"
                          ? "var(--tone-amber-bar)"
                          : "var(--tone-green-bar)";
                    return `
                  <button type="button" class="cat-ranking-row" data-analytics-cat-id="${c.category_id ?? ""}" ${c.category_id == null ? "disabled" : ""}>
                    <div class="cat-ranking-top">
                      <span class="cat-ranking-name">${escapeHtml(c.category_name)} ${statusBadge}</span>
                      <span class="num nowrap-val" style="font-size:0.82rem;font-weight:700;">
                        ${escapeHtml(c.total_spent_formatted)}
                        <span class="text-muted">/ ${c.allocated_amount > 0 ? escapeHtml(c.allocated_amount_formatted) : "Belum diatur"}</span>
                      </span>
                    </div>
                    <div class="progress-track" style="height:7px;">
                      <div class="progress-fill" style="width:${pct.toFixed(1)}%;background:${barColor};"></div>
                    </div>
                  </button>
                `;
                  })
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.82rem;margin:0;">Belum ada kategori untuk dibandingkan.</p>`
        }
      </div>

      <div class="card" id="dash-cat-trend-card">
        <div class="card-title-row">
          <div>
            <h2>Tren Belanja per Kategori</h2>
            <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Pilih 1 atau beberapa kategori untuk membandingkan tren mingguan atau antar bulan.</p>
          </div>
        </div>
        <div id="dash-cat-trend-slot"></div>
      </div>
    </section>

    <!-- 3. Evaluasi Reward & Tutup Periode -->
    <section class="section-block card" id="dash-reward-card">
      <div class="card-title-row">
        <div>
          <h2>Evaluasi Reward & Tutup Periode (${escapeHtml(data.monthly_summary.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">
            Tabungan akhir bulan diverifikasi konsistensi harian min ${rw.min_adherence_required_pct}%.
          </p>
        </div>
        <span class="${badgeClass(rw.status_tone)}">${escapeHtml(rw.status_label)}</span>
      </div>

      <div class="compact-stat-strip" style="margin-bottom:14px;">
        <div class="compact-stat-box">
          <div class="compact-stat-label">${escapeHtml(rw.savings_label)}</div>
          <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(rw.verified_monthly_savings_formatted)}</span></div>
          <div class="compact-stat-sub">Tabungan ${rw.savings_percentage}% | Buffer ${rw.next_month_buffer_percentage}%</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Jatah Tabungan Disalurkan</div>
          <div class="compact-stat-value text-pos"><span class="nowrap-val">${escapeHtml(rw.savings_allocation_formatted)}</span></div>
          <div class="compact-stat-sub">Proyeksi: <span class="nowrap-val">${escapeHtml(rw.projected_savings_formatted)}</span></div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Jatah Reward</div>
          <div class="compact-stat-value text-amber"><span class="nowrap-val">${escapeHtml(rw.reward_allowance_formatted)}</span></div>
          <div class="compact-stat-sub">Batas maks <span class="nowrap-val">${escapeHtml(rw.maximum_reward_formatted)}</span></div>
        </div>
      </div>

      ${
        rw.lock_reasons && rw.lock_reasons.length
          ? `<div class="callout callout-warn" style="margin-bottom:12px;">${rw.lock_reasons.map(escapeHtml).join(" | ")}</div>`
          : ""
      }

      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        ${
          rw.can_close
            ? `<button type="button" class="btn btn-primary btn-sm" id="btn-close-period">Tutup & Konfirmasi Periode</button>`
            : ""
        }
        ${
          rw.can_reopen
            ? `<button type="button" class="btn btn-subtle btn-sm" id="btn-reopen-period">Buka Kembali Periode</button>`
            : ""
        }
      </div>

      ${
        rw.can_disburse
          ? `<form id="reward-disburse-form" style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border-subtle);">
              <h3 style="margin-bottom:8px;">Salurkan Tabungan & Reward Akhir Bulan</h3>
              <div class="form-grid">
                <div class="field">
                  <label for="ds-src">Dari Akun Sumber</label>
                  <select id="ds-src" name="source_account_id" class="select">
                    ${(rw.source_accounts || []).map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label for="ds-sav">Ke Akun Tabungan</label>
                  <select id="ds-sav" name="savings_account_id" class="select">
                    ${(rw.savings_accounts || []).map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label for="ds-rew">Ke Dompet Reward</label>
                  <select id="ds-rew" name="reward_account_id" class="select">
                    ${(rw.reward_accounts || []).map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label for="ds-date">Tanggal Penyaluran</label>
                  <input id="ds-date" name="disbursement_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" />
                </div>
              </div>
              <div class="form-actions">
                <button type="submit" class="btn btn-primary btn-sm">Salurkan Sekarang</button>
              </div>
            </form>`
          : ""
      }
    </section>

    <!-- 4. Indikator KPI Utama -->
    <section class="section-block card">
      <h2 style="margin-bottom:10px;">Indikator Kinerja Budget</h2>
      <div class="grid-3">
        ${kpis
          .map(
            (k) => `
          <div class="compact-stat-box">
            <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
              <span class="compact-stat-label">${escapeHtml(k.label)}</span>
              <span class="${badgeClass(k.status_tone)}">${escapeHtml(k.status_label)}</span>
            </div>
            <div class="compact-stat-value">${escapeHtml(k.formatted_value)}</div>
            <div class="compact-stat-sub">${escapeHtml(k.explanation)}</div>
          </div>
        `
          )
          .join("")}
      </div>
    </section>

    <!-- 5. Rincian Mingguan -->
    <section class="section-block card">
      <h2 style="margin-bottom:10px;">Rincian per Minggu</h2>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Minggu</th>
              <th>Rentang Tanggal</th>
              <th class="num-col">Rencana Dasar</th>
              <th class="num-col">Terpakai</th>
              <th class="num-col">Selisih</th>
              <th>Konsistensi</th>
            </tr>
          </thead>
          <tbody>
            ${weekly
              .map(
                (w) => `
              <tr>
                <td><b>${escapeHtml(w.label)}</b></td>
                <td>${escapeHtml(w.date_range)}</td>
                <td class="num-col">${escapeHtml(w.planned_base_formatted)}</td>
                <td class="num-col">${escapeHtml(w.actual_expenses_formatted)}</td>
                <td class="num-col ${w.variance < 0 ? "text-neg" : "text-pos"}">${escapeHtml(w.variance_formatted)}</td>
                <td><span class="${badgeClass(w.status_tone)}">${escapeHtml(w.adherence_formatted)}</span></td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </section>
  `;

  renderCategoryAnalyticsDistribution(
    body.querySelector("#dash-cat-distribution-slot"),
    catRows,
    ca.total_spent_formatted,
    { onSelectCategory: openCatDrawer }
  );

  const rerenderTrend = () => {
    renderCategoryTrendChart(body.querySelector("#dash-cat-trend-slot"), {
      weeklyTrends: ca.weekly_trends || [],
      monthlyTrends: ca.monthly_trends || [],
      categories: catRows,
      mode: state.catTrendMode,
      selectedCategoryIds: state.catTrendFilterIds,
      onModeChange: (nextMode) => {
        state.catTrendMode = nextMode;
        rerenderTrend();
      },
      onToggleCategory: (catId) => {
        if (catId === null) {
          state.catTrendFilterIds = [];
        } else {
          const cur = new Set(state.catTrendFilterIds.map(Number));
          if (cur.has(Number(catId))) cur.delete(Number(catId));
          else cur.add(Number(catId));
          state.catTrendFilterIds = Array.from(cur);
        }
        rerenderTrend();
      },
    });
  };
  rerenderTrend();

  body.querySelectorAll("[data-analytics-cat-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cid = Number(btn.dataset.analyticsCatId);
      if (cid) openCatDrawer(cid);
    });
  });

  body.querySelector("#btn-close-period")?.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: `Tutup periode ${data.monthly_summary.month_label}?`,
      message: "Transaksi pada bulan yang tertutup tidak bisa diedit sebelum dibuka kembali.",
      okLabel: "Ya, Tutup Periode",
    });
    if (!ok) return;
    try {
      const res = await api.closePeriod(data.period.year, data.period.month, {
        confirmed: true,
        as_of_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  body.querySelector("#btn-reopen-period")?.addEventListener("click", async () => {
    try {
      const res = await api.reopenPeriod(data.period.year, data.period.month);
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  body.querySelector("#reward-disburse-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    try {
      const res = await api.disbursePeriod(data.period.year, data.period.month, {
        source_account_id: fd.get("source_account_id") ? Number(fd.get("source_account_id")) : null,
        savings_account_id: fd.get("savings_account_id") ? Number(fd.get("savings_account_id")) : null,
        reward_account_id: fd.get("reward_account_id") ? Number(fd.get("reward_account_id")) : null,
        disbursement_date: String(fd.get("disbursement_date") || ""),
        as_of_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}
