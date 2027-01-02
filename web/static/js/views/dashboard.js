/* Menu 1: Ringkasan (Bento 3 Kolom, Perlu Dicek 1-Klik, & Analitik 4 Grafik Statistika) */

import { api } from "../api.js";
import {
  openAccountMutationsDrawer,
  openIncomeDrawer,
} from "../components/accountMutationsDrawer.js";
import { openCategoryDetailDrawer } from "../components/categoryDrawer.js";
import { openTransactionEditor } from "../components/editors.js";
import {
  renderCategoryBulletSection,
  renderDailyDisciplineStrip,
  renderDailyPatternChart,
  renderMoneyFlowBar,
  renderPeriodBurnUpChart,
  renderPeriodTrendsChart,
  renderWeekdayMedianChart,
} from "../charts.js";
import {
  applyPrivacyMask,
  badgeClass,
  escapeHtml,
  formatCompactAxis,
  formatRupiah,
  isPrivacyMode,
  showToast,
} from "../utils.js";

const SHORT_ID_MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
  "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
];

function compactRpLabel(val) {
  const num = Number(val) || 0;
  if (Math.abs(num) === 0) return "Rp0";
  return `Rp${formatCompactAxis(num)}`;
}

function formatShortIdDate(isoDate, fallbackLabel = "") {
  const iso = String(isoDate || "").trim();
  const isoMatch = iso.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (isoMatch) {
    const day = Number(isoMatch[3]);
    const monthIdx = Number(isoMatch[2]) - 1;
    if (monthIdx >= 0 && monthIdx < 12 && day > 0) {
      return `${day} ${SHORT_ID_MONTHS[monthIdx]}`;
    }
  }
  const fb = String(fallbackLabel || "").trim();
  const fbMatch = fb.match(/^(\d{1,2})\s+([A-Za-z]+)/);
  if (fbMatch) {
    return `${Number(fbMatch[1])} ${fbMatch[2].slice(0, 3)}`;
  }
  return fb;
}

function formatShortPeriodRange(ms) {
  if (!ms) return "";
  return ms.period_range_label || ms.month_label || "";
}

function findHighestSingleDay(dailySeries) {
  const elapsed = (Array.isArray(dailySeries) ? dailySeries : []).filter(
    (d) => !d.is_future && Number(d.daily_spent || 0) > 0
  );
  if (!elapsed.length) return null;
  return elapsed.reduce((best, cur) =>
    Number(cur.daily_spent || 0) > Number(best.daily_spent || 0) ? cur : best
  );
}

