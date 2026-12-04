/* Mode Kekayaan & Financial Checkup (1. Kekayaan Bersih | 2. Progress Bulanan | 3. 6 Rasio Checkup) */

import { api } from "../api.js";
import { renderCheckupScoreGauge, renderNetWorthTrendChart } from "../charts.js";
import { closeDrawer, confirmDialog, escapeHtml, openDrawer, showToast } from "../utils.js";

const MONTHS_ID = [
  "Januari", "Februari", "Maret", "April", "Mei", "Juni",
  "Juli", "Agustus", "September", "Oktober", "November", "Desember",
];

function ratioBadgeClass(status) {
  if (status === "healthy") return "badge badge-green";
  if (status === "warning") return "badge badge-yellow";
  return "badge badge-red";
}

export async function renderWealthView(container, app) {
  const { state } = app;
  const activeTab = state.wealthTab || "networth";

  const data = await api.getWealthOverview({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Kekayaan & Financial Checkup</h1>
        <p class="page-header-sub">
          Evaluasi kekayaan bersih, tren pertumbuhan bulanan, dan 6 rasio kesehatan keuangan (${escapeHtml(data.month_label)}).
        </p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Submenu Mode Kekayaan">
        <button type="button" class="tab-btn ${activeTab === "networth" ? "is-active" : ""}" data-wsub="networth" id="tab-wealth-networth">Kekayaan Bersih</button>
        <button type="button" class="tab-btn ${activeTab === "progress" ? "is-active" : ""}" data-wsub="progress" id="tab-wealth-progress">Progress Bulanan</button>
        <button type="button" class="tab-btn ${activeTab === "checkup" ? "is-active" : ""}" data-wsub="checkup" id="tab-wealth-checkup">Financial Checkup</button>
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
  if (activeTab === "progress") {
    renderProgressTab(body, data, app);
  } else if (activeTab === "checkup") {
    renderCheckupTab(body, data, app);
  } else {
    renderNetWorthTab(body, data, app);
  }
}

function renderNetWorthTab(body, data, app) {
  const { state } = app;
  const nw = data.net_worth;
  const investCats = state.meta?.asset_categories?.investment || ["Emas", "Saham", "Reksa Dana", "Obligasi / SBN", "Crypto", "Deposito", "Lainnya"];
  const fixedCats = state.meta?.asset_categories?.fixed || ["Kendaraan", "Gadget / Laptop", "Properti", "Barang Berharga", "Lainnya"];
  const liabCats = state.meta?.liability_categories || ["Kartu Kredit", "PayLater", "Cicilan Gadget / Motor", "KPR", "Pinjaman Pribadi", "Lainnya"];

  const renderAssetList = (items, emptyText) =>
    items.length
      ? `<div class="list-stack">
          ${items
            .map(
              (a) => `
            <div class="list-row" style="padding:11px 13px;" data-asset-row="${a.id}">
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
              </div>
              <div class="list-row-right">
                <span class="tx-amount">${escapeHtml(a.current_value_formatted)}</span>
                <div class="row-actions">
                  <button type="button" class="btn btn-subtle btn-xs" data-edit-asset="${a.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-asset="${a.id}">Hapus</button>
                </div>
              </div>
            </div>
          `
            )
            .join("")}
        </div>`
      : `<p class="text-muted" style="font-size:0.84rem;">${escapeHtml(emptyText)}</p>`;

  const renderLiabList = (items, emptyText) =>
    items.length
      ? `<div class="list-stack">
          ${items
            .map(
              (l) => `
            <div class="list-row" style="padding:11px 13px;" data-liab-row="${l.id}">
              <div class="list-row-main">
                <div class="list-row-title">
                  <span>${escapeHtml(l.name)}</span>
                  <span class="badge badge-neutral">${escapeHtml(l.category)}</span>
                </div>
                <div class="list-row-sub">
                  ${l.monthly_installment > 0 ? `Cicilan ${escapeHtml(l.monthly_installment_formatted)}/bulan` : "Tanpa cicilan rutin"}
                  ${l.due_date_label ? ` | Jatuh tempo ${escapeHtml(l.due_date_label)}` : ""}
                  ${l.notes ? ` | ${escapeHtml(l.notes)}` : ""}
                </div>
              </div>
              <div class="list-row-right">
                <span class="tx-amount text-neg">${escapeHtml(l.remaining_amount_formatted)}</span>
                <div class="row-actions">
                  <button type="button" class="btn btn-subtle btn-xs" data-edit-liab="${l.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-liab="${l.id}">Hapus</button>
                </div>
              </div>
            </div>
          `
            )
            .join("")}
        </div>`
      : `<p class="text-muted" style="font-size:0.84rem;">${escapeHtml(emptyText)}</p>`;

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
                ? `<span class="hero-pill ${data.latest_growth.mom_growth_pct >= 0 ? "hero-pill-ok" : "hero-pill-danger"}">Tren Terakhir: ${escapeHtml(data.latest_growth.mom_growth_formatted)}</span>`
                : ""
            }
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="btn-hero-capture-snap">Simpan Snapshot ${escapeHtml(data.month_label)}</button>
        </div>
      </div>

      <div>
        <div class="composition-bar" aria-label="Komposisi Aset">
          <div class="comp-seg-cash" style="width:${nw.cash_share_pct}%;"></div>
          <div class="comp-seg-invest" style="width:${nw.investment_share_pct}%;"></div>
          <div class="comp-seg-fixed" style="width:${nw.fixed_share_pct}%;"></div>
        </div>
        <div class="hero-meta-row" style="margin-top:8px;font-size:0.76rem;color:rgba(255,255,255,0.85);">
          <span><b style="color:#38BDF8;">●</b> Aset Kas ${nw.cash_share_pct}% (${escapeHtml(nw.cash_assets_formatted)})</span>
          <span><b style="color:#10B981;">●</b> Investasi ${nw.investment_share_pct}% (${escapeHtml(nw.investment_assets_formatted)})</span>
          <span><b style="color:#F59E0B;">●</b> Aset Tetap ${nw.fixed_share_pct}% (${escapeHtml(nw.fixed_assets_formatted)})</span>
        </div>
      </div>
    </section>

    <!-- 1. Aset Kas (Otomatis dari Dompet + Piutang Talangan) -->
    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Aset Kas & Likuid (Otomatis)</h2>
          <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">
            Ditarik otomatis dari saldo seluruh akun Dompet ditambah piutang talangan yang belum lunas.
          </p>
        </div>
        <strong class="num" style="font-size:1.05rem;">${escapeHtml(nw.cash_assets_formatted)}</strong>
      </div>
      <div class="grid-2">
        <div class="metric-card">
          <div class="metric-label">Total Saldo Dompet Aktif (${data.cash_accounts.length} akun)</div>
          <div class="kpi-value">${escapeHtml(nw.wallet_cash_formatted)}</div>
          <div style="margin-top:4px;">
            <button type="button" class="btn btn-subtle btn-xs" id="btn-wealth-go-wallets">Kelola di Menu Dompet</button>
          </div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Piutang Talangan Aktif (${data.open_receivables.length} item)</div>
          <div class="kpi-value text-pos">${escapeHtml(nw.receivable_talangan_formatted)}</div>
          <div style="margin-top:4px;">
            <button type="button" class="btn btn-subtle btn-xs" id="btn-wealth-go-talangan">Lihat Daftar Talangan</button>
          </div>
        </div>
      </div>
    </section>

    <!-- 2. Aset Investasi & Aset Tetap -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Aset Investasi</h2>
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Total: <strong class="num">${escapeHtml(nw.investment_assets_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-primary btn-xs" id="btn-add-invest-asset">+ Tambah Investasi</button>
        </div>
        ${renderAssetList(data.investment_assets, "Belum ada aset investasi. Tambahkan emas, reksa dana, saham, obligasi, atau deposito.")}
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Aset Tetap</h2>
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Total: <strong class="num">${escapeHtml(nw.fixed_assets_formatted)}</strong></p>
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
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Total: <strong class="num text-neg">${escapeHtml(nw.short_term_liabilities_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-add-short-liab">+ Tambah Utang</button>
        </div>
        ${
          nw.payable_talangan > 0
            ? `<div class="callout callout-warn" style="margin-bottom:10px;">
                Termasuk utang talangan teman aktif: <strong class="num">${escapeHtml(nw.payable_talangan_formatted)}</strong> (${data.open_payables.length} item).
              </div>`
            : ""
        }
        ${renderLiabList(data.short_term_liabilities, "Tidak ada utang jangka pendek manual (kartu kredit/paylater). Mantap!")}
      </div>

      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Utang Jangka Panjang</h2>
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Total: <strong class="num text-neg">${escapeHtml(nw.long_term_liabilities_formatted)}</strong></p>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="btn-add-long-liab">+ Tambah Utang</button>
        </div>
        ${renderLiabList(data.long_term_liabilities, "Belum ada utang jangka panjang seperti KPR atau cicilan kendaraan.")}
      </div>
    </section>
  `;

  // Handlers navigasi cepat ke Mode Harian
  body.querySelector("#btn-wealth-go-wallets")?.addEventListener("click", () => {
    app.setAppMode("daily", "wallets");
  });
  body.querySelector("#btn-wealth-go-talangan")?.addEventListener("click", () => {
    state.txSubTab = "talangan";
    app.setAppMode("daily", "transactions");
  });

  // Capture Snapshot 1 klik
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

  // CRUD Aset
  body.querySelector("#btn-add-invest-asset")?.addEventListener("click", () =>
    openAssetEditorDrawer(null, "investment", { state, categories: investCats, onSaved: () => app.refreshAll() })
  );
  body.querySelector("#btn-add-fixed-asset")?.addEventListener("click", () =>
    openAssetEditorDrawer(null, "fixed", { state, categories: fixedCats, onSaved: () => app.refreshAll() })
  );
  body.querySelectorAll("[data-edit-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.assets.find((a) => a.id === Number(btn.dataset.editAsset));
      if (!item) return;
      const cats = item.asset_group === "fixed" ? fixedCats : investCats;
      openAssetEditorDrawer(item, item.asset_group, { state, categories: cats, onSaved: () => app.refreshAll() });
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

  // CRUD Utang
  body.querySelector("#btn-add-short-liab")?.addEventListener("click", () =>
    openLiabilityEditorDrawer(null, "short_term", { state, categories: liabCats, onSaved: () => app.refreshAll() })
  );
  body.querySelector("#btn-add-long-liab")?.addEventListener("click", () =>
    openLiabilityEditorDrawer(null, "long_term", { state, categories: liabCats, onSaved: () => app.refreshAll() })
  );
  body.querySelectorAll("[data-edit-liab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = data.liabilities.find((l) => l.id === Number(btn.dataset.editLiab));
      if (!item) return;
      openLiabilityEditorDrawer(item, item.liability_group, { state, categories: liabCats, onSaved: () => app.refreshAll() });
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
        <div class="metric-sub">Berdasarkan aset & utang aktif</div>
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
        <div class="metric-sub">${snaps.length >= 2 ? `Akumulasi perubahan: ${totalGrowthAmt >= 0 ? "+" : ""}Rp${Math.abs(totalGrowthAmt).toLocaleString("id-ID")}` : "Simpan rutin tiap bulan"}</div>
      </div>
    </section>

    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Grafik Tren Pertumbuhan Net Worth</h2>
          <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Arahkan kursor atau sentuh titik bulan untuk melihat detail aset, utang, dan % growth.</p>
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
        <h3>Riwayat Snapshot Bulanan (${snaps.length})</h3>
      </div>
      ${
        snaps.length
          ? `<div class="list-stack">
              ${[...snaps]
                .reverse()
                .map(
                  (s) => `
                <div class="list-row" style="padding:11px 13px;">
                  <div class="list-row-main">
                    <div class="list-row-title">
                      <span>${escapeHtml(s.label)}</span>
                      <span class="badge ${s.mom_growth_pct === null ? "badge-neutral" : s.mom_growth_pct >= 0 ? "badge-green" : "badge-red"}">${escapeHtml(s.mom_growth_formatted)}</span>
                    </div>
                    <div class="list-row-sub">
                      Aset ${escapeHtml(s.total_assets_formatted)} (Kas ${escapeHtml(s.cash_assets_formatted)}, Invest ${escapeHtml(s.investment_assets_formatted)}, Tetap ${escapeHtml(s.fixed_assets_formatted)}) | Utang ${escapeHtml(s.total_liabilities_formatted)}
                    </div>
                  </div>
                  <div class="list-row-right">
                    <div style="text-align:right;">
                      <div class="tx-amount">${escapeHtml(s.net_worth_formatted)}</div>
                      <div class="text-muted" style="font-size:0.72rem;">${escapeHtml(s.mom_delta_formatted)}</div>
                    </div>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-del-snap="${s.year}-${s.month}">Hapus</button>
                  </div>
                </div>
              `
                )
                .join("")}
            </div>`
          : `<p class="text-muted" style="font-size:0.84rem;">Belum ada snapshot tersimpan.</p>`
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
    <!-- Skor & Ringkasan Checkup -->
    <section class="card">
      <div class="checkup-hero-grid">
        <div id="checkup-gauge-slot"></div>
        <div style="display:flex;flex-direction:column;gap:10px;min-width:0;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2>Skor Kesehatan Keuangan</h2>
            <span class="${ratioBadgeClass(ck.overall_status)}">${escapeHtml(ck.overall_label)}</span>
            ${hasAnyOverride ? '<span class="badge badge-teal">Asumsi Kustom Aktif</span>' : '<span class="badge badge-neutral">Otomatis</span>'}
          </div>
          <p class="text-secondary" style="font-size:0.88rem;line-height:1.5;">${escapeHtml(ck.summary_text)}</p>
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

    <!-- Panel Fleksibilitas Asumsi Financial Checkup (Penyesuaian #2) -->
    <section class="section-block assumptions-panel" id="checkup-assumptions-card">
      <details ${hasAnyOverride ? "open" : ""}>
        <summary style="cursor:pointer;font-weight:700;font-size:0.9rem;color:var(--text-primary);">
          Sesuaikan Asumsi Financial Checkup (Dana Darurat, Pendapatan, & Setoran Investasi)
        </summary>
        <p class="text-muted" style="font-size:0.78rem;margin:6px 0 12px;">
          Jika dana darurat tercampur dengan uang jajan di dompet harian, atau setoran investasimu langsung dipotong dari rekening terpisah, isi nominal pastinya di sini agar 6 rasio tetap akurat. Kosongkan input mana saja untuk kembali ke perhitungan otomatis.
        </p>
        <form id="checkup-assumptions-form">
          <div class="form-grid">
            <div class="field">
              <label for="asm-ef">Dana Darurat Khusus (Rp, kosong = otomatis)</label>
              <input id="asm-ef" name="emergency_fund_override" type="text" class="input num" inputmode="numeric" value="${asm.emergency_fund_override ?? ""}" placeholder="Otomatis: ${escapeHtml(ck.emergency_fund_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-inc">Pendapatan Bulanan (Rp, kosong = otomatis)</label>
              <input id="asm-inc" name="monthly_income_override" type="text" class="input num" inputmode="numeric" value="${asm.monthly_income_override ?? ""}" placeholder="Otomatis: ${escapeHtml(ck.monthly_income_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-sav">Setoran Investasi & Tabungan / Bulan (Rp)</label>
              <input id="asm-sav" name="monthly_saving_override" type="text" class="input num" inputmode="numeric" value="${asm.monthly_saving_override ?? ""}" placeholder="Otomatis: ${escapeHtml(ck.monthly_saving_investment_formatted)}" />
            </div>
            <div class="field">
              <label for="asm-exp">Biaya Hidup Bulanan (Rp, opsional)</label>
              <input id="asm-exp" name="monthly_expense_override" type="text" class="input num" inputmode="numeric" value="${asm.monthly_expense_override ?? ""}" placeholder="Otomatis: ${escapeHtml(ck.monthly_expense_formatted)}" />
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-subtle btn-sm" id="btn-reset-assumptions">Reset ke Otomatis</button>
            <button type="submit" class="btn btn-primary btn-sm" id="btn-save-assumptions">Terapkan Asumsi</button>
          </div>
        </form>
      </details>
    </section>

    <!-- 6 Rasio Financial Checkup Otomatis -->
    <section class="section-block">
      <div class="section-head">
        <h2>6 Rasio Financial Checkup</h2>
        <span class="text-muted" style="font-size:0.78rem;">Cicilan bulanan aktif: <strong class="num">${escapeHtml(ck.monthly_debt_payment_formatted)}</strong></span>
      </div>
      <div class="ratio-grid" id="checkup-ratios-grid">
        ${ck.ratios
          .map(
            (r) => `
          <article class="ratio-card status-${escapeHtml(r.status)}" data-ratio-key="${escapeHtml(r.key)}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div style="min-width:0;">
                <h3>${escapeHtml(r.title)}</h3>
                <div class="text-muted" style="font-size:0.74rem;margin-top:2px;">Target ideal: <strong>${escapeHtml(r.target_label)}</strong></div>
              </div>
              <span class="${ratioBadgeClass(r.status)}">${escapeHtml(r.status_label)}</span>
            </div>
            <div class="ratio-value num">${escapeHtml(r.value_display)}</div>
            <p class="text-secondary" style="font-size:0.8rem;line-height:1.45;">${escapeHtml(r.explanation)}</p>
            <div class="callout" style="padding:8px 10px;font-size:0.77rem;">${escapeHtml(r.advice)}</div>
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
      const res = await api.saveCheckupAssumptions({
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

function openAssetEditorDrawer(item, defaultGroup, { state, categories, onSaved }) {
  const isEdit = Boolean(item);
  const group = item ? item.asset_group : defaultGroup;
  openDrawer({
    title: isEdit ? `Edit Aset: ${item.name}` : group === "fixed" ? "Tambah Aset Tetap" : "Tambah Aset Investasi",
    subtitle: "Nilai aset akan langsung masuk hitungan Kekayaan Bersih.",
    html: `
      <form id="drawer-asset-form">
        <div class="form-grid">
          <div class="field">
            <label for="as-group">Grup Aset</label>
            <select id="as-group" name="asset_group" class="select">
              <option value="investment" ${group === "investment" ? "selected" : ""}>Aset Investasi</option>
              <option value="fixed" ${group === "fixed" ? "selected" : ""}>Aset Tetap</option>
            </select>
          </div>
          <div class="field">
            <label for="as-cat">Kategori</label>
            <input id="as-cat" name="category" type="text" class="input" list="as-cat-list" value="${escapeHtml(item?.category || categories[0] || "Lainnya")}" required />
            <datalist id="as-cat-list">
              ${categories.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("")}
            </datalist>
          </div>
          <div class="field field-full">
            <label for="as-name">Nama Aset</label>
            <input id="as-name" name="name" type="text" class="input" value="${escapeHtml(item?.name || "")}" placeholder="Misal: Emas Antam 5g atau Laptop Kerja" required />
          </div>
          <div class="field">
            <label for="as-val">Nilai Saat Ini (Rp)</label>
            <input id="as-val" name="current_value" type="text" class="input num" inputmode="numeric" value="${item ? item.current_value : ""}" placeholder="Contoh: 7500000" required />
          </div>
          <div class="field">
            <label for="as-acq">Modal / Harga Beli (Rp, opsional)</label>
            <input id="as-acq" name="acquisition_value" type="text" class="input num" inputmode="numeric" value="${item ? item.acquisition_value : "0"}" />
          </div>
          <div class="field">
            <label for="as-date">Tanggal Pembaruan</label>
            <input id="as-date" name="updated_date" type="date" class="input" value="${escapeHtml(item?.updated_date || state.asOfDate)}" required />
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
      bodyEl.querySelector("#drawer-asset-form").addEventListener("submit", async (ev) => {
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

function openLiabilityEditorDrawer(item, defaultGroup, { state, categories, onSaved }) {
  const isEdit = Boolean(item);
  const group = item ? item.liability_group : defaultGroup;
  openDrawer({
    title: isEdit ? `Edit Utang: ${item.name}` : group === "long_term" ? "Tambah Utang Jangka Panjang" : "Tambah Utang Jangka Pendek",
    subtitle: "Cicilan bulanan otomatis masuk rasio cicilan di Financial Checkup.",
    html: `
      <form id="drawer-liab-form">
        <div class="form-grid">
          <div class="field">
            <label for="lb-group">Jenis Utang</label>
            <select id="lb-group" name="liability_group" class="select">
              <option value="short_term" ${group === "short_term" ? "selected" : ""}>Utang Jangka Pendek</option>
              <option value="long_term" ${group === "long_term" ? "selected" : ""}>Utang Jangka Panjang</option>
            </select>
          </div>
          <div class="field">
            <label for="lb-cat">Kategori</label>
            <input id="lb-cat" name="category" type="text" class="input" list="lb-cat-list" value="${escapeHtml(item?.category || categories[0] || "Pinjaman")}" required />
            <datalist id="lb-cat-list">
              ${categories.map((c) => `<option value="${escapeHtml(c)}"></option>`).join("")}
            </datalist>
          </div>
          <div class="field field-full">
            <label for="lb-name">Nama Utang / Cicilan</label>
            <input id="lb-name" name="name" type="text" class="input" value="${escapeHtml(item?.name || "")}" placeholder="Misal: Cicilan Motor atau Tagihan KK" required />
          </div>
          <div class="field">
            <label for="lb-rem">Sisa Pokok Utang (Rp)</label>
            <input id="lb-rem" name="remaining_amount" type="text" class="input num" inputmode="numeric" value="${item ? item.remaining_amount : ""}" placeholder="Contoh: 5000000" required />
          </div>
          <div class="field">
            <label for="lb-inst">Cicilan per Bulan (Rp)</label>
            <input id="lb-inst" name="monthly_installment" type="text" class="input num" inputmode="numeric" value="${item ? item.monthly_installment : "0"}" />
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
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-block">${isEdit ? "Simpan Perubahan" : "Tambah Utang"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector("#drawer-liab-form").addEventListener("submit", async (ev) => {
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
            <input id="sn-cash" name="cash_assets" type="text" class="input num" inputmode="numeric" value="${nw.cash_assets}" required />
          </div>
          <div class="field">
            <label for="sn-inv">Aset Investasi (Rp)</label>
            <input id="sn-inv" name="investment_assets" type="text" class="input num" inputmode="numeric" value="${nw.investment_assets}" required />
          </div>
          <div class="field">
            <label for="sn-fix">Aset Tetap (Rp)</label>
            <input id="sn-fix" name="fixed_assets" type="text" class="input num" inputmode="numeric" value="${nw.fixed_assets}" required />
          </div>
          <div class="field">
            <label for="sn-st">Utang Jangka Pendek (Rp)</label>
            <input id="sn-st" name="short_term_liabilities" type="text" class="input num" inputmode="numeric" value="${nw.short_term_liabilities}" required />
          </div>
          <div class="field">
            <label for="sn-lt">Utang Jangka Panjang (Rp)</label>
            <input id="sn-lt" name="long_term_liabilities" type="text" class="input num" inputmode="numeric" value="${nw.long_term_liabilities}" required />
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
      bodyEl.querySelector("#drawer-snap-form").addEventListener("submit", async (ev) => {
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
