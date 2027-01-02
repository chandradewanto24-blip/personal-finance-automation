/* Mode Kekayaan & Cek Kesehatan Keuangan (Kategori Custom, Top-Up/Tarik/Revaluasi Aset, Setor Target, Integrasi Utang/Piutang) */

import { api } from "../api.js";
import {
  renderAssetCompositionDonut,
  renderCashFlowDiagram,
  renderCheckupScoreGauge,
  renderNetWorthTrendChart,
} from "../charts.js";
import {
  applyPrivacyMask,
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  getLocalTodayIso,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

const DEFAULT_GOAL_CATEGORIES = ["Dana Darurat", "Net Worth", "DP Rumah", "Liburan", "Kendaraan", "Pendidikan", "Target Lainnya"];

const MONTHS_ID = [
  "Januari", "Februari", "Maret", "April", "Mei", "Juni",
  "Juli", "Agustus", "September", "Oktober", "November", "Desember",
];

function ratioBadgeClass(status) {
  if (status === "healthy") return "badge badge-green";
  if (status === "warning") return "badge badge-yellow";
  return "badge badge-red";
}

function mergeWealthCategories(defaultsList, customCategories, entityType, parentGroup = null) {
  const seen = new Set();
  const out = [];
  for (const name of defaultsList || []) {
    const clean = String(name || "").trim();
    if (clean && !seen.has(clean.toLowerCase())) {
      seen.add(clean.toLowerCase());
      out.push(clean);
    }
  }
  for (const c of customCategories || []) {
    if (c.entity_type !== entityType) continue;
    if (parentGroup && c.parent_group !== parentGroup) continue;
    const clean = String(c.name || "").trim();
    if (clean && !seen.has(clean.toLowerCase())) {
      seen.add(clean.toLowerCase());
      out.push(clean);
    }
  }
  return out;
}

export async function renderWealthView(container, app) {
  const { state } = app;
  let activeTab = state.wealthTab || "networth";
  if (!["networth", "cashflow", "progress"].includes(activeTab)) {
    activeTab = "networth";
    state.wealthTab = "networth";
  }

  const data = await api.getWealthOverview({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Kekayaan Bersih</h1>
        <p class="page-header-sub">
          Evaluasi kekayaan bersih, aset, piutang/utang aktif, arus kas, dan progress bulanan (${escapeHtml(data.month_label)}).
        </p>
      </div>
      <div class="tabs-bar wealth-subtabs" role="tablist" aria-label="Submenu Mode Kekayaan">
        <button type="button" class="tab-btn ${activeTab === "networth" ? "is-active" : ""}" data-wsub="networth" id="tab-wealth-networth">Kekayaan Bersih</button>
        <button type="button" class="tab-btn ${activeTab === "cashflow" ? "is-active" : ""}" data-wsub="cashflow" id="tab-wealth-cashflow">Arus Kas</button>
        <button type="button" class="tab-btn ${activeTab === "progress" ? "is-active" : ""}" data-wsub="progress" id="tab-wealth-progress">Progress Bulanan</button>
      </div>
    </div>

    <div id="wealth-tab-body"></div>
  `;

  container.querySelectorAll(".tab-btn[data-wsub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.setWealthTab(btn.dataset.wsub);
    });
  });

  const body = container.querySelector("#wealth-tab-body");
  if (activeTab === "cashflow") {
    renderCashFlowTab(body, data, app);
  } else if (activeTab === "progress") {
    renderProgressTab(body, data, app);
  } else {
    renderNetWorthTab(body, data, app);
  }
  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}

function renderGoalsList(goals, contributions, data) {
  if (!goals.length) {
    return `<div class="empty-state" style="padding:20px 12px;">
      <h3>Belum ada target finansial</h3>
      <p style="margin-bottom:0;">Mulai dari Dana Darurat 6x, DP rumah, liburan, atau target Net Worth. Tekan <b>+ Tambah Target</b>.</p>
    </div>`;
  }
  const accMap = new Map((data.cash_accounts || []).map((a) => [a.id, a.name]));
  const pocketMap = new Map((data.locked_pockets || []).map((p) => [p.id, p.name]));
  const assetMap = new Map((data.assets || []).map((a) => [a.id, a.name]));

  return `<div class="goal-grid">
    ${goals
      .map((g) => {
        const tone = g.is_completed ? "badge-green" : g.eta_tone === "green" ? "badge-green" : g.eta_tone === "yellow" ? "badge-yellow" : "badge-neutral";
        const linkedLabels = [];
        if (g.linked_account_id && accMap.has(g.linked_account_id)) linkedLabels.push(`Dompet: ${accMap.get(g.linked_account_id)}`);
        if (g.linked_pocket_id && pocketMap.has(g.linked_pocket_id)) linkedLabels.push(`Pos: ${pocketMap.get(g.linked_pocket_id)}`);
        if (g.linked_asset_id && assetMap.has(g.linked_asset_id)) linkedLabels.push(`Aset: ${assetMap.get(g.linked_asset_id)}`);
        const recentContribs = (contributions || []).filter((c) => c.goal_id === g.id).slice(0, 5);

        return `
        <article class="goal-card ${g.is_completed ? "is-done" : ""}" data-goal-row="${g.id}">
          <div class="goal-head">
            <div class="goal-name">${escapeHtml(g.name)}</div>
            <span class="badge badge-neutral">${escapeHtml(g.category)}</span>
          </div>
          <div class="goal-amounts">
            <strong class="num">${escapeHtml(g.current_amount_formatted)}</strong>
            <span class="text-muted">dari ${escapeHtml(g.target_amount_formatted)}</span>
          </div>
          <div class="progress-track" role="progressbar" aria-valuenow="${Math.round(g.progress_pct)}" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-fill" style="width:${Math.max(2, Math.min(100, g.progress_pct))}%"></div>
          </div>
          <div class="goal-meta">
            <span class="num" style="font-weight:700;">${Number(g.progress_pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span>
            <span class="text-muted">Sisa ${escapeHtml(g.remaining_amount_formatted)}</span>
          </div>
          <div class="goal-eta">
            <span class="badge ${tone}">Estimasi: ${escapeHtml(g.estimated_completion_label || "-")}</span>
            <span class="text-muted goal-eta-sub">${escapeHtml(g.duration_label || "")}${g.rate_source && g.rate_source !== "none" ? ` | ${escapeHtml(g.rate_source_label)}` : ""}</span>
          </div>
          ${linkedLabels.length ? `<div class="text-muted" style="font-size:var(--fs-caption);">Tautan: ${linkedLabels.map(escapeHtml).join(" | ")}</div>` : ""}
          ${
            recentContribs.length
              ? `<div class="debt-payment-history" style="margin-top:4px;">
                  ${recentContribs
                    .map(
                      (c) => `
                        <div class="debt-pay-row">
                          <span>${escapeHtml(c.date_label)} | +<strong class="num">${escapeHtml(c.amount_formatted)}</strong>${c.account_name ? ` (${escapeHtml(c.account_name)})` : ""}</span>
                          <button type="button" class="btn btn-danger-soft btn-xs" data-del-goal-contrib="${c.id}">Hapus</button>
                        </div>
                      `
                    )
                    .join("")}
                </div>`
              : ""
          }
          ${g.notes ? `<div class="text-muted goal-eta-sub">${escapeHtml(g.notes)}</div>` : ""}
          <div class="wealth-item-actions">
            <button type="button" class="btn btn-primary btn-xs" data-contribute-goal="${g.id}">+ Tambah Dana</button>
            <button type="button" class="btn btn-subtle btn-xs" data-edit-goal="${g.id}">Edit</button>
            <button type="button" class="btn btn-danger-soft btn-xs" data-del-goal="${g.id}">Hapus</button>
          </div>
        </article>`;
      })
      .join("")}
  </div>`;
}

function renderCashFlowTab(body, data, app) {
  const cf = data.cash_flow || {};
  const toneBadge = cf.status_tone === "green" ? "badge-green" : cf.status_tone === "red" ? "badge-red" : cf.status_tone === "yellow" ? "badge-yellow" : "badge-neutral";
  const netCls = Number(cf.net_surplus || 0) < 0 ? "text-neg" : "text-pos";
  const rows = (cf.flow_segments || []).filter((seg) => seg.key !== "surplus");

  body.innerHTML = `
    <section class="grid-3" id="cashflow-summary">
      <div class="metric-card">
        <div class="metric-label">Total Kas Masuk</div>
        <div class="kpi-value">${escapeHtml(cf.total_inflow_formatted || "Rp0")}</div>
        <div class="metric-sub">${escapeHtml(cf.income_source_note || "Pemasukan bulanan")}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Total Keluar & Simpanan</div>
        <div class="kpi-value">${escapeHtml(cf.total_outflow_and_allocations_formatted || "Rp0")}</div>
        <div class="metric-sub">Cicilan + masa depan + biaya hidup</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Surplus / Defisit Bersih</div>
        <div class="kpi-value ${netCls}">${escapeHtml(cf.net_surplus_formatted || "Rp0")}</div>
        <div class="metric-sub"><span class="badge ${toneBadge}">${escapeHtml(cf.status_label || "")}</span></div>
      </div>
    </section>

    <section class="section-block card" id="cashflow-diagram-card">
      <div class="card-title-row">
        <div>
          <h2>Diagram Aliran Uang</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">${escapeHtml(cf.summary_note || "")}</p>
        </div>
      </div>
      <div id="cashflow-diagram-slot"></div>
    </section>

    <section class="section-block card">
      <div class="card-title-row"><h3>Rincian 3 Pos Utama</h3></div>
      <div class="table-wrap">
        <table class="data-table" id="cashflow-table">
          <thead><tr><th>Pos</th><th class="num-col">Nominal</th><th class="num-col">% Kas Masuk</th><th>Acuan</th></tr></thead>
          <tbody>
            <tr class="cf-row-total"><td><b>Total Kas Masuk</b></td><td class="num-col"><b>${escapeHtml(cf.total_inflow_formatted || "Rp0")}</b></td><td class="num-col">100%</td><td>-</td></tr>
            ${rows
              .map(
                (seg) => `<tr>
              <td><span class="slider-swatch" style="background:${seg.color}"></span> ${escapeHtml(seg.label)}</td>
              <td class="num-col">${escapeHtml(seg.amount_formatted)}</td>
              <td class="num-col">${Number(seg.pct_of_inflow).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</td>
              <td class="text-muted">${escapeHtml(seg.target_hint || "")}</td>
            </tr>`
              )
              .join("")}
            <tr class="cf-row-total"><td><b>Surplus / Defisit Bersih</b></td><td class="num-col ${netCls}"><b>${escapeHtml(cf.net_surplus_formatted || "Rp0")}</b></td><td class="num-col">${Number(cf.net_surplus || 0) < 0 ? "-" : ""}${Number(Number(cf.net_surplus || 0) < 0 ? cf.deficit_pct : cf.surplus_pct || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</td><td class="text-muted">${escapeHtml(cf.saving_source_note || "")}</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  `;

  renderCashFlowDiagram(body.querySelector("#cashflow-diagram-slot"), cf);
}

function renderNetWorthTab(body, data, app) {
  const { state } = app;
  const nw = data.net_worth;
  const customCats = data.custom_categories || state.meta?.wealth_custom_categories || [];
  const defaultLiquidCats = state.meta?.asset_categories?.liquid || ["Kas Likuid", "Deposito Berjangka", "Reksadana Pasar Uang", "Lainnya"];
  const defaultInvestCats = state.meta?.asset_categories?.investment || ["Emas", "Saham", "Reksa Dana", "Obligasi / SBN", "Crypto", "Deposito", "Lainnya"];
  const defaultFixedCats = state.meta?.asset_categories?.fixed || ["Kendaraan", "Gadget / Laptop", "Properti", "Barang Berharga", "Lainnya"];
  const defaultLiabCats = state.meta?.liability_categories || ["Kartu Kredit", "PayLater", "Cicilan Gadget / Motor", "KPR", "Pinjaman Pribadi", "Lainnya"];

  const liquidCats = mergeWealthCategories(defaultLiquidCats, customCats, "asset", "liquid");
  const investCats = mergeWealthCategories(defaultInvestCats, customCats, "asset", "investment");
  const fixedCats = mergeWealthCategories(defaultFixedCats, customCats, "asset", "fixed");
  const shortLiabCats = mergeWealthCategories(defaultLiabCats, customCats, "liability", "short_term");
  const longLiabCats = mergeWealthCategories(defaultLiabCats, customCats, "liability", "long_term");
  const goalCats = mergeWealthCategories(state.meta?.goal_categories || DEFAULT_GOAL_CATEGORIES, customCats, "goal");

  const integration = data.integration_settings || { include_receivables: true, include_payables: true };
  const recSum = data.receivables_summary || { count: 0, total_formatted: "Rp0" };
  const paySum = data.payables_summary || { count: 0, total_formatted: "Rp0" };
  const movements = data.asset_movements || [];
  const liabilityPayments = data.liability_payments || [];
  const openPayablePeople = data.open_payable_people || [];
  const openReceivablePeople = data.open_receivable_people || [];

  const renderAssetList = (items, emptyText) =>
    items.length
      ? `<div class="list-stack">
          ${items
            .map((a) => {
              const assetMoves = movements.filter((m) => m.asset_id === a.id).slice(0, 5);
              return `
            <div class="list-row" style="align-items:flex-start;" data-asset-row="${a.id}">
              <div class="list-row-main">
                <div class="list-row-title">
                  <span>${escapeHtml(a.name)}</span>
                  <span class="badge badge-neutral">${escapeHtml(a.category)}</span>
                </div>
                <div class="list-row-sub">
                  Diperbarui ${escapeHtml(a.updated_date_label)}
                  ${a.acquisition_value > 0 ? ` | Modal ${escapeHtml(a.acquisition_value_formatted)} (<span class="${a.unrealized_gain >= 0 ? "text-pos" : "text-neg"}">${escapeHtml(a.unrealized_gain_formatted)}</span>)` : ""}
                  ${a.notes ? ` | ${escapeHtml(a.notes)}` : ""}
                </div>
                ${
                  assetMoves.length
                    ? `<div class="debt-payment-history">
                        ${assetMoves
                          .map(
                            (mv) => `
                              <div class="debt-pay-row">
                                <span>${escapeHtml(mv.date_label)} | ${escapeHtml(mv.movement_type_label)}: <strong class="num">${escapeHtml(mv.delta_value_formatted)}</strong>${mv.account_name ? ` (${escapeHtml(mv.account_name)})` : ""}</span>
                                <button type="button" class="btn btn-danger-soft btn-xs" data-del-movement="${mv.id}">Hapus</button>
                              </div>
                            `
                          )
                          .join("")}
                      </div>`
                    : ""
                }
                <div class="wealth-item-actions">
                  <button type="button" class="btn btn-primary btn-xs" data-topup-asset="${a.id}">+ Top Up</button>
                  <button type="button" class="btn btn-subtle btn-xs" data-withdraw-asset="${a.id}">- Tarik</button>
                  <button type="button" class="btn btn-subtle btn-xs" data-revalue-asset="${a.id}">Update Nilai Pasar</button>
                  <button type="button" class="btn btn-ghost btn-xs" data-edit-asset="${a.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-asset="${a.id}">Hapus</button>
                </div>
              </div>
              <div class="list-row-right">
                <span class="tx-amount">${escapeHtml(a.current_value_formatted)}</span>
              </div>
            </div>
          `;
            })
            .join("")}
        </div>`
      : `<p class="text-muted" style="font-size:var(--fs-body);">${escapeHtml(emptyText)}</p>`;

  const renderLiabList = (items, emptyText) =>
    items.length
      ? `<div class="list-stack">
          ${items
            .map((l) => {
              const isPaidOff = Number(l.remaining_amount || 0) <= 0;
              const recentPays = liabilityPayments.filter((p) => p.liability_id === l.id).slice(0, 5);
              return `
            <div class="list-row" style="align-items:flex-start;" data-liab-row="${l.id}">
              <div class="list-row-main">
                <div class="list-row-title">
                  <span>${escapeHtml(l.name)}</span>
                  <span class="badge badge-neutral">${escapeHtml(l.category)}</span>
                  ${isPaidOff ? '<span class="badge badge-green">Lunas</span>' : ""}
                </div>
                <div class="list-row-sub">
                  ${l.monthly_installment > 0 ? `Cicilan ${escapeHtml(l.monthly_installment_formatted)}/bulan` : "Tanpa cicilan rutin"}
                  ${l.due_date_label ? ` | Jatuh tempo ${escapeHtml(l.due_date_label)}` : ""}
                  ${l.notes ? ` | ${escapeHtml(l.notes)}` : ""}
                </div>
                ${
                  recentPays.length
                    ? `<div class="debt-payment-history">
                        ${recentPays
                          .map(
                            (p) => `
                              <div class="debt-pay-row">
                                <span>${escapeHtml(p.date_label)} | -<strong class="num">${escapeHtml(p.amount_formatted)}</strong>${p.account_name ? ` (${escapeHtml(p.account_name)})` : ""}</span>
                                <button type="button" class="btn btn-danger-soft btn-xs" data-del-liab-pay="${p.id}">Hapus</button>
                              </div>
                            `
                          )
                          .join("")}
                      </div>`
                    : ""
                }
                <div class="wealth-item-actions">
                  ${isPaidOff ? "" : `<button type="button" class="btn btn-primary btn-xs" data-pay-liab="${l.id}">Bayar / Cicil</button>`}
                  <button type="button" class="btn btn-subtle btn-xs" data-edit-liab="${l.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-liab="${l.id}">Hapus</button>
                </div>
              </div>
              <div class="list-row-right">
                <span class="tx-amount ${isPaidOff ? "text-pos" : "text-neg"}">${escapeHtml(l.remaining_amount_formatted)}</span>
              </div>
            </div>
          `;
            })
            .join("")}
        </div>`
      : `<p class="text-muted" style="font-size:var(--fs-body);">${escapeHtml(emptyText)}</p>`;

  body.innerHTML = `
    <!-- Hero Kekayaan Bersih -->
    <section class="wealth-hero" id="wealth-networth-hero">
      <div class="wealth-hero-top">
        <div>
          <div class="hero-eyebrow">Kekayaan Bersih Saat Ini (Net Worth)</div>
          <div class="hero-value" id="wealth-networth-value">${escapeHtml(nw.net_worth_formatted)}</div>
          <div class="hero-meta-row">
            <span class="hero-pill">Total Aset: ${escapeHtml(nw.total_assets_formatted)}</span>
            <span class="hero-pill ${nw.total_liabilities > 0 ? "hero-pill-warn" : "hero-pill-ok"}">Total Utang: ${escapeHtml(nw.total_liabilities_formatted)}</span>
            ${
              data.latest_growth?.mom_growth_pct !== null && data.latest_growth?.mom_growth_pct !== undefined
                ? `<span class="hero-pill ${data.latest_growth.mom_growth_pct >= 0 ? "hero-pill-ok" : "hero-pill-danger"}">Tren: ${escapeHtml(data.latest_growth.mom_growth_formatted)}</span>`
                : ""
            }
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn hero-btn-ghost btn-sm" id="btn-wealth-manage-cats">Kelola Kategori Custom (${customCats.length})</button>
          <button type="button" class="btn hero-btn-primary btn-sm" id="btn-hero-capture-snap">Simpan Snapshot ${escapeHtml(data.month_label)}</button>
        </div>
      </div>

      <div>
        <div class="composition-bar" aria-label="Komposisi Aset">
          <div class="comp-seg-cash" style="width:${nw.cash_share_pct}%;"></div>
          <div class="comp-seg-invest" style="width:${nw.investment_share_pct}%;"></div>
          <div class="comp-seg-fixed" style="width:${nw.fixed_share_pct}%;"></div>
        </div>
        <div class="hero-meta-row text-secondary" style="margin-top:8px;font-size:var(--fs-caption);">
          <span>Aset Kas ${nw.cash_share_pct}% (${escapeHtml(nw.cash_assets_formatted)})</span>
          <span>Investasi ${nw.investment_share_pct}% (${escapeHtml(nw.investment_assets_formatted)})</span>
          <span>Aset Tetap ${nw.fixed_share_pct}% (${escapeHtml(nw.fixed_assets_formatted)})</span>
        </div>
      </div>
    </section>

    <!-- Komposisi Aset & Aset vs Utang -->
    <section class="section-block card" id="wealth-composition-card">
      <div class="card-title-row">
        <div>
          <h2>Komposisi Aset</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Seberapa besar porsi kas, investasi produktif, dan aset tetapmu.</p>
        </div>
      </div>
      <div id="wealth-composition-slot"></div>
    </section>

    <!-- Target Finansial -->
    <section class="section-block card" id="wealth-goals-card">
      <div class="card-title-row">
        <div>
          <h2>Target Finansial</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Tambah dana langsung ke target atau tautkan ke dompet atau aset.</p>
        </div>
        <button type="button" class="btn btn-primary btn-xs" id="btn-add-goal">+ Tambah Target</button>
      </div>
      ${renderGoalsList(data.goals || [], data.goal_contributions || [], data)}
    </section>

    <!-- 1. Integrasi Dompet + Buku Utang/Piutang ke Net Worth -->
    <section class="section-block card daily-sync-panel" id="wealth-daily-sync-panel">
      <div class="card-title-row">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2>Kas Likuid, Piutang & Utang Otomatis</h2>
            <span class="badge badge-teal">${escapeHtml(data.daily_sync?.sync_label || "Tersinkron dari Mode Harian")}</span>
            <span class="badge badge-neutral">Hanya Baca</span>
          </div>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:4px;">
            Saldo rekening Mode Harian & posisi bersih Utang & Piutang aktif otomatis masuk ke Net Worth. Tidak perlu input ulang atau duplikat di aset manual (saham/reksa dana/emas tetap di Aset Investasi).
          </p>
        </div>
        <strong class="num" style="font-size:var(--fs-headline);">${escapeHtml(nw.cash_assets_formatted)}</strong>
      </div>
      <div class="grid-3" style="margin-bottom:12px;">
        <div class="compact-stat-box">
          <div class="compact-stat-label">Saldo Dompet Cair (${data.cash_accounts.length} akun)</div>
          <div class="compact-stat-value">${escapeHtml(nw.wallet_cash_formatted)}</div>
          <div style="margin-top:6px;">
            <button type="button" class="btn btn-subtle btn-xs" id="btn-wealth-go-wallets">Kelola di Mode Harian</button>
          </div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Piutang Aktif (${recSum.count} orang)</div>
          <div class="compact-stat-value text-pos">${escapeHtml(recSum.total_formatted)}</div>
          <label class="checkbox-row" style="margin-top:6px;font-size:var(--fs-caption);">
            <input type="checkbox" id="toggle-wealth-rec" ${integration.include_receivables ? "checked" : ""} />
            <span>Masukkan ke Total Aset</span>
          </label>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Utang Aktif (${paySum.count} orang)</div>
          <div class="compact-stat-value text-neg">${escapeHtml(paySum.total_formatted)}</div>
          <label class="checkbox-row" style="margin-top:6px;font-size:var(--fs-caption);">
            <input type="checkbox" id="toggle-wealth-pay" ${integration.include_payables ? "checked" : ""} />
            <span>Gabungkan ke Kewajiban</span>
          </label>
        </div>
      </div>
      ${
        Array.isArray(data.daily_sync?.accounts) && data.daily_sync.accounts.length
          ? `<div class="daily-sync-grid" style="margin-bottom:12px;">
              ${data.daily_sync.accounts
                .map(
                  (acc) => `
                <div class="daily-sync-item">
                  <div style="min-width:0;">
                    <div style="font-weight:600;font-size:var(--fs-body);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(acc.name)}</div>
                    <div class="text-muted" style="font-size:var(--fs-caption);">${escapeHtml(acc.sync_label || "Tersinkron dari Mode Harian")}</div>
                  </div>
                  <strong class="num" style="font-size:var(--fs-body);">${escapeHtml(acc.current_balance_formatted)}</strong>
                </div>
              `
                )
                .join("")}
              <div class="daily-sync-item">
                <div style="min-width:0;">
                  <div style="font-weight:600;font-size:var(--fs-body);">Posisi Bersih Utang/Piutang</div>
                  <div class="text-muted" style="font-size:var(--fs-caption);">Piutang - Utang aktif</div>
                </div>
                <strong class="num ${Number(data.daily_sync.net_debt_position || 0) < 0 ? "text-neg" : "text-pos"}" style="font-size:var(--fs-body);">
                  ${escapeHtml(data.daily_sync.net_debt_position_formatted || "Rp0")}
                </strong>
              </div>
            </div>`
          : ""
      }
      ${
        integration.include_receivables && openReceivablePeople.length
          ? `<div style="padding-top:10px;border-top:1px solid var(--border-subtle);margin-bottom:10px;">
              <div class="metric-label" style="margin-bottom:6px;">Piutang Aktif per Orang (Buku Utang/Piutang)</div>
              <div class="list-stack">
                ${openReceivablePeople
                  .map(
                    (p) => `
                  <div class="list-row" data-rec-person="${escapeHtml(p.person_key)}">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(p.canonical_name)}</span>
                        <span class="badge badge-neutral">${Number(p.open_count)} catatan terbuka</span>
                      </div>
                      <div class="list-row-sub">Saldo bersih piutang dari Buku Utang/Piutang</div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount text-pos">${escapeHtml(p.net_amount_formatted)}</span>
                      <div class="row-actions">
                        <button type="button" class="btn btn-primary btn-xs" data-settle-rec-person="${escapeHtml(p.person_key)}">Terima Pelunasan</button>
                      </div>
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>
            </div>`
          : ""
      }
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding-top:10px;border-top:1px solid var(--border-subtle);">
        <span class="text-muted" style="font-size:var(--fs-subhead);">Aset Kas Manual tambahan (${(data.liquid_assets || []).length} item):</span>
        <div style="display:flex;gap:8px;">
          <button type="button" class="btn btn-subtle btn-xs" id="btn-wealth-go-debts">Buka Buku Utang/Piutang</button>
          <button type="button" class="btn btn-primary btn-xs" id="btn-add-liquid-asset">+ Tambah Aset Kas</button>
        </div>
      </div>
      ${(data.liquid_assets || []).length ? `<div style="margin-top:10px;">${renderAssetList(data.liquid_assets, "")}</div>` : ""}
    </section>

    <!-- 2. Aset Investasi & Aset Tetap -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Aset Investasi</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Total: <strong class="num">${escapeHtml(nw.investment_assets_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-primary btn-xs" id="btn-add-invest-asset">+ Tambah Investasi</button>
        </div>
        ${renderAssetList(data.investment_assets, "Belum ada aset investasi. Tambahkan emas, reksa dana, saham, obligasi, atau deposito.")}
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Aset Tetap</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Total: <strong class="num">${escapeHtml(nw.fixed_assets_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-primary btn-xs" id="btn-add-fixed-asset">+ Tambah Aset Tetap</button>
        </div>
        ${renderAssetList(data.fixed_assets, "Belum ada aset tetap. Tambahkan kendaraan, laptop, gadget kerja, atau properti.")}
      </div>
    </section>

    <!-- 3. Utang Jangka Pendek & Jangka Panjang -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Utang Jangka Pendek</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Total: <strong class="num text-neg">${escapeHtml(nw.short_term_liabilities_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-add-short-liab">+ Tambah Utang</button>
        </div>
        ${
          integration.include_payables && nw.payable_talangan > 0
            ? `<div class="callout callout-warn" style="margin-bottom:10px;">
                Utang harian dari Buku Utang/Piutang sudah otomatis dihitung di total ini (<strong class="num">${escapeHtml(nw.payable_talangan_formatted)}</strong>, ${paySum.count} orang). Lunasi langsung di bawah dan hindari mencatat ulang utang teman yang sama secara manual.
              </div>`
            : ""
        }
        ${
          integration.include_payables && openPayablePeople.length
            ? `<div class="list-stack" style="margin-bottom:12px;">
                ${openPayablePeople
                  .map(
                    (p) => `
                  <div class="list-row" data-pay-person="${escapeHtml(p.person_key)}">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(p.canonical_name)}</span>
                        <span class="badge badge-neutral">${Number(p.open_count)} catatan terbuka</span>
                      </div>
                      <div class="list-row-sub">Utang bersih di Buku Utang/Piutang</div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount text-neg">${escapeHtml(p.net_amount_formatted)}</span>
                      <div class="row-actions">
                        <button type="button" class="btn btn-primary btn-xs" data-settle-pay-person="${escapeHtml(p.person_key)}">Bayar / Lunasi</button>
                      </div>
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : ""
        }
        ${renderLiabList(data.short_term_liabilities, "Tidak ada utang jangka pendek manual.")}
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Utang Jangka Panjang</h2>
            <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Total: <strong class="num text-neg">${escapeHtml(nw.long_term_liabilities_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-add-long-liab">+ Tambah Utang</button>
        </div>
        ${renderLiabList(data.long_term_liabilities, "Belum ada utang jangka panjang seperti KPR atau cicilan kendaraan.")}
      </div>
    </section>
  `;

  renderAssetCompositionDonut(body.querySelector("#wealth-composition-slot"), data.asset_composition);

  // Toggles Integrasi Piutang & Utang
  const handleToggleIntegration = async () => {
    const incRec = Boolean(body.querySelector("#toggle-wealth-rec")?.checked);
    const incPay = Boolean(body.querySelector("#toggle-wealth-pay")?.checked);
    try {
      const res = await api.saveWealthSettings({ include_receivables: incRec, include_payables: incPay });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  };
  body.querySelector("#toggle-wealth-rec")?.addEventListener("change", handleToggleIntegration);
  body.querySelector("#toggle-wealth-pay")?.addEventListener("change", handleToggleIntegration);

  // Kelola Kategori Custom
  body.querySelector("#btn-wealth-manage-cats")?.addEventListener("click", () => {
    openCustomCategoriesManagerDrawer({ customCats, onSaved: () => app.refreshAll() });
  });

  // CRUD Target Finansial + Tambah Dana
  body.querySelector("#btn-add-goal")?.addEventListener("click", () =>
    openGoalEditorDrawer(null, { state, data, goalCats, onSaved: () => app.refreshAll() })
  );
  body.querySelectorAll("[data-contribute-goal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const goal = (data.goals || []).find((g) => g.id === Number(btn.dataset.contributeGoal));
      if (goal) openGoalContributeDrawer(goal, { state, accounts: data.cash_accounts || [], onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-edit-goal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = (data.goals || []).find((g) => g.id === Number(btn.dataset.editGoal));
      if (item) openGoalEditorDrawer(item, { state, data, goalCats, onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-del-goal]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Hapus target finansial ini?",
        message: "Target akan dihapus dari daftar. Aset dan saldo kamu tidak berubah.",
        okLabel: "Hapus Target",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteFinancialGoal(Number(btn.dataset.delGoal));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  body.querySelectorAll("[data-del-goal-contrib]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delGoalContrib);
      const ok = await confirmDialog({
        title: "Hapus riwayat setoran target ini?",
        message: "Progress target dan saldo dompet terkait (jika ditautkan) akan dikembalikan.",
        okLabel: "Hapus Setoran",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteGoalContribution(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  body.querySelector("#btn-wealth-go-wallets")?.addEventListener("click", () => {
    app.setAppMode("daily", "wallets");
  });
  body.querySelector("#btn-wealth-go-debts")?.addEventListener("click", () => {
    app.navigate("transactions", { txSubTab: "talangan" });
  });

  // Capture Snapshot
  body.querySelector("#btn-hero-capture-snap")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const res = await api.captureNetWorthSnapshot({
        year: data.year,
        month: data.month,
        snapshot_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  // CRUD & Pergerakan Aset (+ Top Up / - Tarik / Update Nilai Pasar)
  body.querySelector("#btn-add-liquid-asset")?.addEventListener("click", () =>
    openAssetEditorDrawer(null, "liquid", { state, categoriesByGroup: { liquid: liquidCats, investment: investCats, fixed: fixedCats }, onSaved: () => app.refreshAll() })
  );
  body.querySelector("#btn-add-invest-asset")?.addEventListener("click", () =>
    openAssetEditorDrawer(null, "investment", { state, categoriesByGroup: { liquid: liquidCats, investment: investCats, fixed: fixedCats }, onSaved: () => app.refreshAll() })
  );
  body.querySelector("#btn-add-fixed-asset")?.addEventListener("click", () =>
    openAssetEditorDrawer(null, "fixed", { state, categoriesByGroup: { liquid: liquidCats, investment: investCats, fixed: fixedCats }, onSaved: () => app.refreshAll() })
  );

  body.querySelectorAll("[data-topup-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const asset = data.assets.find((a) => a.id === Number(btn.dataset.topupAsset));
      if (asset) openAssetMovementDrawer(asset, "topup", { state, accounts: data.cash_accounts || [], onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-withdraw-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const asset = data.assets.find((a) => a.id === Number(btn.dataset.withdrawAsset));
      if (asset) openAssetMovementDrawer(asset, "withdraw", { state, accounts: data.cash_accounts || [], onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-revalue-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const asset = data.assets.find((a) => a.id === Number(btn.dataset.revalueAsset));
      if (asset) openAssetMovementDrawer(asset, "revalue", { state, accounts: data.cash_accounts || [], onSaved: () => app.refreshAll() });
    });
  });

  body.querySelectorAll("[data-edit-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.assets.find((a) => a.id === Number(btn.dataset.editAsset));
      if (item) openAssetEditorDrawer(item, item.asset_group, { state, categoriesByGroup: { liquid: liquidCats, investment: investCats, fixed: fixedCats }, onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-del-asset]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delAsset);
      const ok = await confirmDialog({
        title: "Hapus item aset ini?",
        message: "Aset akan dihapus dari daftar kekayaan bersih.",
        okLabel: "Hapus Aset",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteWealthAsset(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  body.querySelectorAll("[data-del-movement]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delMovement);
      const ok = await confirmDialog({
        title: "Hapus riwayat mutasi/revaluasi aset ini?",
        message: "Nilai aset dan saldo dompet terkait (jika ditautkan) akan dikembalikan.",
        okLabel: "Hapus Mutasi",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteWealthAssetMovement(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  // CRUD Utang
  body.querySelector("#btn-add-short-liab")?.addEventListener("click", () =>
    openLiabilityEditorDrawer(null, "short_term", { state, categoriesByGroup: { short_term: shortLiabCats, long_term: longLiabCats }, onSaved: () => app.refreshAll() })
  );
  body.querySelector("#btn-add-long-liab")?.addEventListener("click", () =>
    openLiabilityEditorDrawer(null, "long_term", { state, categoriesByGroup: { short_term: shortLiabCats, long_term: longLiabCats }, onSaved: () => app.refreshAll() })
  );
  body.querySelectorAll("[data-edit-liab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.liabilities.find((l) => l.id === Number(btn.dataset.editLiab));
      if (item) openLiabilityEditorDrawer(item, item.liability_group, { state, categoriesByGroup: { short_term: shortLiabCats, long_term: longLiabCats }, onSaved: () => app.refreshAll() });
    });
  });
  body.querySelectorAll("[data-del-liab]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delLiab);
      const ok = await confirmDialog({
        title: "Hapus item utang ini?",
        message: "Item utang akan dihapus dari daftar kewajiban.",
        okLabel: "Hapus Utang",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteWealthLiability(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  body.querySelectorAll("[data-settle-pay-person]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const personKey = btn.dataset.settlePayPerson;
      const person = openPayablePeople.find((p) => p.person_key === personKey);
      if (person) {
        openWealthPersonSettleDrawer(person, "payable", {
          state,
          accounts: data.cash_accounts || [],
          onSaved: () => app.refreshAll(),
        });
      }
    });
  });
  body.querySelectorAll("[data-settle-rec-person]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const personKey = btn.dataset.settleRecPerson;
      const person = openReceivablePeople.find((p) => p.person_key === personKey);
      if (person) {
        openWealthPersonSettleDrawer(person, "receivable", {
          state,
          accounts: data.cash_accounts || [],
          onSaved: () => app.refreshAll(),
        });
      }
    });
  });
  body.querySelectorAll("[data-pay-liab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const liab = (data.liabilities || []).find((l) => l.id === Number(btn.dataset.payLiab));
      if (liab) {
        openLiabilityPaymentDrawer(liab, {
          state,
          accounts: data.cash_accounts || [],
          onSaved: () => app.refreshAll(),
        });
      }
    });
  });
  body.querySelectorAll("[data-del-liab-pay]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delLiabPay);
      const ok = await confirmDialog({
        title: "Hapus riwayat pembayaran utang ini?",
        message: "Sisa utang dan saldo dompet terkait akan dikembalikan.",
        okLabel: "Hapus Pembayaran",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteWealthLiabilityPayment(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderProgressTab(body, data, app) {
  const { state } = app;
  const snaps = data.snapshots || [];
  const latest = snaps.length ? snaps[snaps.length - 1] : null;
  const first = snaps.length ? snaps[0] : null;
  const totalGrowthAmt = latest && first ? latest.net_worth - first.net_worth : 0;

  body.innerHTML = `
    <section class="grid-3">
      <div class="metric-card">
        <div class="metric-label">Net Worth Saat Ini</div>
        <div class="kpi-value">${escapeHtml(data.net_worth.net_worth_formatted)}</div>
        <div class="metric-sub">Berdasarkan aset, piutang & utang aktif</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Pertumbuhan Bulan Terakhir</div>
        <div class="kpi-value ${(data.latest_growth?.mom_delta || 0) < 0 ? "text-neg" : "text-pos"}">
          ${escapeHtml(data.latest_growth?.mom_growth_formatted || "Belum ada")}
        </div>
        <div class="metric-sub">Selisih: ${escapeHtml(data.latest_growth?.mom_delta_formatted || "-")}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Snapshot Tersimpan</div>
        <div class="kpi-value">${snaps.length} bulan</div>
        <div class="metric-sub">${snaps.length >= 2 ? `Akumulasi: ${totalGrowthAmt >= 0 ? "+" : "-"}${escapeHtml(formatRupiah(Math.abs(totalGrowthAmt)))}` : "Simpan rutin tiap bulan"}</div>
      </div>
    </section>

    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Aset, Utang & Net Worth per Bulan</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">Bandingkan total aset, total utang, dan garis net worth setiap bulan.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="btn-prog-capture">Simpan Snapshot ${escapeHtml(data.month_label)}</button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-prog-manual">+ Input Manual</button>
        </div>
      </div>
      <div id="wealth-nw-chart-slot"></div>
    </section>

    <section class="section-block card">
      <div class="card-title-row">
        <h3>Ringkasan Bulanan (${snaps.length})</h3>
      </div>
      ${
        snaps.length
          ? `<div class="table-wrap">
              <table class="data-table" id="progress-summary-table">
                <thead><tr>
                  <th>Bulan</th><th class="num-col">Kas</th><th class="num-col">Investasi</th><th class="num-col">Aset Tetap</th>
                  <th class="num-col">Total Aset</th><th class="num-col">Utang</th><th class="num-col">Net Worth</th><th class="num-col">% Tumbuh</th><th></th>
                </tr></thead>
                <tbody>
                  ${[...snaps]
                    .reverse()
                    .map(
                      (s) => `<tr>
                    <td><b>${escapeHtml(s.label)}</b></td>
                    <td class="num-col">${escapeHtml(s.cash_assets_formatted)}</td>
                    <td class="num-col">${escapeHtml(s.investment_assets_formatted)}</td>
                    <td class="num-col">${escapeHtml(s.fixed_assets_formatted)}</td>
                    <td class="num-col">${escapeHtml(s.total_assets_formatted)}</td>
                    <td class="num-col text-neg">${escapeHtml(s.total_liabilities_formatted)}</td>
                    <td class="num-col"><b>${escapeHtml(s.net_worth_formatted)}</b></td>
                    <td class="num-col"><span class="badge ${s.mom_growth_pct === null ? "badge-neutral" : s.mom_growth_pct >= 0 ? "badge-green" : "badge-red"}">${escapeHtml(s.mom_growth_formatted)}</span></td>
                    <td><button type="button" class="btn btn-danger-soft btn-xs" data-del-snap="${s.year}-${s.month}">Hapus</button></td>
                  </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>`
          : `<p class="text-muted" style="font-size:var(--fs-body);">Belum ada snapshot tersimpan.</p>`
      }
    </section>
  `;

  renderNetWorthTrendChart(body.querySelector("#wealth-nw-chart-slot"), snaps);

  body.querySelector("#btn-prog-capture")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const res = await api.captureNetWorthSnapshot({
        year: data.year,
        month: data.month,
        snapshot_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  body.querySelector("#btn-prog-manual")?.addEventListener("click", () => {
    openManualSnapshotDrawer(data, { state, onSaved: () => app.refreshAll() });
  });

  body.querySelectorAll("[data-del-snap]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const [yStr, mStr] = btn.dataset.delSnap.split("-");
      const ok = await confirmDialog({
        title: `Hapus snapshot ${MONTHS_ID[Number(mStr) - 1]} ${yStr}?`,
        message: "Snapshot bulan ini akan dihapus dari grafik tren Net Worth.",
        okLabel: "Hapus",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteNetWorthSnapshot(Number(yStr), Number(mStr));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderCheckupTab(body, data, app) {
  const ck = data.checkup;
  const asm = data.assumptions || {};
  const hasAnyOverride =
    ck.using_emergency_override || ck.using_income_override || ck.using_saving_override || ck.using_expense_override;

  body.innerHTML = `
    <section class="card">
      <div class="checkup-hero-grid">
        <div id="checkup-gauge-slot"></div>
        <div style="display:flex;flex-direction:column;gap:10px;min-width:0;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2>Skor Kesehatan Keuangan</h2>
            <span class="${ratioBadgeClass(ck.overall_status)}">${escapeHtml(ck.overall_label)}</span>
            ${hasAnyOverride ? '<span class="badge badge-teal">Asumsi Kustom Aktif</span>' : '<span class="badge badge-neutral">Otomatis</span>'}
          </div>
          <p class="text-secondary" style="font-size:var(--fs-body);line-height:1.5;">${escapeHtml(ck.summary_text)}</p>
          <div class="grid-2-fixed">
            <div class="metric-card" style="padding:10px 12px;">
              <div class="metric-label">Pendapatan Bulanan ${ck.using_income_override ? "(Kustom)" : ""}</div>
              <div class="num" style="font-weight:800;">${escapeHtml(ck.monthly_income_formatted)}</div>
            </div>
            <div class="metric-card" style="padding:10px 12px;">
              <div class="metric-label">Biaya Hidup ${ck.using_expense_override ? "(Kustom)" : ""}</div>
              <div class="num" style="font-weight:800;">${escapeHtml(ck.monthly_expense_formatted)}</div>
            </div>
            <div class="metric-card" style="padding:10px 12px;">
              <div class="metric-label">Arus Kas Bersih</div>
              <div class="num ${ck.net_cash_flow < 0 ? "text-neg" : "text-pos"}" style="font-weight:800;">${escapeHtml(ck.net_cash_flow_formatted)}</div>
            </div>
            <div class="metric-card" style="padding:10px 12px;">
              <div class="metric-label">Dana Darurat ${ck.using_emergency_override ? "(Kustom)" : ""}</div>
              <div class="num" style="font-weight:800;">${escapeHtml(ck.emergency_fund_formatted)}</div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section class="section-block assumptions-panel" id="checkup-assumptions-card">
      <details ${hasAnyOverride ? "open" : ""}>
        <summary style="cursor:pointer;font-weight:700;font-size:var(--fs-body);color:var(--text-primary);">
          Sesuaikan Asumsi Cek Kesehatan Keuangan (Dana Darurat, Pendapatan, & Setoran Investasi)
        </summary>
        <p class="text-muted" style="font-size:var(--fs-subhead);margin:6px 0 12px;">
          Kosongkan input mana saja untuk kembali ke perhitungan otomatis.
        </p>
        <form id="checkup-assumptions-form">
          <div class="form-grid">
            <div class="field">
              <label for="asm-ef">Dana Darurat Khusus (Rp, kosong = otomatis)</label>
              <input id="asm-ef" name="emergency_fund_override" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(asm.emergency_fund_override)}" placeholder="Otomatis: ${escapeHtml(ck.emergency_fund_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-inc">Pendapatan Bulanan (Rp, kosong = otomatis)</label>
              <input id="asm-inc" name="monthly_income_override" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(asm.monthly_income_override)}" placeholder="Otomatis: ${escapeHtml(ck.monthly_income_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-sav">Setoran Investasi & Tabungan / Bulan (Rp)</label>
              <input id="asm-sav" name="monthly_saving_override" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(asm.monthly_saving_override)}" placeholder="Otomatis: ${escapeHtml(ck.monthly_saving_investment_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-exp">Biaya Hidup Bulanan (Rp, opsional)</label>
              <input id="asm-exp" name="monthly_expense_override" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(asm.monthly_expense_override)}" placeholder="Otomatis: ${escapeHtml(ck.monthly_expense_formatted)}" />
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-subtle btn-sm" id="btn-reset-assumptions">Reset ke Otomatis</button>
            <button type="submit" class="btn btn-primary btn-sm" id="btn-save-assumptions">Terapkan Asumsi</button>
          </div>
        </form>
      </details>
    </section>

    <section class="section-block">
      <div class="section-head">
        <h2>6 Rasio Cek Kesehatan Keuangan</h2>
        <span class="text-muted" style="font-size:var(--fs-subhead);">Cicilan bulanan aktif: <strong class="num">${escapeHtml(ck.monthly_debt_payment_formatted)}</strong></span>
      </div>
      <div class="ratio-grid" id="checkup-ratios-grid">
        ${ck.ratios
          .map(
            (r) => `
          <article class="ratio-card status-${escapeHtml(r.status)}" data-ratio-key="${escapeHtml(r.key)}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div style="min-width:0;">
                <h3>${escapeHtml(r.title)}</h3>
                <div class="text-muted" style="font-size:var(--fs-caption);margin-top:2px;">Target ideal: <strong>${escapeHtml(r.target_label)}</strong></div>
              </div>
              <span class="${ratioBadgeClass(r.status)}">${escapeHtml(r.status_label)}</span>
            </div>
            <div class="ratio-value num">${escapeHtml(r.value_display)}</div>
            <p class="text-secondary" style="font-size:var(--fs-subhead);line-height:1.45;">${escapeHtml(r.explanation)}</p>
            <div class="callout" style="padding:8px 10px;font-size:var(--fs-caption);">${escapeHtml(r.advice)}</div>
          </article>
        `
          )
          .join("")}
      </div>
    </section>
  `;

  renderCheckupScoreGauge(body.querySelector("#checkup-gauge-slot"), ck.overall_score, ck.overall_status, ck.overall_label);

  body.querySelector("#checkup-assumptions-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = body.querySelector("#btn-save-assumptions");
    btn.disabled = true;
    try {
      const cleanVal = (key) => {
        const s = String(fd.get(key) || "").trim();
        return s ? s : null;
      };
      const res = await api.saveCheckupAssumptions({
        emergency_fund_override: cleanVal("emergency_fund_override"),
        monthly_income_override: cleanVal("monthly_income_override"),
        monthly_saving_override: cleanVal("monthly_saving_override"),
        monthly_expense_override: cleanVal("monthly_expense_override"),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  body.querySelector("#btn-reset-assumptions")?.addEventListener("click", async () => {
    try {
      await api.saveCheckupAssumptions({
        emergency_fund_override: null,
        monthly_income_override: null,
        monthly_saving_override: null,
        monthly_expense_override: null,
      });
      showToast("Asumsi dikembalikan ke perhitungan otomatis.", { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}

function openCustomCategoriesManagerDrawer({ customCats, onSaved }) {
  const parentOptions = {
    asset: [
      { value: "liquid", label: "Kas Likuid" },
      { value: "investment", label: "Investasi Produktif" },
      { value: "fixed", label: "Aset Tetap" },
    ],
    liability: [
      { value: "short_term", label: "Utang Jangka Pendek" },
      { value: "long_term", label: "Utang Jangka Panjang" },
    ],
    goal: [{ value: "goal", label: "Target Finansial" }],
  };

  openDrawer({
    title: "Kelola Kategori Custom Mode Kekayaan",
    subtitle: "Setiap kategori custom wajib dipetakan ke grup induk agar rumus Net Worth & 6 rasio tetap 100% akurat.",
    html: `
      <form id="w-cat-create-form" style="margin-bottom:16px;">
        <div class="form-grid">
          <div class="field">
            <label for="wc-entity">Jenis Item</label>
            <select id="wc-entity" name="entity_type" class="select">
              <option value="asset">Aset</option>
              <option value="liability">Utang / Kewajiban</option>
              <option value="goal">Target Finansial</option>
            </select>
          </div>
          <div class="field">
            <label for="wc-parent">Grup Induk Bawaan</label>
            <select id="wc-parent" name="parent_group" class="select"></select>
          </div>
          <div class="field field-full">
            <label for="wc-name">Nama Kategori Custom</label>
            <input id="wc-name" name="name" type="text" class="input" placeholder="Misal: SBN Ritel, ETF USD, Dana Haji" required />
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">+ Simpan Kategori Custom</button>
        </div>
      </form>

      <div style="border-top:1px solid var(--border-subtle);padding-top:12px;">
        <h3 style="margin-bottom:8px;">Kategori Custom Tersimpan (${customCats.length})</h3>
        ${
          customCats.length
            ? `<div class="list-stack">
                ${customCats
                  .map(
                    (c) => `
                  <div class="list-row">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(c.name)}</div>
                      <div class="list-row-sub">${escapeHtml(c.parent_group_label)}</div>
                    </div>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-del-wcat="${c.id}">Hapus</button>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:var(--fs-subhead);">Belum ada kategori custom. Semua kategori bawaan tetap aktif.</p>`
        }
      </div>
    `,
    onMount(bodyEl) {
      const entitySel = bodyEl.querySelector("#wc-entity");
      const parentSel = bodyEl.querySelector("#wc-parent");
      const syncParents = () => {
        const opts = parentOptions[entitySel.value] || parentOptions.asset;
        parentSel.innerHTML = opts.map((o) => `<option value="${o.value}">${escapeHtml(o.label)}</option>`).join("");
      };
      entitySel?.addEventListener("change", syncParents);
      syncParents();

      bodyEl.querySelector("#w-cat-create-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.createWealthCategory({
            entity_type: String(fd.get("entity_type") || "asset"),
            parent_group: String(fd.get("parent_group") || "investment"),
            name: String(fd.get("name") || "").trim(),
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });

      bodyEl.querySelectorAll("[data-del-wcat]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            const res = await api.deleteWealthCategory(Number(btn.dataset.delWcat));
            showToast(res.message, { type: "success" });
            closeDrawer();
            if (typeof onSaved === "function") await onSaved();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
        });
      });
    },
  });
}

function openAssetMovementDrawer(asset, moveType, { state, accounts, onSaved }) {
  const isRevalue = moveType === "revalue";
  const isTopup = moveType === "topup";
  const titles = {
    topup: `Top Up Aset: ${asset.name}`,
    withdraw: `Tarik Dana Aset: ${asset.name}`,
    revalue: `Update Nilai Pasar: ${asset.name}`,
  };
  const subtitles = {
    topup: `Nilai saat ini ${asset.current_value_formatted}. Menambah nilai & modal aset (opsional potong dompet).`,
    withdraw: `Nilai saat ini ${asset.current_value_formatted}. Mengurangi nilai aset (opsional masuk ke dompet).`,
    revalue: `Nilai saat ini ${asset.current_value_formatted} | Modal ${asset.acquisition_value_formatted}. Catat harga pasar terbaru.`,
  };

  openDrawer({
    title: titles[moveType],
    subtitle: subtitles[moveType],
    html: `
      <form id="drawer-asset-move-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="am-val">${isRevalue ? "Nilai Pasar Terbaru (Rp)" : isTopup ? "Nominal Top Up (Rp)" : "Nominal Penarikan (Rp)"}</label>
            <input id="am-val" name="val" type="text" class="input num" inputmode="decimal" data-nominal value="${isRevalue ? formatNominalInputValue(asset.current_value) : ""}" placeholder="Contoh: 1.000.000" required />
          </div>
          ${
            isRevalue
              ? ""
              : `<div class="field field-full">
                  <label for="am-acc">${isTopup ? "Ambil Dana dari Dompet (Opsional)" : "Masukkan Hasil ke Dompet (Opsional)"}</label>
                  <select id="am-acc" name="account_id" class="select">
                    <option value="">Tidak dihubungkan ke dompet</option>
                    ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`).join("")}
                  </select>
                </div>`
          }
          <div class="field">
            <label for="am-date">Tanggal</label>
            <input id="am-date" name="movement_date" type="date" class="input" value="${escapeHtml(state.asOfDate || getLocalTodayIso())}" required />
          </div>
          <div class="field">
            <label for="am-notes">Catatan (Opsional)</label>
            <input id="am-notes" name="notes" type="text" class="input" placeholder="Misal: Beli rutin bulanan atau harga pasar" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-asset-move-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const val = parseNominal(fd.get("val"));
        if (val === null || (!isRevalue && val <= 0) || val < 0) {
          showToast("Masukkan nominal yang valid.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const dt = String(fd.get("movement_date") || "");
          const notes = String(fd.get("notes") || "").trim();
          const accId = fd.get("account_id") ? Number(fd.get("account_id")) : null;
          let res;
          if (isTopup) {
            res = await api.topupWealthAsset(asset.id, { amount: val, movement_date: dt, account_id: accId, notes });
          } else if (isRevalue) {
            res = await api.revalueWealthAsset(asset.id, { new_value: val, movement_date: dt, notes });
          } else {
            res = await api.withdrawWealthAsset(asset.id, { amount: val, movement_date: dt, account_id: accId, notes });
          }
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openAssetEditorDrawer(item, defaultGroup, { state, categoriesByGroup, onSaved }) {
  const isEdit = Boolean(item);
  let activeGroup = item ? item.asset_group : defaultGroup;
  const catsFor = (grp) => categoriesByGroup[grp] || [];

  openDrawer({
    title: isEdit ? `Edit Aset: ${item.name}` : "Tambah Aset",
    subtitle: "Pilih grup induk dan kategori (atau tambah kategori custom baru langsung di bawah).",
    html: `
      <form id="drawer-asset-form">
        <div class="form-grid">
          <div class="field">
            <label for="as-group">Grup Induk Aset</label>
            <select id="as-group" name="asset_group" class="select">
              <option value="liquid" ${activeGroup === "liquid" ? "selected" : ""}>Kas Likuid</option>
              <option value="investment" ${activeGroup === "investment" ? "selected" : ""}>Investasi Produktif</option>
              <option value="fixed" ${activeGroup === "fixed" ? "selected" : ""}>Aset Tetap</option>
            </select>
          </div>
          <div class="field">
            <label for="as-cat">Kategori</label>
            <input id="as-cat" name="category" type="text" class="input" list="as-cat-list" value="${escapeHtml(item?.category || catsFor(activeGroup)[0] || "Lainnya")}" required />
            <datalist id="as-cat-list"></datalist>
          </div>
          <div class="field field-full">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-subtle btn-xs" id="as-btn-new-custom">+ Kategori Custom</button>
              <input type="text" class="input" id="as-new-custom-name" placeholder="Nama kategori custom baru" style="max-width:220px;" hidden />
              <button type="button" class="btn btn-primary btn-xs" id="as-btn-save-custom" hidden>Simpan</button>
            </div>
          </div>
          <div class="field field-full">
            <label for="as-name">Nama Aset</label>
            <input id="as-name" name="name" type="text" class="input" value="${escapeHtml(item?.name || "")}" placeholder="Misal: Emas Antam 5g atau Laptop Kerja" required />
          </div>
          <div class="field">
            <label for="as-val">Nilai Saat Ini (Rp)</label>
            <input id="as-val" name="current_value" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.current_value) : ""}" placeholder="Contoh: 7.500.000" required />
          </div>
          <div class="field">
            <label for="as-acq">Modal / Harga Beli (Rp, opsional)</label>
            <input id="as-acq" name="acquisition_value" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.acquisition_value, { keepZero: false }) : ""}" placeholder="Contoh: 7.000.000" />
          </div>
          <div class="field">
            <label for="as-date">Tanggal Pembaruan</label>
            <input id="as-date" name="updated_date" type="date" class="input" value="${escapeHtml(item?.updated_date || state.asOfDate || getLocalTodayIso())}" required />
          </div>
          <div class="field">
            <label for="as-notes">Catatan (Opsional)</label>
            <input id="as-notes" name="notes" type="text" class="input" value="${escapeHtml(item?.notes || "")}" placeholder="Misal: Bibit / Pegadaian" />
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">${isEdit ? "Simpan Perubahan" : "Tambah Aset"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const groupSel = bodyEl.querySelector("#as-group");
      const catIn = bodyEl.querySelector("#as-cat");
      const dl = bodyEl.querySelector("#as-cat-list");
      const newCustBtn = bodyEl.querySelector("#as-btn-new-custom");
      const newCustIn = bodyEl.querySelector("#as-new-custom-name");
      const saveCustBtn = bodyEl.querySelector("#as-btn-save-custom");

      const refreshList = () => {
        const list = catsFor(groupSel.value);
        dl.innerHTML = list.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("");
      };
      refreshList();
      groupSel?.addEventListener("change", refreshList);

      newCustBtn?.addEventListener("click", () => {
        const show = newCustIn.hidden;
        newCustIn.hidden = !show;
        saveCustBtn.hidden = !show;
        if (show) newCustIn.focus();
      });

      saveCustBtn?.addEventListener("click", async () => {
        const name = (newCustIn.value || "").trim();
        if (!name) return;
        saveCustBtn.disabled = true;
        try {
          const res = await api.createWealthCategory({
            entity_type: "asset",
            parent_group: groupSel.value,
            name,
          });
          categoriesByGroup[groupSel.value] = [...(categoriesByGroup[groupSel.value] || []), name];
          refreshList();
          catIn.value = name;
          newCustIn.value = "";
          newCustIn.hidden = true;
          saveCustBtn.hidden = true;
          showToast(res.message, { type: "success" });
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          saveCustBtn.disabled = false;
        }
      });

      bodyEl.querySelector("#drawer-asset-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const payload = {
            asset_group: String(fd.get("asset_group") || "investment"),
            category: String(fd.get("category") || "Lainnya"),
            name: String(fd.get("name") || "").trim(),
            current_value: String(fd.get("current_value") || "0"),
            acquisition_value: String(fd.get("acquisition_value") || "0"),
            updated_date: String(fd.get("updated_date") || state.asOfDate),
            notes: String(fd.get("notes") || ""),
          };
          const res = isEdit
            ? await api.updateWealthAsset(item.id, payload)
            : await api.createWealthAsset(payload);
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openLiabilityEditorDrawer(item, defaultGroup, { state, categoriesByGroup, onSaved }) {
  const isEdit = Boolean(item);
  const group = item ? item.liability_group : defaultGroup;
  const catsFor = (grp) => categoriesByGroup[grp] || [];

  openDrawer({
    title: isEdit ? `Edit Utang: ${item.name}` : "Tambah Utang / Kewajiban",
    subtitle: "Kategori custom dipetakan ke grup induk Utang Jangka Pendek atau Jangka Panjang.",
    html: `
      <form id="drawer-liab-form">
        <div class="form-grid">
          <div class="field">
            <label for="lb-group">Grup Induk Utang</label>
            <select id="lb-group" name="liability_group" class="select">
              <option value="short_term" ${group === "short_term" ? "selected" : ""}>Utang Jangka Pendek</option>
              <option value="long_term" ${group === "long_term" ? "selected" : ""}>Utang Jangka Panjang</option>
            </select>
          </div>
          <div class="field">
            <label for="lb-cat">Kategori</label>
            <input id="lb-cat" name="category" type="text" class="input" list="lb-cat-list" value="${escapeHtml(item?.category || catsFor(group)[0] || "Pinjaman")}" required />
            <datalist id="lb-cat-list"></datalist>
          </div>
          <div class="field field-full">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-subtle btn-xs" id="lb-btn-new-custom">+ Kategori Custom</button>
              <input type="text" class="input" id="lb-new-custom-name" placeholder="Nama kategori utang baru" style="max-width:220px;" hidden />
              <button type="button" class="btn btn-primary btn-xs" id="lb-btn-save-custom" hidden>Simpan</button>
            </div>
          </div>
          <div class="field field-full">
            <label for="lb-name">Nama Utang / Cicilan</label>
            <input id="lb-name" name="name" type="text" class="input" value="${escapeHtml(item?.name || "")}" placeholder="Misal: Cicilan Motor atau Tagihan KK" required />
          </div>
          <div class="field">
            <label for="lb-rem">Sisa Pokok Utang (Rp)</label>
            <input id="lb-rem" name="remaining_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.remaining_amount) : ""}" placeholder="Contoh: 5.000.000" required />
          </div>
          <div class="field">
            <label for="lb-inst">Cicilan per Bulan (Rp)</label>
            <input id="lb-inst" name="monthly_installment" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.monthly_installment, { keepZero: false }) : ""}" placeholder="Contoh: 450.000" />
          </div>
          <div class="field">
            <label for="lb-due">Jatuh Tempo (Opsional)</label>
            <input id="lb-due" name="due_date" type="date" class="input" value="${escapeHtml(item?.due_date || "")}" />
          </div>
          <div class="field">
            <label for="lb-notes">Catatan (Opsional)</label>
            <input id="lb-notes" name="notes" type="text" class="input" value="${escapeHtml(item?.notes || "")}" />
          </div>
        </div>
        <p class="form-hint" style="margin-top:8px;">Catatan: Jika pinjaman langsung cair ke dompet/rekening harian, catat lewat Transaksi &rarr; Utang &amp; Piutang agar saldo dompet dan mutasi otomatis tercatat.</p>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">${isEdit ? "Simpan Perubahan" : "Tambah Utang"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const groupSel = bodyEl.querySelector("#lb-group");
      const catIn = bodyEl.querySelector("#lb-cat");
      const dl = bodyEl.querySelector("#lb-cat-list");
      const newCustBtn = bodyEl.querySelector("#lb-btn-new-custom");
      const newCustIn = bodyEl.querySelector("#lb-new-custom-name");
      const saveCustBtn = bodyEl.querySelector("#lb-btn-save-custom");

      const refreshList = () => {
        const list = catsFor(groupSel.value);
        dl.innerHTML = list.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("");
      };
      refreshList();
      groupSel?.addEventListener("change", refreshList);

      newCustBtn?.addEventListener("click", () => {
        const show = newCustIn.hidden;
        newCustIn.hidden = !show;
        saveCustBtn.hidden = !show;
        if (show) newCustIn.focus();
      });

      saveCustBtn?.addEventListener("click", async () => {
        const name = (newCustIn.value || "").trim();
        if (!name) return;
        saveCustBtn.disabled = true;
        try {
          const res = await api.createWealthCategory({
            entity_type: "liability",
            parent_group: groupSel.value,
            name,
          });
          categoriesByGroup[groupSel.value] = [...(categoriesByGroup[groupSel.value] || []), name];
          refreshList();
          catIn.value = name;
          newCustIn.value = "";
          newCustIn.hidden = true;
          saveCustBtn.hidden = true;
          showToast(res.message, { type: "success" });
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          saveCustBtn.disabled = false;
        }
      });

      bodyEl.querySelector("#drawer-liab-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const payload = {
            liability_group: String(fd.get("liability_group") || "short_term"),
            category: String(fd.get("category") || "Pinjaman"),
            name: String(fd.get("name") || "").trim(),
            remaining_amount: String(fd.get("remaining_amount") || "0"),
            monthly_installment: String(fd.get("monthly_installment") || "0"),
            due_date: String(fd.get("due_date") || "").trim() || null,
            notes: String(fd.get("notes") || ""),
          };
          const res = isEdit
            ? await api.updateWealthLiability(item.id, payload)
            : await api.createWealthLiability(payload);
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openManualSnapshotDrawer(data, { state, onSaved }) {
  const nw = data.net_worth;
  openDrawer({
    title: "Catat Snapshot Net Worth Manual",
    subtitle: "Cocok untuk memasukkan riwayat bulan-bulan sebelumnya agar grafik tren langsung muncul.",
    html: `
      <form id="drawer-snap-form">
        <div class="form-grid">
          <div class="field">
            <label for="sn-month">Bulan</label>
            <select id="sn-month" name="month" class="select">
              ${MONTHS_ID.map((mName, idx) => `<option value="${idx + 1}" ${idx + 1 === data.month ? "selected" : ""}>${mName}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="sn-year">Tahun</label>
            <input id="sn-year" name="year" type="number" class="input num" value="${data.year}" min="2000" max="2100" required />
          </div>
          <div class="field">
            <label for="sn-cash">Aset Kas (Rp)</label>
            <input id="sn-cash" name="cash_assets" type="text" class="input num" inputmode="decimal" data-nominal data-allow-negative="true" value="${formatNominalInputValue(nw.cash_assets)}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="sn-inv">Aset Investasi (Rp)</label>
            <input id="sn-inv" name="investment_assets" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(nw.investment_assets)}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="sn-fix">Aset Tetap (Rp)</label>
            <input id="sn-fix" name="fixed_assets" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(nw.fixed_assets)}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="sn-st">Utang Jangka Pendek (Rp)</label>
            <input id="sn-st" name="short_term_liabilities" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(nw.short_term_liabilities)}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="sn-lt">Utang Jangka Panjang (Rp)</label>
            <input id="sn-lt" name="long_term_liabilities" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(nw.long_term_liabilities)}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="sn-notes">Catatan</label>
            <input id="sn-notes" name="notes" type="text" class="input" placeholder="Opsional" />
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">Simpan Snapshot</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector("#drawer-snap-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.saveNetWorthSnapshot({
            year: Number(fd.get("year")),
            month: Number(fd.get("month")),
            snapshot_date: state.asOfDate,
            cash_assets: String(fd.get("cash_assets") || "0"),
            investment_assets: String(fd.get("investment_assets") || "0"),
            fixed_assets: String(fd.get("fixed_assets") || "0"),
            short_term_liabilities: String(fd.get("short_term_liabilities") || "0"),
            long_term_liabilities: String(fd.get("long_term_liabilities") || "0"),
            notes: String(fd.get("notes") || ""),
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openGoalContributeDrawer(goal, { state, accounts, onSaved }) {
  const linkedAccId = goal.linked_account_id ? Number(goal.linked_account_id) : null;
  openDrawer({
    title: `+ Tambah Dana Target: ${goal.name}`,
    subtitle: `Terkumpul ${goal.current_amount_formatted} dari ${goal.target_amount_formatted} (Sisa ${goal.remaining_amount_formatted}).`,
    html: `
      <form id="drawer-goal-contrib-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="gc-amt">Nominal Tambahan Dana (Rp)</label>
            <input id="gc-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal placeholder="Contoh: 500.000" required />
          </div>
          <div class="field field-full">
            <label for="gc-acc">Ambil dari Dompet (Opsional)</label>
            <select id="gc-acc" name="account_id" class="select">
              <option value="">Tidak potong dompet (hanya tambah progres target)</option>
              ${accounts
                .map((a) => {
                  const isLinked = linkedAccId !== null && Number(a.id) === linkedAccId;
                  return `<option value="${a.id}" ${isLinked ? "disabled" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})${isLinked ? " (Sudah tertaut ke target ini)" : ""}</option>`;
                })
                .join("")}
            </select>
            ${
              linkedAccId !== null
                ? '<p class="form-hint">Target ini sudah terhubung langsung ke dompet yang dinonaktifkan di atas. Pilih dompet sumber lain atau transfer ke dompet tujuan agar saldo tidak terhitung ganda.</p>'
                : ""
            }
          </div>
          <div class="field">
            <label for="gc-date">Tanggal Setoran</label>
            <input id="gc-date" name="contribution_date" type="date" class="input" value="${escapeHtml(state.asOfDate || getLocalTodayIso())}" required />
          </div>
          <div class="field">
            <label for="gc-notes">Catatan (Opsional)</label>
            <input id="gc-notes" name="notes" type="text" class="input" placeholder="Misal: Setoran gaji bulan ini" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Setoran</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-goal-contrib-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const amt = parseNominal(fd.get("amount"));
        if (!amt || amt <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          return;
        }
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.contributeFinancialGoal(goal.id, {
            amount: amt,
            contribution_date: String(fd.get("contribution_date") || ""),
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            notes: String(fd.get("notes") || "").trim(),
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openWealthPersonSettleDrawer(person, direction, { state, accounts, onSaved }) {
  const isPayable = direction === "payable";
  const activeAccounts = (accounts || []).filter((a) => a.is_active !== false);
  const chosenAccId = person.default_account_id || activeAccounts[0]?.id || "";
  const fullAmt = Number(person.net_amount || 0);
  const todayIso = state?.asOfDate || getLocalTodayIso();

  openDrawer({
    title: isPayable ? `Bayar / Lunasi ke ${person.canonical_name}` : `Terima Pelunasan dari ${person.canonical_name}`,
    subtitle: `Saldo bersih terbuka: ${person.net_amount_formatted} (${person.open_count} catatan). Langsung sinkron ke Buku Utang/Piutang & Dompet.`,
    html: `
      <form id="drawer-wealth-settle-person-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="wsp-mode">Jenis Pelunasan</label>
            <select id="wsp-mode" name="mode" class="select">
              <option value="net_settle">Lunas penuh (${escapeHtml(person.net_amount_formatted)})</option>
              <option value="installment">${isPayable ? "Bayar sebagian / cicil" : "Terima sebagian / cicil"}</option>
            </select>
          </div>
          <div class="field field-full">
            <label for="wsp-acc">${isPayable ? "Dompet Sumber" : "Dompet Tujuan"}</label>
            <select id="wsp-acc" name="account_id" class="select" required>
              ${activeAccounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${Number(a.id) === Number(chosenAccId) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="wsp-amt">Nominal (Rp)</label>
            <input id="wsp-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(fullAmt))}" required />
          </div>
          <div class="field">
            <label for="wsp-date">Tanggal</label>
            <input id="wsp-date" name="payment_date" type="date" class="input" value="${escapeHtml(todayIso)}" required />
          </div>
          <div class="field field-full">
            <label for="wsp-notes">Catatan (Opsional)</label>
            <input id="wsp-notes" name="notes" type="text" class="input" placeholder="Misal: Transfer via m-Banking" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">${isPayable ? "Simpan Pembayaran" : "Terima Dana"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const formEl = bodyEl.querySelector("#drawer-wealth-settle-person-form");
      const modeSel = bodyEl.querySelector("#wsp-mode");
      const amtIn = bodyEl.querySelector("#wsp-amt");
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);

      modeSel?.addEventListener("change", () => {
        if (modeSel.value === "net_settle") {
          amtIn.value = formatNominalInputValue(fullAmt);
        }
      });

      formEl?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(formEl);
        const payAmt = parseNominal(fd.get("amount"));
        const accId = Number(fd.get("account_id"));
        if (!payAmt || payAmt <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          amtIn.focus();
          return;
        }
        if (!accId) {
          showToast("Pilih dompet terlebih dahulu.", { type: "error" });
          return;
        }
        const selectedMode = String(fd.get("mode") || "net_settle");
        const isFullNet = selectedMode === "net_settle" && Math.abs(payAmt - fullAmt) < 0.01;
        const payload = isFullNet
          ? {
              person_key: person.person_key,
              mode: "net_settle",
              account_id: accId,
              payment_date: String(fd.get("payment_date") || todayIso),
              notes: String(fd.get("notes") || "").trim(),
            }
          : {
              person_key: person.person_key,
              mode: "installment",
              account_id: accId,
              amount: payAmt,
              direction,
              payment_date: String(fd.get("payment_date") || todayIso),
              notes: String(fd.get("notes") || "").trim(),
            };

        const btn = formEl.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.settlePerson(payload);
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openLiabilityPaymentDrawer(liab, { state, accounts, onSaved }) {
  const activeAccounts = (accounts || []).filter((a) => a.is_active !== false);
  const remAmt = Number(liab.remaining_amount || 0);
  const instAmt = Number(liab.monthly_installment || 0);
  const defaultAmt = instAmt > 0 ? Math.min(instAmt, remAmt) : remAmt;
  const todayIso = state?.asOfDate || getLocalTodayIso();

  openDrawer({
    title: `Bayar / Cicil Utang: ${liab.name}`,
    subtitle: `Sisa utang saat ini ${liab.remaining_amount_formatted}. Pembayaran ini tidak mengurangi batas pengeluaran harian.`,
    html: `
      <form id="drawer-liab-pay-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="wlp-acc">Dompet Sumber (Opsional)</label>
            <select id="wlp-acc" name="account_id" class="select">
              <option value="">Tidak potong dompet (hanya kurangi sisa utang)</option>
              ${activeAccounts
                .map(
                  (a) =>
                    `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="wlp-amt">Nominal Pembayaran (Rp)</label>
            <input id="wlp-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(defaultAmt))}" required />
          </div>
          <div class="field">
            <label for="wlp-date">Tanggal Bayar</label>
            <input id="wlp-date" name="payment_date" type="date" class="input" value="${escapeHtml(todayIso)}" required />
          </div>
          <div class="field field-full">
            <label for="wlp-notes">Catatan (Opsional)</label>
            <input id="wlp-notes" name="notes" type="text" class="input" placeholder="Misal: Cicilan bulan ini" />
          </div>
        </div>
        <p class="form-hint" style="margin-top:8px;">Pembayaran ini mengurangi sisa utang dan saldo dompet (bila dipilih) tanpa mengurangi batas pengeluaran harian.</p>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Pembayaran</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const formEl = bodyEl.querySelector("#drawer-liab-pay-form");
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      formEl?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(formEl);
        const payAmt = parseNominal(fd.get("amount"));
        if (!payAmt || payAmt <= 0) {
          showToast("Isi nominal pembayaran lebih dari Rp0 dulu ya.", { type: "error" });
          return;
        }
        const btn = formEl.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.payWealthLiability(liab.id, {
            amount: payAmt,
            payment_date: String(fd.get("payment_date") || todayIso),
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            notes: String(fd.get("notes") || "").trim(),
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function openGoalEditorDrawer(item, { state, data, goalCats, onSaved }) {
  const isEdit = Boolean(item);
  const monthlyExpense = Number(data?.checkup?.monthly_expense || 0);
  const presets = [
    { label: "Dana Darurat 6x", name: "Dana Darurat 6x", category: "Dana Darurat", target: monthlyExpense > 0 ? monthlyExpense * 6 : null },
    { label: "Net Worth Rp100 Juta", name: "Net Worth Rp100 Juta", category: "Net Worth", target: 100_000_000 },
    { label: "DP Rumah", name: "DP Rumah", category: "DP Rumah", target: null },
    { label: "Liburan", name: "Liburan", category: "Liburan", target: null },
  ];
  const accounts = data.cash_accounts || [];
  const assets = data.assets || [];

  openDrawer({
    title: isEdit ? `Edit Target: ${item.name}` : "Tambah Target Finansial",
    subtitle: "Atur target, kategori custom, atau tautkan ke dompet atau aset tertentu.",
    html: `
      <form id="drawer-goal-form">
        ${
          isEdit
            ? ""
            : `<div class="goal-presets" id="goal-presets">
                ${presets.map((pr, i) => `<button type="button" class="chip-btn" data-goal-preset="${i}">${escapeHtml(pr.label)}</button>`).join("")}
              </div>`
        }
        <div class="form-grid">
          <div class="field field-full">
            <label for="gl-name">Nama Target</label>
            <input id="gl-name" name="name" type="text" class="input" value="${escapeHtml(item?.name || "")}" placeholder="Misal: Dana Darurat 6x" required />
          </div>
          <div class="field">
            <label for="gl-cat">Kategori</label>
            <input id="gl-cat" name="category" type="text" class="input" list="gl-cat-list" value="${escapeHtml(item?.category || "")}" placeholder="Misal: Dana Darurat" />
            <datalist id="gl-cat-list">${goalCats.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("")}</datalist>
          </div>
          <div class="field">
            <label for="gl-target">Target Akhir (Rp)</label>
            <input id="gl-target" name="target_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.target_amount) : ""}" placeholder="Contoh: 30.000.000" required />
          </div>
          <div class="field field-full">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-subtle btn-xs" id="gl-btn-new-custom">+ Kategori Custom</button>
              <input type="text" class="input" id="gl-new-custom-name" placeholder="Nama kategori target baru" style="max-width:220px;" hidden />
              <button type="button" class="btn btn-primary btn-xs" id="gl-btn-save-custom" hidden>Simpan</button>
            </div>
          </div>
          <div class="field">
            <label for="gl-current">Sudah Terkumpul (Rp)</label>
            <input id="gl-current" name="current_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.current_amount, { keepZero: false }) : ""}" placeholder="Contoh: 5.000.000" />
          </div>
          <div class="field">
            <label for="gl-monthly">Setoran Rutin / Bulan (Rp, opsional)</label>
            <input id="gl-monthly" name="monthly_contribution" type="text" class="input num" inputmode="decimal" data-nominal value="${item ? formatNominalInputValue(item.monthly_contribution, { keepZero: false }) : ""}" placeholder="Contoh: 1.000.000" />
          </div>
          <div class="field">
            <label for="gl-date">Tenggat (opsional)</label>
            <input id="gl-date" name="target_date" type="date" class="input" value="${escapeHtml(item?.target_date || "")}" />
          </div>
          <div class="field">
            <label for="gl-link-acc">Tautkan Dompet (Opsional)</label>
            <select id="gl-link-acc" name="linked_account_id" class="select">
              <option value="">(Tidak ditautkan)</option>
              ${accounts.map((a) => `<option value="${a.id}" ${a.id === item?.linked_account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="gl-link-asset">Tautkan Aset (Opsional)</label>
            <select id="gl-link-asset" name="linked_asset_id" class="select">
              <option value="">(Tidak ditautkan)</option>
              ${assets.map((a) => `<option value="${a.id}" ${a.id === item?.linked_asset_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="gl-notes">Catatan (opsional)</label>
            <input id="gl-notes" name="notes" type="text" class="input" value="${escapeHtml(item?.notes || "")}" placeholder="Misal: Disimpan di reksa dana pasar uang" />
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">${isEdit ? "Simpan Perubahan" : "Tambah Target"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelectorAll("[data-goal-preset]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const pr = presets[Number(btn.dataset.goalPreset)];
          bodyEl.querySelector("#gl-name").value = pr.name;
          bodyEl.querySelector("#gl-cat").value = pr.category;
          if (pr.target) bodyEl.querySelector("#gl-target").value = formatNominalInputValue(pr.target);
        });
      });

      const newCustBtn = bodyEl.querySelector("#gl-btn-new-custom");
      const newCustIn = bodyEl.querySelector("#gl-new-custom-name");
      const saveCustBtn = bodyEl.querySelector("#gl-btn-save-custom");
      const catIn = bodyEl.querySelector("#gl-cat");
      const dl = bodyEl.querySelector("#gl-cat-list");

      newCustBtn?.addEventListener("click", () => {
        const show = newCustIn.hidden;
        newCustIn.hidden = !show;
        saveCustBtn.hidden = !show;
        if (show) newCustIn.focus();
      });

      saveCustBtn?.addEventListener("click", async () => {
        const name = (newCustIn.value || "").trim();
        if (!name) return;
        saveCustBtn.disabled = true;
        try {
          const res = await api.createWealthCategory({
            entity_type: "goal",
            parent_group: "goal",
            name,
          });
          goalCats.push(name);
          dl.innerHTML = goalCats.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("");
          catIn.value = name;
          newCustIn.value = "";
          newCustIn.hidden = true;
          saveCustBtn.hidden = true;
          showToast(res.message, { type: "success" });
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          saveCustBtn.disabled = false;
        }
      });

      bodyEl.querySelector("#drawer-goal-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const payload = {
            name: String(fd.get("name") || "").trim(),
            category: String(fd.get("category") || "").trim() || "Target Lainnya",
            target_amount: String(fd.get("target_amount") || ""),
            current_amount: String(fd.get("current_amount") || "0") || "0",
            monthly_contribution: String(fd.get("monthly_contribution") || "0") || "0",
            target_date: String(fd.get("target_date") || "").trim() || null,
            notes: String(fd.get("notes") || ""),
            linked_account_id: fd.get("linked_account_id") ? Number(fd.get("linked_account_id")) : null,
            linked_pocket_id: item?.linked_pocket_id ?? null,
            linked_asset_id: fd.get("linked_asset_id") ? Number(fd.get("linked_asset_id")) : null,
          };
          const res = isEdit
            ? await api.updateFinancialGoal(item.id, payload)
            : await api.createFinancialGoal(payload);
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}
