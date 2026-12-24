/* Menu 1: Dashboard Harian (Hero Ringkas, 4 Kartu Bulan Ini, Ringkasan Budget, Kategori Harian/Khusus, Dompet, & Analitik) */

import { api } from "../api.js";
import { openAccountMutationsDrawer } from "../components/accountMutationsDrawer.js";
import { openCategoryDetailDrawer } from "../components/categoryDrawer.js";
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
        <button type="button" class="tab-btn ${activeTab === "analytics" ? "is-active" : ""}" data-dtab="analytics" id="tab-dash-analytics">Analitik</button>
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
  const specialSum = data.special_budget_summary || {
    allocated_total: 0,
    allocated_total_formatted: "Rp0",
    spent_total: 0,
    spent_total_formatted: "Rp0",
    remaining_total: 0,
    remaining_total_formatted: "Rp0",
    category_count: 0,
  };

  const heroValueClass =
    hero.remaining_today < 0
      ? "color:#FCA5A5;"
      : hero.status_tone === "yellow"
        ? "color:#FDE68A;"
        : "";

  const effStartDay = ms.effective_start_date
    ? Number(String(ms.effective_start_date).split("-")[2] || 1)
    : 1;
  const heroContextLine = !data.period_exists
    ? `Atur target budget ${escapeHtml(ms.month_label)} agar jatah harian aktif.`
    : ms.effective_end_date_label
      ? `Periode aktif ${effStartDay} - ${escapeHtml(ms.effective_end_date_label)} (${ms.active_days_in_month} hari aktif).`
      : ms.effective_start_date_label
        ? `Periode efektif mulai ${escapeHtml(ms.effective_start_date_label)} (${ms.active_days_in_month} hari aktif).`
        : "";

  const projOutcomeText = proj.estimated_depletion_label
    ? `estimasi habis ${escapeHtml(proj.estimated_depletion_label)}`
    : `estimasi akhir bulan ${escapeHtml(proj.projected_end_balance_formatted || "Rp0")}`;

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

  const walletFilter = ["all", "liquid", "savings"].includes(state.walletFilter)
    ? state.walletFilter
    : "all";
  state.walletFilter = walletFilter;
  const allAccounts = ledger.accounts || [];
  const filteredAccounts = allAccounts.filter((acc) => {
    if (walletFilter === "liquid") return ["bank", "ewallet", "cash"].includes(acc.account_type);
    if (walletFilter === "savings") return acc.account_type === "savings";
    return true;
  });

  body.innerHTML = `
    <!-- 1. Hero Jatah Hari Ini -->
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

    <!-- 2. Empat Kartu Ringkasan Bulan Ini (Interaktif) -->
    <section class="section-block dash-summary-grid" aria-label="Ringkasan bulan ini">
      <button type="button" class="dash-summary-card" id="btn-dash-card-income">
        <span class="dash-summary-label">Pemasukan</span>
        <span class="dash-summary-value text-pos nowrap-val">${escapeHtml(ms.total_cash_inflow_formatted || "Rp0")}</span>
        <span class="dash-summary-sub">Lihat riwayat pemasukan</span>
      </button>
      <button type="button" class="dash-summary-card" id="btn-dash-card-expense">
        <span class="dash-summary-label">Pengeluaran</span>
        <span class="dash-summary-value nowrap-val">${escapeHtml(ms.total_cash_outflow_formatted || "Rp0")}</span>
        <span class="dash-summary-sub">Lihat riwayat pengeluaran</span>
      </button>
      <button type="button" class="dash-summary-card" id="btn-dash-card-special">
        <span class="dash-summary-label">Budget Khusus</span>
        <span class="dash-summary-value nowrap-val">${escapeHtml(specialSum.spent_total_formatted)}</span>
        <span class="dash-summary-sub">${specialSum.allocated_total > 0 ? `dari ${escapeHtml(specialSum.allocated_total_formatted)}` : "Fleksibel"} (${specialSum.category_count} kategori)</span>
      </button>
      <button type="button" class="dash-summary-card" id="btn-dash-card-wallets">
        <span class="dash-summary-label">Total Dompet</span>
        <span class="dash-summary-value nowrap-val">${escapeHtml(ledger.total_net_worth_formatted || "Rp0")}</span>
        <span class="dash-summary-sub">${ledger.active_account_count || 0} akun aktif</span>
      </button>
    </section>

    ${
      Array.isArray(data.recurring?.reminders) && data.recurring.reminders.length > 0
        ? `<section class="section-block recurring-reminder-strip" id="dash-recurring-reminders" aria-label="Pengingat transaksi rutin">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <div>
                <strong style="font-size:0.9rem;">Pengingat Transaksi Rutin (${data.recurring.reminders.length})</strong>
                <span class="text-muted" style="font-size:0.78rem;margin-left:6px;">Tagihan atau jadwal rutin yang mendekati atau melewati jatuh tempo.</span>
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

    <!-- 3. Ringkasan Budget + Proyeksi 1 Baris -->
    <section class="section-block card" id="dash-budget-summary-card">
      <div class="card-title-row">
        <div>
          <h2>Ringkasan Budget</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">
            ${ms.elapsed_days} dari ${ms.active_days_in_month} hari aktif (${escapeHtml(ms.time_elapsed_formatted)})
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
          <div class="compact-stat-label">Terpakai Harian</div>
          <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(ms.core_budget_expense_formatted)}</span></div>
          <div class="compact-stat-sub">${ms.active_transaction_count} transaksi | <span class="nowrap-val">Di luar jatah ${escapeHtml(ms.reward_expense_formatted)}</span></div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Sisa Budget Bulan Ini</div>
          <div class="compact-stat-value ${ms.remaining_budget < 0 ? "text-neg" : "text-pos"}"><span class="nowrap-val">${escapeHtml(ms.remaining_budget_formatted)}</span></div>
          <div class="compact-stat-sub"><span class="nowrap-val">Status: ${escapeHtml(ms.pacing_status_label)}</span></div>
        </div>
      </div>
      <p class="dash-proj-inline">
        <strong>Proyeksi:</strong> laju <span class="num">${escapeHtml(proj.burn_rate_daily_formatted || "Rp0/hari")}</span>, jatah aman <span class="num">${escapeHtml(proj.adaptive_daily_limit_formatted || "Rp0")}/hari</span>, ${projOutcomeText}.
      </p>
    </section>

    <!-- 4. Kategori Terpadu (Badge Harian / Khusus + Progres) -->
    <section class="section-block card" id="dashboard-categories-unified">
      <div class="card-title-row">
        <div>
          <h2>Kategori: Realisasi & Rencana (${sortedCategories.length})</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Ketuk baris kategori untuk melihat daftar transaksinya.</p>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <div class="cat-sort-group" role="group" aria-label="Urutkan kategori">
            <button type="button" class="tab-btn ${catSort === "spent" ? "is-active" : ""}" data-cat-sort="spent">Realisasi Terbesar</button>
            <button type="button" class="tab-btn ${catSort === "allocated" ? "is-active" : ""}" data-cat-sort="allocated">Alokasi</button>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-cat-adjust-slider">Atur Alokasi</button>
        </div>
      </div>

      ${
        visibleCategories.length
          ? `<div class="cat-unified-list">
              ${visibleCategories
                .map((c) => {
                  const isSpecial = c.budget_scope === "special";
                  const isFlexibleSpecial = isSpecial && Number(c.allocated_amount || 0) <= 0;
                  const pctBar = c.allocated_amount > 0 ? Math.min(100, c.used_pct) : (c.spent_amount > 0 ? 100 : 0);
                  const fillCls = c.is_over ? "is-over" : c.used_pct >= 85 ? "is-tight" : "";
                  const remCls = c.remaining_amount < 0 ? "text-neg" : "text-pos";
                  const clickableAttr = c.category_id ? `data-dash-cat-id="${c.category_id}"` : "";
                  const metaLeft = isFlexibleSpecial
                    ? "Budget Khusus (fleksibel)"
                    : isSpecial
                      ? `Budget Khusus (${Number(c.used_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% target)`
                      : `Porsi ${Number(c.pct_of_spending || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% belanja (${Number(c.used_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% target) | Jatah <span class="nowrap-val">${escapeHtml(c.daily_formatted)}/hari</span>`;
                  const allocRightText = isFlexibleSpecial ? "/ Fleksibel" : `/ ${escapeHtml(c.allocated_formatted)}`;
                  const metaRight = isFlexibleSpecial
                    ? `<span class="text-muted nowrap-val">Di luar jatah harian</span>`
                    : `<span class="${remCls} nowrap-val" style="font-weight:700;">Sisa ${escapeHtml(c.remaining_formatted)}</span>`;
                  return `
                    <button type="button" class="cat-unified-row ${c.category_id ? "is-clickable" : ""}" ${clickableAttr} ${c.category_id ? "" : "disabled"}>
                      <div class="cat-unified-top">
                        <div class="cat-unified-name-wrap">
                          <span class="cat-unified-name">${escapeHtml(c.category_name)}</span>
                          <span class="badge ${isSpecial ? "badge-amber" : "badge-teal"}">${isSpecial ? "Khusus" : "Harian"}</span>
                          <span class="cat-tx-count">${c.transaction_count}x</span>
                        </div>
                        <div class="cat-unified-amounts num nowrap-val">
                          <span>${escapeHtml(c.spent_formatted)}</span>
                          <span class="text-muted"> ${allocRightText}</span>
                        </div>
                      </div>
                      <div class="cat-thin-track" role="progressbar" aria-valuenow="${Math.round(pctBar)}" aria-valuemin="0" aria-valuemax="100">
                        <div class="cat-thin-fill ${fillCls}" style="width:${pctBar}%;"></div>
                      </div>
                      <div class="cat-unified-meta">
                        <span>${metaLeft}</span>
                        ${metaRight}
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
              <p>Atur alokasi kategori di menu Budget atau catat transaksi pertamamu lewat + Catat Cepat.</p>
            </div>`
      }
    </section>

    <!-- 5. Saldo Dompet & Rekening Interaktif -->
    <section class="section-block card" id="dashboard-wallets-card">
      <div class="card-title-row">
        <div>
          <h2>Saldo Dompet & Rekening</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Ketuk rekening mana saja untuk melihat Mutasi Rekening.</p>
        </div>
        <button type="button" class="btn btn-ghost btn-xs dash-card-link" id="btn-dash-qa-wallets">Kelola Dompet</button>
      </div>

      <div class="tabs-bar" role="group" aria-label="Filter saldo dompet" style="margin-bottom:12px;">
        <button type="button" class="tab-btn ${walletFilter === "all" ? "is-active" : ""}" data-dw-filter="all">Semua (${allAccounts.length})</button>
        <button type="button" class="tab-btn ${walletFilter === "liquid" ? "is-active" : ""}" data-dw-filter="liquid">Harian</button>
        <button type="button" class="tab-btn ${walletFilter === "savings" ? "is-active" : ""}" data-dw-filter="savings">Tabungan</button>
      </div>

      ${
        filteredAccounts.length
          ? `<div class="grid-3">
              ${filteredAccounts
                .map(
                  (acc) => `
                <button type="button" class="list-row dash-acc-btn wallet-card-interactive" data-dash-acc-mutasi="${acc.id}" style="padding:10px 12px;width:100%;text-align:left;">
                  <div class="list-row-main">
                    <div class="list-row-title">${escapeHtml(acc.name)}</div>
                    <div class="list-row-sub">${escapeHtml(acc.account_type_label)} | Lihat Mutasi</div>
                  </div>
                  <strong class="num nowrap-val">${escapeHtml(acc.current_balance_formatted)}</strong>
                </button>
              `
                )
                .join("")}
            </div>`
          : `<p class="text-muted" style="font-size:0.82rem;margin:0;">Tidak ada akun di filter ini. Ketuk <b>Kelola Dompet</b> untuk menambah akun.</p>`
      }
    </section>

    <!-- 6. Grafik Tren Harian & Ringkasan Mingguan -->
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

  body.querySelector("#btn-hero-planner")?.addEventListener("click", () => {
    app.navigate("budget", { budgetSubTab: "planner" });
  });
  body.querySelector("#btn-dash-card-income")?.addEventListener("click", () => {
    app.navigate("transactions", { txSubTab: "history", txKind: "income" });
  });
  body.querySelector("#btn-dash-card-expense")?.addEventListener("click", () => {
    app.navigate("transactions", { txSubTab: "history", txKind: "expense" });
  });
  body.querySelector("#btn-dash-card-special")?.addEventListener("click", () => {
    app.navigate("budget", { budgetSubTab: "planner" });
  });
  body.querySelector("#btn-dash-card-wallets")?.addEventListener("click", () => {
    app.navigate("wallets", { walletSubTab: "accounts" });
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
    <!-- 1. Analitik Kategori & Perbandingan Bulan Lalu (MoM) -->
    <section class="card" id="dash-category-analytics-card">
      <div class="card-title-row">
        <div>
          <h2>Analitik Kategori & Perbandingan Bulan Lalu (${escapeHtml(ca.month_label || data.monthly_summary.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">Ketuk potongan donat atau baris kategori untuk melihat daftar transaksinya.</p>
        </div>
        ${momBadge}
      </div>

      <div class="compact-stat-strip" style="margin-bottom:14px;">
        <div class="compact-stat-box">
          <div class="compact-stat-label">Belanja Harian Bulan Ini</div>
          <div class="compact-stat-value"><span class="nowrap-val">${escapeHtml(mom.current_total_formatted || ca.total_spent_formatted || "Rp0")}</span></div>
          <div class="compact-stat-sub">Bulan lalu (${escapeHtml(mom.prev_month_label || "-")}): <span class="nowrap-val">${escapeHtml(mom.prev_total_formatted || "Rp0")}</span></div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Selisih Antar Bulan (MoM)</div>
          <div class="compact-stat-value ${mom.has_prev_month_data ? (mom.direction === "up" ? "text-neg" : "text-pos") : ""}"><span class="nowrap-val">${escapeHtml(momDeltaText)}</span></div>
          <div class="compact-stat-sub">${mom.has_prev_month_data ? "Perbandingan total pengeluaran harian" : "Data bulan sebelumnya masih kosong"}</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Perubahan Terbesar</div>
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

    <!-- 3. Rincian Mingguan -->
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

    <!-- 4. Tutup Bulan -->
    <section class="section-block card" id="dash-close-period-card">
      <div class="card-title-row">
        <div>
          <h2>Tutup Bulan (${escapeHtml(data.monthly_summary.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">
            ${rw.period_closed ? "Periode ini sudah ditutup. Buka kembali jika perlu mengedit transaksi." : "Kunci transaksi bulan ini setelah semua pencatatan selesai."}
          </p>
        </div>
        <span class="badge ${rw.period_closed ? "badge-neutral" : "badge-green"}">${rw.period_closed ? "Tertutup" : "Terbuka"}</span>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        ${
          rw.can_close
            ? `<button type="button" class="btn btn-primary btn-sm" id="btn-close-period">Tutup Bulan</button>`
            : ""
        }
        ${
          rw.can_reopen
            ? `<button type="button" class="btn btn-subtle btn-sm" id="btn-reopen-period">Buka Kembali Bulan</button>`
            : ""
        }
        ${
          !rw.can_close && !rw.can_reopen
            ? `<span class="text-muted" style="font-size:0.8rem;">Tombol Tutup Bulan aktif setelah periode berakhir.</span>`
            : ""
        }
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
      title: `Tutup bulan ${data.monthly_summary.month_label}?`,
      message: "Transaksi pada bulan yang tertutup tidak bisa diedit sebelum dibuka kembali.",
      okLabel: "Ya, Tutup Bulan",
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
}