export async function renderDashboardView(container, app) {
  const { state } = app;
  const [data, recentTxRes] = await Promise.all([
    api.getDashboard({
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
    }),
    api.listTransactions({
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
      hide_auto_bank: "true",
    }),
  ]);

  const activeTab = state.dashboardTab === "analytics" ? "analytics" : "summary";
  state.dashboardTab = activeTab;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Ringkasan</h1>
        <p class="page-header-sub">${escapeHtml(data.reference_date_label || "")}</p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Tampilan Ringkasan">
        <button type="button" class="tab-btn ${activeTab === "summary" ? "is-active" : ""}" data-dtab="summary" id="tab-dash-summary" role="tab" aria-selected="${activeTab === "summary"}">Ringkasan</button>
        <button type="button" class="tab-btn ${activeTab === "analytics" ? "is-active" : ""}" data-dtab="analytics" id="tab-dash-analytics" role="tab" aria-selected="${activeTab === "analytics"}">Analitik</button>
      </div>
    </div>

    <div id="dash-body-slot"></div>
  `;

  const body = container.querySelector("#dash-body-slot");
  const analyticsState = { allPeriodsCache: null };
  const switchDashboardTab = (nextTab) => {
    const normalized = nextTab === "analytics" ? "analytics" : "summary";
    state.dashboardTab = normalized;
    container.querySelectorAll("[data-dtab]").forEach((b) => {
      const isAct = b.dataset.dtab === normalized;
      b.classList.toggle("is-active", isAct);
      b.setAttribute("aria-selected", isAct ? "true" : "false");
    });
    if (normalized === "analytics") {
      renderDashboardAnalyticsTab(body, data, container, app, analyticsState);
    } else {
      renderDashboardSummaryTab(body, data, recentTxRes, container, app, switchDashboardTab);
    }
  };

  container.querySelectorAll("[data-dtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.dtab === state.dashboardTab) return;
      switchDashboardTab(btn.dataset.dtab);
    });
  });

  switchDashboardTab(activeTab);
}

function renderDashboardSummaryTab(body, data, recentTxRes, rootContainer, app, switchDashboardTab) {
  const { state } = app;
  const hero = data.hero || {};
  const ms = data.monthly_summary || {};
  const ledger = data.ledger_summary || {};
  const specialSum = data.special_budget_summary || {};
  const pbs = data.period_balance_summary || {};
  const incomeBySource = Array.isArray(data.income_by_source) ? data.income_by_source : [];
  const periodIncomes = Array.isArray(data.period_incomes) ? data.period_incomes : [];
  const rich = data.rich_analytics || {};
  const dailyStats = rich.daily_stats || {};
  const dailySeries = rich.daily_series || [];
  const proj = rich.projection || {};
  const catMap = rich.category_map || {};
  const hints = Array.isArray(data.data_check_hints) ? data.data_check_hints.slice(0, 3) : [];
  const reminders = Array.isArray(data.recurring?.reminders) ? data.recurring.reminders : [];

  const validLenses = ["expense", "income", "daily", "non_daily"];
  let activeLens = validLenses.includes(state.dashboardLens) ? state.dashboardLens : "expense";
  state.dashboardLens = activeLens;

  const allAccounts = (ledger.accounts || []).filter((a) => a.is_active !== false);
  const miniWallets = allAccounts.slice(0, 4);

  const allowValStyle =
    Number(hero.remaining_today || 0) < 0 ? "color: var(--tone-red-text);" : "";

  const periodRangeText = formatShortPeriodRange(ms);
  const daysLeftText = !data.period_exists
    ? "Atur target periode agar batas harian aktif."
    : `${periodRangeText} | Sisa ${Number(pbs.remaining_days ?? ms.remaining_days ?? 0)} hari`;

  const utilPct = Math.max(0, Number(ms.budget_utilization_pct || 0));
  const utilBarPct = Math.min(100, utilPct);
  const utilFillCls = utilPct > 100 ? "is-over" : utilPct >= 85 ? "is-tight" : "";

  const pbsRemVal = Number(pbs.daily_budget_remaining ?? ms.remaining_budget ?? 0);
  const pbsIsOver = pbs.daily_budget_status === "over" || pbsRemVal < 0;
  const pbsDaysLeft = Number(pbs.remaining_days ?? ms.remaining_days ?? 0);
  let safeDayPillHtml = `<span class="badge badge-neutral">Belum Diatur</span>`;
  if (data.period_exists) {
    if (pbsDaysLeft <= 0) {
      safeDayPillHtml = `<span class="badge badge-neutral">Periode selesai</span>`;
    } else if (pbsIsOver) {
      safeDayPillHtml = `<span class="badge badge-red num nowrap-val">Aman Rp0/hari</span>`;
    } else {
      safeDayPillHtml = `<span class="badge badge-teal num nowrap-val">Aman ${escapeHtml(pbs.safe_daily_remaining_formatted || "Rp0")}/hari</span>`;
    }
  }
  const pbsRemLabel = pbsIsOver
    ? `Lewat ${formatRupiah(Math.abs(pbsRemVal))}`
    : `Sisa ${pbs.daily_budget_remaining_formatted || formatRupiah(pbsRemVal)}`;

  const totalWalletBalFormatted = pbs.total_wallet_balance_formatted || ledger.liquid_balance_formatted || "Rp0";
  const freeCashNum = Number(pbs.free_unallocated_cash ?? 0);
  const freeCashFormatted = pbs.free_unallocated_cash_formatted || formatRupiah(freeCashNum);

  const totalSpentFormatted = catMap.total_spent_formatted || ms.total_cash_outflow_formatted || "Rp0";
  const totalInflowNum = Number(ms.total_cash_inflow || 0);
  const totalOutflowNum = Number(catMap.total_spent ?? ms.total_cash_outflow ?? 0);
  const netCashNum = Number(pbs.net_cashflow ?? ms.net_cash_flow ?? totalInflowNum - totalOutflowNum);
  const netCashFormatted = pbs.net_cashflow_formatted || ms.net_cash_flow_formatted || "Rp0";
  const netCashStatus =
    pbs.net_cashflow_status || (netCashNum > 0 ? "surplus" : netCashNum < 0 ? "deficit" : "even");
  const expenseContextText =
    netCashStatus === "surplus"
      ? `Surplus ${netCashFormatted}`
      : netCashStatus === "deficit"
        ? `Defisit ${netCashFormatted}`
        : "Arus kas seimbang";

  const savedPct =
    totalInflowNum > 0 ? Math.max(0, Math.round((netCashNum / totalInflowNum) * 100)) : 0;
  const incomeContextText =
    totalInflowNum > 0 && netCashNum >= 0
      ? `Tersimpan ${savedPct}%`
      : totalInflowNum > 0
        ? `${periodIncomes.length} transaksi masuk`
        : "Belum ada pemasukan";

  const dailySpentFormatted = catMap.daily_spent_formatted || ms.core_budget_expense_formatted || "Rp0";
  const dailyUtilBadgeText = data.period_exists ? `${Math.round(utilPct)}%` : "Belum diatur";
  const dailyUtilBadgeCls = !data.period_exists
    ? "badge-neutral"
    : utilPct > 100
      ? "badge-red"
      : "badge-teal";
  const dailyLensSub =
    Number(dailyStats.median_daily || 0) > 0
      ? `Normal ${dailyStats.median_daily_formatted || "Rp0"}/hari`
      : "Belum ada belanja";

  const nonDailySpentNum = Number(catMap.non_daily_spent ?? specialSum.spent_total ?? 0);
  const nonDailySpentFormatted =
    catMap.non_daily_spent_formatted || specialSum.spent_total_formatted || formatRupiah(nonDailySpentNum);
  const nonDailyCats = Array.isArray(catMap.non_daily_categories) ? catMap.non_daily_categories : [];
  const nonDailyLimitNum =
    Number(specialSum.allocated_total || 0) ||
    nonDailyCats.reduce((acc, c) => acc + Number(c.allocated || 0), 0);

  let nonDailyBadgeText = "Fleksibel";
  let nonDailyBadgeCls = "badge-neutral";
  let nonDailySub = "Tanpa batas";
  let nonDailyRemLabel = "Tanpa batas";
  let nonDailyIsOver = false;
  let nonDailyBarPct = 0;
  let nonDailyFillCls = "is-nondaily";
  let nonDailyPctText = "Fleksibel";
  if (nonDailyLimitNum > 0) {
    const diff = nonDailyLimitNum - nonDailySpentNum;
    const rawPct = Math.max(0, (nonDailySpentNum / nonDailyLimitNum) * 100);
    nonDailyBarPct = Math.min(100, rawPct);
    nonDailyPctText = `${Math.round(rawPct)}%`;
    if (diff < 0) {
      nonDailyIsOver = true;
      nonDailyBadgeText = "Lewat";
      nonDailyBadgeCls = "badge-red";
      nonDailySub = `Lewat ${formatRupiah(Math.abs(diff))}`;
      nonDailyRemLabel = nonDailySub;
      nonDailyFillCls = "is-over";
    } else {
      nonDailyBadgeText = "Sisa";
      nonDailyBadgeCls = "badge-green";
      nonDailySub = `Sisa ${formatRupiah(diff)}`;
      nonDailyRemLabel = nonDailySub;
      nonDailyFillCls = rawPct >= 85 ? "is-tight" : "is-nondaily";
    }
  }

  const allRecentRaw = Array.isArray(recentTxRes?.items) ? recentTxRes.items : [];
  const periodClosed = Boolean(recentTxRes?.period_closed || data.reward?.period_closed);

  const isExpenseItem = (item) => {
    if (!item || item.entry_kind === "transfer") return false;
    if (item.entry_kind === "income" || item.direction_sign === "+") return false;
    return (
      item.entity_type === "transaction" ||
      item.entry_kind === "expense" ||
      item.entry_kind === "special" ||
      item.entry_kind === "reward"
    );
  };
  const isNonDailyItem = (item) =>
    Boolean(
      item.is_non_daily ||
        item.entry_kind === "special" ||
        item.category_budget_scope === "special" ||
        item.is_reward
    );

  const expenseItems = allRecentRaw.filter(isExpenseItem);
  const dailyExpenseItems = expenseItems.filter((it) => !isNonDailyItem(it));
  const nonDailyExpenseItems = expenseItems.filter(isNonDailyItem);

  const openCatDrawer = (catId) => {
    if (!catId) return;
    openCategoryDetailDrawer({
      categoryId: Number(catId),
      app,
      onMutated: () => app.refreshAll(),
    });
  };

  body.innerHTML = `
    <!-- Baris Atas: Asymmetric Bento 38:62 -->
    <section class="bento-top-grid" aria-label="Ringkasan utama periode ini">
      <!-- Kolom Kiri (38%): Jangkar Harian, Sisa Periode, dan Dompet Mini -->
      <article class="card bento-allowance-card">
        <div class="bento-allow-top">
          <span class="bento-card-kicker">Boleh Belanja Hari Ini</span>
          <span class="${badgeClass(hero.status_tone)}">${escapeHtml(hero.status_label || "Aman")}</span>
        </div>
        <div class="bento-allow-amount num nowrap-val" style="${allowValStyle}">${escapeHtml(hero.remaining_today_formatted || "Rp0")}</div>
        <p class="bento-allow-sub num">
          Jatah harian ${escapeHtml(hero.daily_base_formatted || "Rp0")} + Sisa kemarin ${escapeHtml(hero.usable_opening_formatted || "Rp0")}
        </p>
        <p class="bento-allow-meta">${escapeHtml(daysLeftText)}</p>

        <div class="bento-allow-actions">
          <button type="button" class="btn btn-subtle btn-sm" id="btn-bento-transfer">Transfer</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-hero-planner">Atur Budget</button>
        </div>

        <div class="bento-divider"></div>

        <div class="bento-period-bar">
          <div class="bento-subhead-row">
            <span class="bento-subhead">Sisa Belanja Periode Ini</span>
          </div>

          <div class="bento-period-scope-row">
            <div class="bento-period-scope-head">
              <span class="bento-scope-label">Harian</span>
              ${safeDayPillHtml}
            </div>
            <div class="bento-period-rem-row">
              <div class="bento-period-rem-val num nowrap-val ${pbsIsOver ? "text-neg" : "text-pos"}">${escapeHtml(pbsRemLabel)}</div>
              <span class="badge ${utilPct > 100 ? "badge-red" : "badge-teal"} num nowrap-val">${escapeHtml(ms.budget_utilization_formatted || "0%")}</span>
            </div>
            <div class="cat-thin-track" role="progressbar" aria-label="Pemakaian budget Harian" aria-valuenow="${Math.round(utilBarPct)}" aria-valuemin="0" aria-valuemax="100">
              <div class="cat-thin-fill ${utilFillCls}" style="width:${utilBarPct.toFixed(1)}%;"></div>
            </div>
            <div class="bento-period-bar-meta num">
              <span>Terpakai ${escapeHtml(pbs.daily_budget_spent_formatted || ms.core_budget_expense_formatted || "Rp0")}</span>
              <span class="text-muted">dari ${escapeHtml(pbs.daily_budget_total_formatted || ms.monthly_budget_formatted || "Rp0")}</span>
            </div>
          </div>

          <div class="bento-period-scope-row is-nondaily">
            <div class="bento-period-scope-head">
              <span class="bento-scope-label is-nondaily">Non-Harian</span>
              <span class="badge ${nonDailyLimitNum > 0 ? nonDailyBadgeCls : "badge-neutral"} num nowrap-val">${escapeHtml(nonDailyPctText)}</span>
            </div>
            <div class="bento-period-rem-row">
              <div class="bento-period-rem-val is-secondary num nowrap-val ${nonDailyLimitNum > 0 ? (nonDailyIsOver ? "text-neg" : "text-terracotta") : ""}">${escapeHtml(nonDailyRemLabel)}</div>
            </div>
            ${
              nonDailyLimitNum > 0
                ? `<div class="cat-thin-track" role="progressbar" aria-label="Pemakaian budget Non-Harian" aria-valuenow="${Math.round(nonDailyBarPct)}" aria-valuemin="0" aria-valuemax="100">
                    <div class="cat-thin-fill ${nonDailyFillCls}" style="width:${nonDailyBarPct.toFixed(1)}%;"></div>
                  </div>
                  <div class="bento-period-bar-meta num">
                    <span>Terpakai ${escapeHtml(nonDailySpentFormatted)}</span>
                    <span class="text-muted">dari ${escapeHtml(formatRupiah(nonDailyLimitNum))}</span>
                  </div>`
                : `<div class="bento-period-bar-meta num">
                    <span>Terpakai ${escapeHtml(nonDailySpentFormatted)} &middot; fleksibel</span>
                  </div>`
            }
          </div>
        </div>

        <div class="bento-divider"></div>

        <div class="card-title-row is-single-line" style="margin-bottom:6px;">
          <span class="bento-subhead">Dompet Mini</span>
          <button type="button" class="card-head-link" id="btn-dash-qa-wallets">Kelola Dompet</button>
        </div>
        <div class="bento-wallet-summary">
          <div class="bento-wallet-total-row">
            <span class="text-secondary">Total Saldo</span>
            <strong class="num nowrap-val">${escapeHtml(totalWalletBalFormatted)}</strong>
          </div>
          <div class="bento-free-cash-row">
            <div>
              <span class="bento-free-cash-label">Uang Bebas</span>
              <span class="bento-free-cash-hint">Saldo dikurangi sisa Harian &amp; Non-Harian</span>
            </div>
            <strong class="num nowrap-val ${freeCashNum < 0 ? "text-neg" : "text-pos"}">${escapeHtml(freeCashFormatted)}</strong>
          </div>
        </div>
        ${
          miniWallets.length
            ? `<div class="bento-mini-wallets">
                ${miniWallets
                  .map(
                    (acc) => `
                  <button type="button" class="bento-wallet-chip" data-dash-acc-mutasi="${acc.id}" title="Lihat mutasi ${escapeHtml(acc.name)}">
                    <span class="bento-wallet-name">${escapeHtml(acc.name)}</span>
                    <span class="bento-wallet-bal num nowrap-val">${escapeHtml(acc.current_balance_formatted)}</span>
                  </button>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:var(--fs-subhead);margin:4px 0 0;">Belum ada dompet aktif. Buka Kelola Dompet untuk menambah.</p>`
        }
      </article>

      <!-- Kolom Kanan (62%): 4 Kartu Lensa Interaktif + Panel Grafik Lebar -->
      <div class="bento-command-col">
        <div class="dash-summary-grid" role="group" aria-label="Pilih lensa ringkasan">
          <button type="button" class="bento-metric-card ${activeLens === "expense" ? "is-active is-highlight" : ""}" id="btn-dash-card-expense" data-dash-lens="expense" aria-pressed="${activeLens === "expense"}">
            <div class="bento-metric-head">
              <span class="bento-metric-label">Total Keluar</span>
            </div>
            <span class="bento-metric-val num nowrap-val">${escapeHtml(totalSpentFormatted)}</span>
            <span class="bento-metric-sub num">${escapeHtml(expenseContextText)}</span>
          </button>

          <button type="button" class="bento-metric-card ${activeLens === "income" ? "is-active is-highlight" : ""}" id="btn-dash-card-income" data-dash-lens="income" aria-pressed="${activeLens === "income"}">
            <div class="bento-metric-head">
              <span class="bento-metric-label">Pemasukan</span>
            </div>
            <span class="bento-metric-val num nowrap-val ${activeLens === "income" ? "" : "text-pos"}">${escapeHtml(ms.total_cash_inflow_formatted || "Rp0")}</span>
            <span class="bento-metric-sub num">${escapeHtml(incomeContextText)}</span>
          </button>

          <button type="button" class="bento-metric-card ${activeLens === "daily" ? "is-active is-highlight" : ""}" id="btn-dash-card-normal" data-dash-lens="daily" aria-pressed="${activeLens === "daily"}">
            <div class="bento-metric-head">
              <span class="bento-metric-label">Harian</span>
              <span class="badge ${dailyUtilBadgeCls} num nowrap-val">${escapeHtml(dailyUtilBadgeText)}</span>
            </div>
            <span class="bento-metric-val num nowrap-val">${escapeHtml(dailySpentFormatted)}</span>
            <span class="bento-metric-sub num">${escapeHtml(dailyLensSub)}</span>
          </button>

          <button type="button" class="bento-metric-card ${activeLens === "non_daily" ? "is-active is-highlight" : ""}" id="btn-dash-card-special" data-dash-lens="non_daily" aria-pressed="${activeLens === "non_daily"}">
            <div class="bento-metric-head">
              <span class="bento-metric-label">Non-Harian</span>
              <span class="badge ${nonDailyBadgeCls}">${escapeHtml(nonDailyBadgeText)}</span>
            </div>
            <span class="bento-metric-val num nowrap-val">${escapeHtml(nonDailySpentFormatted)}</span>
            <span class="bento-metric-sub num">${escapeHtml(nonDailySub)}</span>
          </button>
        </div>

        <article class="card bento-pace-card" id="dash-lens-chart-card"></article>
      </div>
    </section>

    <!-- Blok Kondisional: Pengingat Tagihan Rutin -->
    ${
      reminders.length > 0
        ? `<section class="section-block recurring-reminder-strip" id="dash-recurring-reminders" aria-label="Pengingat tagihan rutin">
            <div class="card-title-row is-single-line" style="margin-bottom:4px;">
              <h2>Pengingat Tagihan Rutin (${reminders.length})</h2>
              <button type="button" class="card-head-link" id="btn-dash-manage-recurring">Kelola Tagihan</button>
            </div>
            <p class="card-sub-note">Tagihan terjadwal yang mendekati atau melewati jatuh tempo.</p>
            <div class="list-stack">
              ${reminders
                .map((it) => {
                  const tpl = it.template;
                  const urgCls =
                    it.urgency === "overdue"
                      ? "badge-red"
                      : it.urgency === "due_today" || it.urgency === "due_soon"
                        ? "badge-terracotta"
                        : "badge-neutral";
                  return `
                <div class="recurring-reminder-item" data-dash-rec-item="${tpl.id}">
                  <div class="list-row-main">
                    <div class="list-row-title">
                      <span>${escapeHtml(tpl.name)}</span>
                      <span class="badge ${urgCls}">${escapeHtml(it.urgency_label)}</span>
                    </div>
                    <div class="list-row-sub">
                      ${escapeHtml(tpl.tx_type_label)} | Jatuh tempo ${escapeHtml(it.due_date_label)} | ${escapeHtml(tpl.account_name || "Tanpa Dompet")}
                    </div>
                  </div>
                  <div class="row-actions">
                    <strong class="tx-amount num ${tpl.tx_type === "pemasukan" ? "text-pos" : ""}">${escapeHtml(tpl.amount_formatted)}</strong>
                    <button type="button" class="btn btn-primary btn-xs" data-dash-rec-record="${tpl.id}">Catat Periode Ini</button>
                    <button type="button" class="btn btn-subtle btn-xs" data-dash-rec-skip="${tpl.id}">Lewati</button>
                  </div>
                </div>
              `;
                })
                .join("")}
            </div>
          </section>`
        : ""
    }

    <!-- Blok Kondisional: Perlu Dicek (maksimal 3 kartu aksi 1-klik) -->
    ${
      hints.length > 0
        ? `<section class="section-block" id="dash-data-checks" aria-label="Perlu Dicek">
            <div class="section-head-compact">
              <h2>Perlu Dicek (${hints.length})</h2>
              <span class="text-muted" style="font-size:var(--fs-subhead);">Aksi singkat supaya laporan periode ini tetap bersih.</span>
            </div>
            <div class="check-hints-grid">
              ${hints
                .map(
                  (h, idx) => `
                <article class="check-hint-card" data-check-code="${escapeHtml(h.code || "")}" data-check-key="${escapeHtml(h.hint_key || "")}">
                  <div class="check-hint-body">
                    <div class="check-hint-title">${escapeHtml(h.title || "Perlu Dicek")}</div>
                    <p class="check-hint-msg">${escapeHtml(h.message || "")}</p>
                  </div>
                  <div class="check-hint-actions">
                    <button type="button" class="btn btn-subtle btn-xs" data-check-idx="${idx}">${escapeHtml(h.action_label || "Cek Sekarang")}</button>
                    ${h.hint_key ? `<button type="button" class="btn btn-ghost btn-xs" data-check-dismiss="${idx}">Sudah Benar</button>` : ""}
                  </div>
                </article>
              `
                )
                .join("")}
            </div>
          </section>`
        : ""
    }

    <!-- Baris Bawah: Rincian & Daftar Transaksi Sesuai Lensa Aktif -->
    <section class="section-block bento-bottom-grid">
      <article class="card" id="dashboard-categories-unified"></article>
      <article class="card" id="dashboard-recent-tx-card"></article>
    </section>
  `;

  const chartCardEl = body.querySelector("#dash-lens-chart-card");
  const bottomLeftEl = body.querySelector("#dashboard-categories-unified");
  const bottomRightEl = body.querySelector("#dashboard-recent-tx-card");
  const elapsedDaysVal = Number(dailyStats.elapsed_days ?? ms.elapsed_days ?? 0);

  function renderTransactionListMarkup(items, emptyTitle, emptyMsg) {
    const sliced = items.slice(0, 8);
    if (!sliced.length) {
      return `
        <div class="empty-state" style="padding:20px 14px;">
          <h3>${escapeHtml(emptyTitle)}</h3>
          <p style="margin-bottom:0;">${escapeHtml(emptyMsg)}</p>
        </div>
      `;
    }
    return `
      <div class="flat-list">
        ${sliced
          .map((item, idx) => {
            const titleText = item.description || item.category_name || "Transaksi";
            const nonDaily = isNonDailyItem(item);
            const shortDate = formatShortIdDate(item.entry_date || item.date, item.date_label || "");
            const canOpenEdit =
              !periodClosed &&
              !item.is_deleted &&
              item.entity_type === "transaction" &&
              !item.split_bill_id &&
              item.editable !== false;
            return `
              <button type="button" class="recent-tx-row" data-lens-tx-idx="${idx}" ${canOpenEdit ? 'data-can-edit="1"' : ""}>
                <div class="list-row-main">
                  <div class="list-row-title">
                    <span>${escapeHtml(titleText)}</span>
                    ${nonDaily ? '<span class="badge badge-terracotta">Non-Harian</span>' : ""}
                  </div>
                  <div class="list-row-sub">
                    ${escapeHtml(shortDate)}${item.category_name ? ` &middot; ${escapeHtml(item.category_name)}` : ""}${item.account_name ? ` &middot; ${escapeHtml(item.account_name)}` : ""}
                  </div>
                </div>
                <span class="tx-amount num nowrap-val">${escapeHtml(item.amount_formatted || "Rp0")}</span>
              </button>
            `;
          })
          .join("")}
      </div>
    `;
  }

  function wireTxRows(items, fallbackKind) {
    bottomRightEl.querySelectorAll("[data-lens-tx-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = items[Number(btn.dataset.lensTxIdx)];
        if (!item) return;
        if (btn.dataset.canEdit === "1") {
          openTransactionEditor(item, {
            state,
            onSaved: () => app.refreshAll(),
          });
        } else {
          app.navigate("transactions", { txSubTab: "history", txKind: fallbackKind });
        }
      });
    });
  }

  function renderLensPanels(lens) {
    activeLens = validLenses.includes(lens) ? lens : "expense";
    state.dashboardLens = activeLens;

    body.querySelectorAll("[data-dash-lens]").forEach((btn) => {
      const isActive = btn.dataset.dashLens === activeLens;
      btn.classList.toggle("is-active", isActive);
      btn.classList.toggle("is-highlight", isActive);
      btn.setAttribute("aria-pressed", isActive ? "true" : "false");
      if (btn.dataset.dashLens === "income") {
        const valSpan = btn.querySelector(".bento-metric-val");
        if (valSpan) valSpan.classList.toggle("text-pos", !isActive);
      }
    });

    if (activeLens === "income") {
      const maxBarBase = Math.max(1, totalInflowNum, totalOutflowNum);
      const inBarW = Math.min(100, (totalInflowNum / maxBarBase) * 100);
      const outBarW = Math.min(100, (totalOutflowNum / maxBarBase) * 100);
      const maxSourceAmt = Math.max(
        1,
        ...incomeBySource.map((s) => Number(s.total || 0))
      );

      chartCardEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Sumber Pemasukan</h2>
          <button type="button" class="btn btn-primary btn-xs" id="btn-lens-add-income">+ Pemasukan</button>
        </div>
        <p class="card-sub-note">Sebaran uang masuk periode ini dibanding total keluar.</p>
        <div class="lens-compare-strip">
          <div class="lens-compare-item">
            <div class="lens-compare-head num">
              <span>Total Masuk</span>
              <strong class="text-pos">${escapeHtml(ms.total_cash_inflow_formatted || "Rp0")}</strong>
            </div>
            <div class="cat-thin-track"><div class="cat-thin-fill" style="width:${inBarW.toFixed(1)}%;"></div></div>
          </div>
          <div class="lens-compare-item">
            <div class="lens-compare-head num">
              <span>Total Keluar</span>
              <strong>${escapeHtml(totalSpentFormatted)}</strong>
            </div>
            <div class="cat-thin-track"><div class="cat-thin-fill is-nondaily" style="width:${outBarW.toFixed(1)}%;"></div></div>
          </div>
          <div class="lens-compare-net num">
            <span class="text-secondary">${netCashStatus === "deficit" ? "Defisit" : netCashStatus === "surplus" ? "Surplus" : "Selisih"}</span>
            <strong class="${netCashStatus === "deficit" ? "text-neg" : "text-pos"}">${escapeHtml(netCashFormatted)}</strong>
          </div>
        </div>
        ${
          incomeBySource.length
            ? `<div class="lens-bar-list">
                ${incomeBySource
                  .map((src) => {
                    const widthPct = Math.min(100, (Number(src.total || 0) / maxSourceAmt) * 100);
                    return `
                      <div class="lens-bar-row">
                        <div class="lens-bar-head">
                          <span class="bullet-name-wrap"><span class="bullet-name-text">${escapeHtml(src.source)}</span> <span class="bullet-count num">${Number(src.count || 0)}x</span></span>
                          <span class="bullet-val num"><strong>${escapeHtml(src.total_formatted)}</strong> <span class="text-muted">(${Number(src.pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span></span>
                        </div>
                        <div class="bullet-track">
                          <div class="bullet-fill is-daily" style="width:${widthPct.toFixed(1)}%;"></div>
                        </div>
                      </div>
                    `;
                  })
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px 14px;">
                <h3>Belum ada pemasukan periode ini</h3>
                <p style="margin-bottom:0;">Klik tombol + Pemasukan untuk mencatat gaji, bonus, atau sumber uang masuk lainnya.</p>
              </div>`
        }
      `;
      chartCardEl.querySelector("#btn-lens-add-income")?.addEventListener("click", () => {
        openIncomeDrawer({
          accounts: allAccounts,
          state,
          onSaved: () => app.refreshAll(),
        });
      });

      bottomLeftEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Rincian Sumber Pemasukan</h2>
        </div>
        <p class="card-sub-note">Ringkasan pemasukan per sumber diurutkan dari terbesar.</p>
        ${
          incomeBySource.length
            ? `<div class="flat-list">
                ${incomeBySource
                  .map(
                    (src) => `
                  <div class="recent-tx-row is-static">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(src.source)}</span>
                        <span class="badge badge-neutral num">${Number(src.count || 0)}x</span>
                      </div>
                      <div class="list-row-sub num">${Number(src.pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% dari total pemasukan</div>
                    </div>
                    <strong class="tx-amount num text-pos nowrap-val">+${escapeHtml(src.total_formatted)}</strong>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px 14px;">
                <h3>Belum ada rincian sumber</h3>
                <p style="margin-bottom:0;">Rincian tiap sumber akan muncul setelah pemasukan dicatat.</p>
              </div>`
        }
      `;

      bottomRightEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Pemasukan Periode Ini</h2>
          <button type="button" class="card-head-link" id="btn-dash-see-all-tx" title="Buka halaman penuh">Lihat semua &rarr;</button>
        </div>
        <p class="card-sub-note">Daftar uang masuk terbaru pada periode aktif.</p>
        ${
          periodIncomes.length
            ? `<div class="flat-list">
                ${periodIncomes
                  .map((inc, idx) => {
                    const incDate = formatShortIdDate(inc.entry_date || inc.date, inc.date_label || "");
                    return `
                  <button type="button" class="recent-tx-row" data-lens-income-idx="${idx}">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(inc.source || "Pemasukan")}</span>
                      </div>
                      <div class="list-row-sub">
                        ${escapeHtml(incDate)}${inc.account_name ? ` &middot; ${escapeHtml(inc.account_name)}` : ""}${inc.notes ? ` &middot; ${escapeHtml(inc.notes)}` : ""}
                      </div>
                    </div>
                    <span class="tx-amount num text-pos nowrap-val">+${escapeHtml(inc.amount_formatted || "Rp0")}</span>
                  </button>
                `;
                  })
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px 14px;">
                <h3>Belum ada pemasukan</h3>
                <p style="margin-bottom:0;">Gunakan tombol + Pemasukan untuk mulai mencatat uang masuk.</p>
              </div>`
        }
      `;
      bottomRightEl.querySelector("#btn-dash-see-all-tx")?.addEventListener("click", () => {
        app.navigate("transactions", { txSubTab: "history", txKind: "income" });
      });
      bottomRightEl.querySelectorAll("[data-lens-income-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const inc = periodIncomes[Number(btn.dataset.lensIncomeIdx)];
          if (!inc) return;
          if (!periodClosed) {
            openIncomeDrawer({
              accounts: allAccounts,
              income: inc,
              state,
              onSaved: () => app.refreshAll(),
            });
          } else {
            app.navigate("transactions", { txSubTab: "history", txKind: "income" });
          }
        });
      });
    } else if (activeLens === "daily") {
      chartCardEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Pola Belanja Harian</h2>
          <button type="button" class="card-head-link" id="btn-dash-open-analytics">Analitik &rarr;</button>
        </div>
        <p class="card-sub-note">Garis arah kebiasaan, batas belanja normal, dan penanda hari lonjakan.</p>
        <div id="dash-daily-pattern-slot"></div>
      `;
      renderDailyPatternChart(
        chartCardEl.querySelector("#dash-daily-pattern-slot"),
        dailySeries,
        dailyStats
      );
      chartCardEl.querySelector("#btn-dash-open-analytics")?.addEventListener("click", () => {
        switchDashboardTab("analytics");
        window.scrollTo({ top: 0, behavior: "instant" });
      });

      bottomLeftEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Kategori Harian</h2>
          <button type="button" class="card-head-link" id="btn-cat-adjust-planner">Atur Budget</button>
        </div>
        <p class="card-sub-note">Progres kategori Harian terhadap rencana. Ketuk untuk lihat transaksinya.</p>
        <div id="dash-cat-bullet-slot"></div>
      `;
      renderCategoryBulletSection(
        bottomLeftEl.querySelector("#dash-cat-bullet-slot"),
        catMap,
        [],
        {
          onSelectCategory: openCatDrawer,
          showTopTransactions: false,
          scopeFilter: "daily",
          elapsedDays: elapsedDaysVal,
        }
      );
      bottomLeftEl.querySelector("#btn-cat-adjust-planner")?.addEventListener("click", () => {
        app.navigate("budget", { budgetSubTab: "planner" });
      });

      bottomRightEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Belanja Harian Terbaru</h2>
          <button type="button" class="card-head-link" id="btn-dash-see-all-tx" title="Buka halaman penuh">Lihat semua &rarr;</button>
        </div>
        <p class="card-sub-note">8 belanja Harian terbaru periode ini.</p>
        ${renderTransactionListMarkup(
          dailyExpenseItems,
          "Belum ada belanja Harian",
          "Tekan tombol + Catat untuk mencatat belanja harian pertamamu."
        )}
      `;
      bottomRightEl.querySelector("#btn-dash-see-all-tx")?.addEventListener("click", () => {
        app.navigate("transactions", { txSubTab: "history", txKind: "expense" });
      });
      wireTxRows(dailyExpenseItems.slice(0, 8), "expense");
    } else if (activeLens === "non_daily") {
      const maxFlexNd = Math.max(
        1,
        ...nonDailyCats.filter((c) => Number(c.allocated || 0) <= 0).map((c) => Number(c.spent || 0))
      );
      chartCardEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Progres Non-Harian</h2>
          <button type="button" class="card-head-link" id="btn-lens-adjust-nondaily">Atur Budget</button>
        </div>
        <p class="card-sub-note">Target dibanding pemakaian per kategori Non-Harian.</p>
        <div class="lens-free-cash-strip">
          <span>Uang Bebas tersedia</span>
          <strong class="num nowrap-val ${freeCashNum < 0 ? "text-neg" : "text-pos"}">${escapeHtml(freeCashFormatted)}</strong>
        </div>
        ${
          nonDailyCats.length
            ? `<div class="bullet-list">
                ${nonDailyCats
                  .map((c) => {
                    const spent = Number(c.spent || 0);
                    const alloc = Number(c.allocated || 0);
                    const txCount = Number(c.tx_count || 0);
                    const rawPct = alloc > 0 ? (spent / alloc) * 100 : 0;
                    const fillW =
                      alloc > 0
                        ? Math.min(100, Math.max(0, rawPct))
                        : spent > 0
                          ? Math.min(100, (spent / maxFlexNd) * 100)
                          : 0;
                    const isOver = alloc > 0 && spent > alloc;
                    const isTight = alloc > 0 && !isOver && rawPct >= 85;
                    const fillCls = isOver ? "is-over" : isTight ? "is-tight" : "is-nondaily";
                    let statusHtml = `<span>Tanpa batas</span>`;
                    if (alloc > 0) {
                      const diff = Math.abs(alloc - spent);
                      const diffText = isOver
                        ? `<span class="text-neg">Lewat ${escapeHtml(compactRpLabel(diff))}</span>`
                        : `Sisa ${escapeHtml(compactRpLabel(diff))}`;
                      statusHtml = `<span class="num">${Math.round(rawPct)}% &middot; ${diffText}</span>`;
                    }
                    return `
                      <button type="button" class="bullet-row is-clickable" data-lens-nd-cat="${c.category_id || ""}">
                        <div class="bullet-row-head">
                          <span class="bullet-name-wrap">
                            <span class="bullet-name-text">${escapeHtml(c.category_name)}</span>
                            <span class="bullet-count num">${txCount}x</span>
                          </span>
                          <span class="bullet-val num">
                            <strong>${escapeHtml(c.spent_formatted || "Rp0")}</strong>${alloc > 0 ? ` <span class="text-muted">/ ${escapeHtml(compactRpLabel(alloc))}</span>` : ""}
                          </span>
                        </div>
                        <div class="bullet-track">
                          <div class="bullet-fill ${fillCls}" style="width:${fillW.toFixed(1)}%;"></div>
                        </div>
                        <div class="bullet-meta-row">
                          ${statusHtml}
                        </div>
                      </button>
                    `;
                  })
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px 14px;">
                <h3>Belum ada kategori Non-Harian</h3>
                <p style="margin-bottom:0;">Ubah tipe kategori di Pengaturan atau Atur Budget untuk memantau pengeluaran Non-Harian.</p>
              </div>`
        }
      `;
      chartCardEl.querySelector("#btn-lens-adjust-nondaily")?.addEventListener("click", () => {
        app.navigate("budget", { budgetSubTab: "planner" });
      });
      chartCardEl.querySelectorAll("[data-lens-nd-cat]").forEach((btn) => {
        btn.addEventListener("click", () => openCatDrawer(Number(btn.dataset.lensNdCat)));
      });

      bottomLeftEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Kategori Non-Harian</h2>
          <button type="button" class="card-head-link" id="btn-cat-adjust-planner">Atur Budget</button>
        </div>
        <p class="card-sub-note">Ketuk kategori untuk melihat rincian transaksinya.</p>
        <div id="dash-cat-bullet-slot"></div>
      `;
      renderCategoryBulletSection(
        bottomLeftEl.querySelector("#dash-cat-bullet-slot"),
        catMap,
        [],
        {
          onSelectCategory: openCatDrawer,
          showTopTransactions: false,
          scopeFilter: "non_daily",
          elapsedDays: elapsedDaysVal,
        }
      );
      bottomLeftEl.querySelector("#btn-cat-adjust-planner")?.addEventListener("click", () => {
        app.navigate("budget", { budgetSubTab: "planner" });
      });

      bottomRightEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Transaksi Non-Harian</h2>
          <button type="button" class="card-head-link" id="btn-dash-see-all-tx" title="Buka halaman penuh">Lihat semua &rarr;</button>
        </div>
        <p class="card-sub-note">Daftar pengeluaran Non-Harian periode ini.</p>
        ${renderTransactionListMarkup(
          nonDailyExpenseItems,
          "Belum ada transaksi Non-Harian",
          "Pengeluaran di kategori Non-Harian atau yang ditandai di luar jatah hari ini akan tampil di sini."
        )}
      `;
      bottomRightEl.querySelector("#btn-dash-see-all-tx")?.addEventListener("click", () => {
        app.navigate("transactions", { txSubTab: "history", txKind: "non_daily" });
      });
      wireTxRows(nonDailyExpenseItems.slice(0, 8), "non_daily");
    } else {
      chartCardEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Laju Belanja Periode Ini</h2>
          <button type="button" class="card-head-link" id="btn-dash-open-analytics">Analitik &rarr;</button>
        </div>
        <p class="card-sub-note">Bandingkan belanja Harian dengan garis rencana ideal.</p>
        <div id="dash-burnup-compact-slot"></div>
        ${proj.projection_message ? `<p class="chart-note">${escapeHtml(proj.projection_message)}</p>` : ""}
      `;
      renderPeriodBurnUpChart(
        chartCardEl.querySelector("#dash-burnup-compact-slot"),
        dailySeries,
        proj,
        { periodExists: Boolean(data.period_exists), compact: false, totalBudget: Number(ms.monthly_budget || 0) }
      );
      chartCardEl.querySelector("#btn-dash-open-analytics")?.addEventListener("click", () => {
        switchDashboardTab("analytics");
        window.scrollTo({ top: 0, behavior: "instant" });
      });

      bottomLeftEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Terpakai vs Rencana</h2>
          <button type="button" class="card-head-link" id="btn-cat-adjust-planner">Atur Budget</button>
        </div>
        <p class="card-sub-note">Dipisah langsung antara Harian dan Non-Harian. Ketuk kategori untuk lihat transaksinya.</p>
        <div id="dash-cat-bullet-slot"></div>
      `;
      renderCategoryBulletSection(
        bottomLeftEl.querySelector("#dash-cat-bullet-slot"),
        catMap,
        [],
        {
          onSelectCategory: openCatDrawer,
          showTopTransactions: false,
          scopeFilter: "all",
          elapsedDays: elapsedDaysVal,
          showSummaryNote: true,
        }
      );
      bottomLeftEl.querySelector("#btn-cat-adjust-planner")?.addEventListener("click", () => {
        app.navigate("budget", { budgetSubTab: "planner" });
      });

      bottomRightEl.innerHTML = `
        <div class="card-title-row is-single-line">
          <h2>Pengeluaran Terakhir</h2>
          <button type="button" class="card-head-link" id="btn-dash-see-all-tx" title="Buka halaman penuh">Lihat semua &rarr;</button>
        </div>
        <p class="card-sub-note">8 pengeluaran terbaru periode ini tanpa bunga/biaya otomatis.</p>
        ${renderTransactionListMarkup(
          expenseItems,
          "Belum ada pengeluaran",
          "Tekan tombol + Catat untuk mencatat transaksi pertamamu."
        )}
      `;
      bottomRightEl.querySelector("#btn-dash-see-all-tx")?.addEventListener("click", () => {
        app.navigate("transactions", { txSubTab: "history", txKind: "expense" });
      });
      wireTxRows(expenseItems.slice(0, 8), "expense");
    }

    if (isPrivacyMode()) {
      applyPrivacyMask(body);
    }
  }

  // Wire primary anchor actions
  body.querySelector("#btn-bento-transfer")?.addEventListener("click", () => app.openQuickAdd({ initialTab: "transfer" }));
  body.querySelector("#btn-hero-planner")?.addEventListener("click", () => app.navigate("budget", { budgetSubTab: "planner" }));
  body.querySelector("#btn-dash-qa-wallets")?.addEventListener("click", () => app.navigate("wallets", { walletSubTab: "accounts" }));

  // Wire interactive in-place lens cards
  body.querySelectorAll("[data-dash-lens]").forEach((btn) => {
    btn.addEventListener("click", () => {
      renderLensPanels(btn.dataset.dashLens);
    });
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

  // Wire Perlu Dicek 1-klik
  body.querySelectorAll("[data-check-idx]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const h = hints[Number(btn.dataset.checkIdx)];
      if (!h) return;
      if (h.action_type === "mark_non_daily" && h.transaction_id) {
        btn.disabled = true;
        try {
          const res = await api.markTransactionNonDaily(Number(h.transaction_id));
          showToast(res.message || "Transaksi dipindahkan ke Non-Harian.", { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message || "Gagal memperbarui transaksi.", { type: "error" });
          btn.disabled = false;
        }
        return;
      }
      if (h.action_type === "filter_category") {
        app.navigate("transactions", {
          txSubTab: "history",
          txFilters: {
            kind: "all",
            category_id: h.category_id ? String(h.category_id) : "",
            account_id: "",
            search: "",
            date_from: "",
            date_to: "",
            scope: "period",
          },
        });
        return;
      }
      if (h.action_type === "review_duplicate") {
        app.navigate("transactions", {
          txSubTab: "history",
          txFilters: {
            kind: "expense",
            category_id: "",
            account_id: "",
            search: "",
            date_from: h.date || "",
            date_to: h.date || "",
            scope: "period",
          },
        });
        return;
      }
      if (h.action_type === "open_reconcile") {
        app.navigate("wallets", {
          walletSubTab: "reconcile",
          reconcileAccountId: h.account_id ? Number(h.account_id) : null,
        });
      }
    });
  });

  body.querySelectorAll("[data-check-dismiss]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const h = hints[Number(btn.dataset.checkDismiss)];
      if (!h || !h.hint_key) return;
      btn.disabled = true;
      try {
        await api.dismissDataCheckHint(h.hint_key);
        showToast("Peringatan ditandai sudah benar.", { type: "success" });
        if (Array.isArray(data.data_check_hints)) {
          data.data_check_hints = data.data_check_hints.filter((item) => item.hint_key !== h.hint_key);
        }
        const card = btn.closest(".check-hint-card");
        card?.remove();
        const section = body.querySelector("#dash-data-checks");
        if (section) {
          const remaining = section.querySelectorAll(".check-hint-card").length;
          if (remaining === 0) {
            section.remove();
          } else {
            const heading = section.querySelector("h2");
            if (heading) heading.textContent = `Perlu Dicek (${remaining})`;
          }
        }
      } catch (err) {
        showToast(err.message || "Gagal menyimpan konfirmasi.", { type: "error" });
        btn.disabled = false;
      }
    });
  });

  renderLensPanels(activeLens);
}

function renderDashboardAnalyticsTab(body, data, rootContainer, app, analyticsState = {}) {
  const { state } = app;
  let scope = state.analyticsScope === "all" ? "all" : "period";
  state.analyticsScope = scope;

  const renderScopeBar = (metaText = "") => `
    <div class="analytics-scope-bar">
      <div class="tabs-bar" role="group" aria-label="Cakupan analitik">
        <button type="button" class="tab-btn ${scope === "period" ? "is-active" : ""}" data-an-scope="period" aria-pressed="${scope === "period"}">Periode Ini</button>
        <button type="button" class="tab-btn ${scope === "all" ? "is-active" : ""}" data-an-scope="all" aria-pressed="${scope === "all"}">Semua Periode</button>
      </div>
      ${metaText ? `<span class="analytics-scope-meta">${escapeHtml(metaText)}</span>` : ""}
    </div>
  `;

  const bindScopeSwitch = () => {
    body.querySelectorAll("[data-an-scope]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextScope = btn.dataset.anScope === "all" ? "all" : "period";
        if (nextScope === scope) return;
        scope = nextScope;
        state.analyticsScope = nextScope;
        renderCurrentScope();
      });
    });
  };

  const renderPeriodScope = () => {
    const ms = data.monthly_summary || {};
    const rich = data.rich_analytics || {};
    const dailyStats = rich.daily_stats || {};
    const dailySeries = rich.daily_series || [];
    const proj = rich.projection || {};
    const catMap = rich.category_map || {};
    const topTransactions = rich.top_transactions || [];
    const weekdayPattern = rich.weekday_pattern || [];
    const weekdaySummary = rich.weekday_summary || "";
    const periodTrends = rich.period_trends || [];
    const savedSummary = rich.current_period_saved_summary || "";
    const moneyFlow = rich.money_flow || null;
    const discipline = rich.discipline || null;
    const behavior = {
      scope_split: rich.scope_split || {},
      top_mover: rich.top_mover || null,
    };

    const dailyPct = Number(catMap.daily_pct || 0);
    const nonDailyPct = Number(catMap.non_daily_pct || 0);

    const highestWeekday = weekdayPattern.find((w) => w.is_highest) || null;
    const highestSingle = findHighestSingleDay(dailySeries);
    const topDayVal = highestWeekday
      ? highestWeekday.weekday_label
      : highestSingle
        ? highestSingle.day_label
        : "Belum ada";
    const topDaySub = highestWeekday
      ? `Normal ${highestWeekday.median_spent_formatted}/hari`
      : highestSingle
        ? `${highestSingle.daily_spent_formatted || ""}`
        : "Butuh lebih banyak catatan";

    const projVal = proj.has_enough_data
      ? proj.projected_end_daily_formatted || "Rp0"
      : "Belum cukup data";
    const projSub = proj.has_enough_data
      ? proj.status === "lewat"
        ? `Lewat ${proj.projected_variance_formatted || "Rp0"}`
        : `Sisa ${proj.projected_variance_formatted || "Rp0"}`
      : "Minimal 4 hari berjalan";

    const safeDayVal =
      proj.safe_daily_remaining !== null && proj.safe_daily_remaining !== undefined
        ? `${proj.safe_daily_remaining_formatted}/hari`
        : `${Number(proj.remaining_days ?? ms.remaining_days ?? 0)} hari tersisa`;
    const safeDaySub = `${Number(proj.remaining_days ?? ms.remaining_days ?? 0)} hari tersisa di periode ini`;

    const openCatDrawer = (catId) => {
      if (!catId) return;
      openCategoryDetailDrawer({
        categoryId: Number(catId),
        app,
        scope: "period",
        onMutated: () => app.refreshAll(),
      });
    };

    body.innerHTML = `
      ${renderScopeBar(formatShortPeriodRange(ms))}

      <!-- Strip Ringkasan Atas: Total Keluar + Proporsi Harian/Non-Harian + 4 Insight Cepat + Aliran Uang -->
      <section class="section-block card analytics-summary-card" aria-label="Ringkasan analitik periode ini">
        <div class="analytics-total-head">
          <div>
            <span class="bento-card-kicker">Total Keluar ${escapeHtml(ms.month_label || "")}</span>
            <div class="analytics-total-val num nowrap-val">${escapeHtml(catMap.total_spent_formatted || "Rp0")}</div>
          </div>
          <div class="analytics-prop-legend num">
            <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily)"></i>Harian ${escapeHtml(catMap.daily_spent_formatted || "Rp0")} (${dailyPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
            <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-terracotta)"></i>Non-Harian ${escapeHtml(catMap.non_daily_spent_formatted || "Rp0")} (${nonDailyPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
          </div>
        </div>

        <div class="proportion-bar" role="img" aria-label="Proporsi belanja Harian ${dailyPct}% dan Non-Harian ${nonDailyPct}%">
          ${dailyPct > 0 ? `<div class="proportion-seg" style="width:${dailyPct}%;background:var(--chart-daily);"></div>` : ""}
          ${nonDailyPct > 0 ? `<div class="proportion-seg" style="width:${nonDailyPct}%;background:var(--chart-terracotta);"></div>` : ""}
        </div>

        <div class="analytics-stat-grid">
          <div class="compact-stat-box">
            <div class="compact-stat-label">Belanja normal/hari</div>
            <div class="analytics-stat-val num nowrap-val">${escapeHtml(dailyStats.median_daily_formatted || "Rp0")}</div>
            <div class="compact-stat-sub num">
              ${dailyStats.mean_median_divergent ? `Rata-rata ${escapeHtml(dailyStats.mean_daily_formatted || "Rp0")}` : `${Number(dailyStats.spike_count || 0)} hari lonjakan`}
            </div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Perkiraan akhir periode</div>
            <div class="analytics-stat-val num nowrap-val ${proj.status === "lewat" ? "text-neg" : ""}">${escapeHtml(projVal)}</div>
            <div class="compact-stat-sub num">${escapeHtml(projSub)}</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Hari paling tinggi</div>
            <div class="analytics-stat-val">${escapeHtml(topDayVal)}</div>
            <div class="compact-stat-sub num">${escapeHtml(topDaySub)}</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Sisa hari &amp; batas aman/hari</div>
            <div class="analytics-stat-val num nowrap-val">${escapeHtml(safeDayVal)}</div>
            <div class="compact-stat-sub num">${escapeHtml(safeDaySub)}</div>
          </div>
        </div>

        ${
          moneyFlow
            ? `
          <div style="margin-top:18px;padding-top:16px;border-top:1px solid var(--border-subtle);">
            <div class="card-title-row is-single-line" style="margin-bottom:8px;">
              <h3>Aliran Uang Periode Ini</h3>
              <span class="text-muted" style="font-size:var(--fs-caption);">Masuk &rarr; Harian &rarr; Non-Harian &rarr; Tersimpan</span>
            </div>
            <div id="an-money-flow-slot"></div>
          </div>
        `
            : ""
        }
      </section>

      <!-- Visual Baru: Disiplin Harian & 3 Ringkasan Perilaku -->
      ${
        discipline
          ? `
        <section class="section-block card" aria-label="Disiplin harian dan perilaku belanja">
          <div class="card-title-row is-single-line">
            <h2>Disiplin Harian &amp; Ringkasan Perilaku</h2>
          </div>
          <p class="card-sub-note">Gambaran cepat hari Rp0, hari aman, dan kategori yang lajunya paling berubah dibanding periode lalu.</p>
          <div id="an-discipline-slot"></div>
        </section>
      `
          : ""
      }

      <!-- Visual 1: Laju Belanja Periode Ini -->
      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Laju Belanja Periode Ini</h2>
        </div>
        <p class="card-sub-note">Perbandingan total belanja Harian sampai hari ini terhadap target ideal dan perkiraan akhir periode.</p>
        <div id="an-burnup-slot"></div>
        ${proj.projection_message ? `<p class="chart-note">${escapeHtml(proj.projection_message)}</p>` : ""}
      </section>

      <!-- Visual 2: Pola Belanja Harian -->
      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Pola Belanja Harian</h2>
        </div>
        <p class="card-sub-note">Garis arah kebiasaan, batas belanja normal, serta penanda hari lonjakan dan belanja Non-Harian.</p>
        <div id="an-daily-pattern-slot"></div>
      </section>

      <!-- Visual 3: Pengeluaran per Kategori & 5 Pengeluaran Terbesar -->
      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Pengeluaran per Kategori &amp; 5 Pengeluaran Terbesar</h2>
        </div>
        <p class="card-sub-note">${escapeHtml(catMap.top_concentration_summary || "Perbandingan belanja Harian dan Non-Harian terhadap rencana.")}</p>
        <div id="an-cat-bullet-slot"></div>
      </section>

      <!-- Visual 4: Pola Hari & Tren Antar Periode -->
      <section class="section-block grid-2">
        <article class="card">
          <div class="card-title-row is-single-line">
            <h2>Pola Hari</h2>
          </div>
          <p class="card-sub-note">Belanja normal tiap hari Senin sampai Minggu beserta rentang umumnya.</p>
          <div id="an-weekday-slot"></div>
        </article>

        <article class="card">
          <div class="card-title-row is-single-line">
            <h2>Tren Antar Periode</h2>
          </div>
          <p class="card-sub-note">Perbandingan Harian, Non-Harian, dan Pemasukan beberapa periode terakhir.</p>
          <div id="an-trends-slot"></div>
        </article>
      </section>
    `;

    bindScopeSwitch();

    if (moneyFlow) {
      renderMoneyFlowBar(body.querySelector("#an-money-flow-slot"), moneyFlow);
    }
    if (discipline) {
      renderDailyDisciplineStrip(body.querySelector("#an-discipline-slot"), discipline, behavior);
    }

    renderPeriodBurnUpChart(
      body.querySelector("#an-burnup-slot"),
      dailySeries,
      proj,
      { periodExists: Boolean(data.period_exists), compact: false, totalBudget: Number(ms.monthly_budget || 0) }
    );

    renderDailyPatternChart(
      body.querySelector("#an-daily-pattern-slot"),
      dailySeries,
      dailyStats
    );

    renderCategoryBulletSection(
      body.querySelector("#an-cat-bullet-slot"),
      catMap,
      topTransactions,
      {
        onSelectCategory: openCatDrawer,
        showTopTransactions: true,
        elapsedDays: Number(dailyStats.elapsed_days ?? ms.elapsed_days ?? 0),
        showSummaryNote: false,
      }
    );

    renderWeekdayMedianChart(
      body.querySelector("#an-weekday-slot"),
      weekdayPattern,
      weekdaySummary
    );

    renderPeriodTrendsChart(
      body.querySelector("#an-trends-slot"),
      periodTrends,
      savedSummary
    );

    if (isPrivacyMode()) {
      applyPrivacyMask(body);
    }
  };

  const renderAllPeriodsScope = async () => {
    if (!analyticsState.allPeriodsCache) {
      body.innerHTML = `
        ${renderScopeBar("Memuat gabungan seluruh periode...")}
        <section class="section-block card">
          <p class="card-sub-note" style="margin:0;">Mengumpulkan catatan dari semua periode yang tercatat...</p>
        </section>
      `;
      bindScopeSwitch();
      try {
        analyticsState.allPeriodsCache = await api.getAllPeriodsAnalytics({
          as_of_date: state.asOfDate,
        });
      } catch (err) {
        if (scope !== "all" || !body.isConnected) return;
        body.innerHTML = `
          ${renderScopeBar("")}
          <section class="section-block card">
            <div class="empty-state">
              <h3>Gagal memuat Semua Periode</h3>
              <p>${escapeHtml(err.message || "Terjadi kendala saat mengambil data.")}</p>
            </div>
          </section>
        `;
        bindScopeSwitch();
        return;
      }
    }
    if (scope !== "all" || !body.isConnected) return;

    const allData = analyticsState.allPeriodsCache || {};
    const catMap = allData.category_map || {};
    const topTransactions = allData.top_transactions || [];
    const periodTrends = allData.period_trends || [];
    const weekdayPattern = allData.weekday_pattern || [];
    const weekdaySummary = allData.weekday_summary || "";
    const moneyFlow = allData.money_flow || null;
    const discSum = allData.discipline_summary || {};
    const dailyStats = allData.daily_stats || {};
    const periodCount = Number(allData.period_count || 0);
    const rangeLabel = allData.date_range_label || "Belum ada periode tercatat";
    const metaLabel = periodCount > 0 ? `${periodCount} periode tercatat (${rangeLabel})` : rangeLabel;

    const compliantDays = Number(discSum.compliant_days ?? (Number(discSum.safe_days || 0) + Number(discSum.zero_spend_days || 0)));
    const elapsedDaysTotal = Number(discSum.elapsed_days || 0);
    const highestWeekday = weekdayPattern.find((w) => w.is_highest) || null;
    const savedNote = moneyFlow?.summary_label || "";

    const openAllCatDrawer = (catId) => {
      if (!catId) return;
      openCategoryDetailDrawer({
        categoryId: Number(catId),
        app,
        scope: "all",
        onMutated: () => app.refreshAll(),
      });
    };

    body.innerHTML = `
      ${renderScopeBar(metaLabel)}

      <section class="section-block card analytics-summary-card" aria-label="Ringkasan semua periode">
        <div class="analytics-total-head">
          <div>
            <span class="bento-card-kicker">Ringkasan Semua Periode</span>
            <div class="analytics-total-val num nowrap-val">${escapeHtml(catMap.total_spent_formatted || "Rp0")}</div>
          </div>
          <div class="analytics-prop-legend num">
            <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily)"></i>Harian ${escapeHtml(catMap.daily_spent_formatted || "Rp0")} (${Number(catMap.daily_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
            <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-terracotta)"></i>Non-Harian ${escapeHtml(catMap.non_daily_spent_formatted || "Rp0")} (${Number(catMap.non_daily_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
          </div>
        </div>

        <div class="analytics-stat-grid">
          <div class="compact-stat-box">
            <div class="compact-stat-label">Periode tercatat</div>
            <div class="analytics-stat-val num nowrap-val">${periodCount} periode</div>
            <div class="compact-stat-sub">${escapeHtml(rangeLabel)}</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Belanja normal/hari</div>
            <div class="analytics-stat-val num nowrap-val">${escapeHtml(dailyStats.median_daily_formatted || "Rp0")}</div>
            <div class="compact-stat-sub num">${elapsedDaysTotal} hari tercatat</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Hari Aman &amp; Rp0</div>
            <div class="analytics-stat-val num nowrap-val">${elapsedDaysTotal > 0 ? `${compliantDays} / ${elapsedDaysTotal}` : "Belum ada"}</div>
            <div class="compact-stat-sub num">${Number(discSum.zero_spend_days || 0)} hari Rp0 &middot; ${Number(discSum.over_days || 0)} lewat</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Hari paling tinggi</div>
            <div class="analytics-stat-val">${escapeHtml(highestWeekday ? highestWeekday.weekday_label : "Belum ada")}</div>
            <div class="compact-stat-sub num">${escapeHtml(highestWeekday ? `Normal ${highestWeekday.median_spent_formatted}/hari` : "Butuh lebih banyak catatan")}</div>
          </div>
        </div>

        ${
          moneyFlow
            ? `
          <div style="margin-top:18px;padding-top:16px;border-top:1px solid var(--border-subtle);">
            <div class="card-title-row is-single-line" style="margin-bottom:8px;">
              <h3>Aliran Uang Gabungan</h3>
              <span class="text-muted" style="font-size:var(--fs-caption);">Masuk &rarr; Harian &rarr; Non-Harian &rarr; Tersimpan</span>
            </div>
            <div id="an-all-money-flow-slot"></div>
          </div>
        `
            : ""
        }
      </section>

      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Tren Antar Periode</h2>
        </div>
        <p class="card-sub-note">Seluruh periode yang tercatat diurutkan dari awal sampai terbaru.</p>
        <div id="an-all-trends-slot"></div>
      </section>

      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Pengeluaran per Kategori &amp; 5 Pengeluaran Terbesar</h2>
        </div>
        <p class="card-sub-note">${escapeHtml(catMap.top_concentration_summary || "Gabungan seluruh belanja Harian dan Non-Harian sepanjang waktu.")}</p>
        <div id="an-all-cat-bullet-slot"></div>
      </section>

      <section class="section-block card">
        <div class="card-title-row is-single-line">
          <h2>Pola Hari</h2>
        </div>
        <p class="card-sub-note">Belanja normal tiap hari Senin sampai Minggu dari seluruh hari yang tercatat.</p>
        <div id="an-all-weekday-slot"></div>
      </section>
    `;

    bindScopeSwitch();

    if (moneyFlow) {
      renderMoneyFlowBar(body.querySelector("#an-all-money-flow-slot"), moneyFlow);
    }

    renderPeriodTrendsChart(
      body.querySelector("#an-all-trends-slot"),
      periodTrends,
      savedNote,
      { fullWidth: true }
    );

    renderCategoryBulletSection(
      body.querySelector("#an-all-cat-bullet-slot"),
      catMap,
      topTransactions,
      {
        onSelectCategory: openAllCatDrawer,
        showTopTransactions: true,
        elapsedDays: 0,
        showSummaryNote: false,
      }
    );

    renderWeekdayMedianChart(
      body.querySelector("#an-all-weekday-slot"),
      weekdayPattern,
      weekdaySummary,
      { fullWidth: true }
    );

    if (isPrivacyMode()) {
      applyPrivacyMask(body);
    }
  };

  const renderCurrentScope = () => {
    if (scope === "all") {
      renderAllPeriodsScope();
    } else {
      renderPeriodScope();
    }
  };

  renderCurrentScope();
}
