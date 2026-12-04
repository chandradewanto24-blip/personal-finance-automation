/* Menu 1: Dashboard (Tab 1: Ringkasan & Grafik | Tab 2: Analitik & Reward) */

import { api } from "../api.js";
import { renderCategoryChart, renderDailyTrendChart, renderWeeklyBarChart } from "../charts.js";
import { renderBudgetPlanner } from "../components/budgetPlanner.js";
import { openAccountEditor, openBudgetPeriodEditor } from "../components/editors.js";
import { renderQuickInputWidget } from "../components/quickInput.js";
import { badgeClass, confirmDialog, escapeHtml, showToast } from "../utils.js";

export async function renderDashboardView(container, app) {
  const { state } = app;
  const data = await api.getDashboard({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const activeTab = state.dashboardTab || "summary";
  const period = data.period;
  const ms = data.monthly_summary;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Dashboard ${escapeHtml(ms.month_label)}</h1>
        <p class="page-header-sub">
          Tanggal acuan: ${escapeHtml(data.reference_date_label)}
          ${period.period_closed ? ' <span class="badge badge-neutral" style="margin-left:6px;">Periode Tertutup</span>' : ""}
        </p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Submenu Dashboard">
        <button type="button" class="tab-btn ${activeTab === "summary" ? "is-active" : ""}" data-tab="summary" id="tab-dashboard-summary">
          Ringkasan & Grafik
        </button>
        <button type="button" class="tab-btn ${activeTab === "planner" ? "is-active" : ""}" data-tab="planner" id="tab-dashboard-planner">
          Budget Planner
        </button>
        <button type="button" class="tab-btn ${activeTab === "analytics" ? "is-active" : ""}" data-tab="analytics" id="tab-dashboard-analytics">
          Analitik & Reward
        </button>
      </div>
    </div>

    <div id="dashboard-tab-body"></div>
  `;

  container.querySelectorAll(".tab-btn[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dashboardTab = btn.dataset.tab;
      renderDashboardView(container, app);
    });
  });

  const tabBody = container.querySelector("#dashboard-tab-body");
  if (activeTab === "planner") {
    await renderBudgetPlanner(tabBody, app, { idPrefix: "dash-bp" });
  } else if (activeTab === "analytics") {
    renderAnalyticsTab(tabBody, data, app);
  } else {
    renderSummaryTab(tabBody, data, app);
  }
}

function renderSummaryTab(tabBody, data, app) {
  const { state } = app;
  const period = data.period;
  const hero = data.hero;
  const ms = data.monthly_summary;
  const ledger = data.ledger_summary;
  const ob = data.onboarding;
  const proj = data.projection;
  const catAllocs = data.category_allocations || [];

  const heroPillClass =
    hero.status_tone === "green"
      ? "hero-pill-ok"
      : hero.status_tone === "yellow"
        ? "hero-pill-warn"
        : hero.status_tone === "red"
          ? "hero-pill-danger"
          : "";

  const onboardingHtml = !data.period_exists
    ? `
      <section class="onboarding-card" id="clean-onboarding-card">
        <div class="card-title-row" style="margin-bottom:4px;">
          <div>
            <h2>Mulai Catatan Keuangan dari 0</h2>
            <p class="text-secondary" style="font-size:0.84rem;margin-top:2px;">
              Semua angka masih bersih Rp0. Siapkan 3 langkah singkat di bawah, atau coba isi data contoh lewat menu Pengaturan.
            </p>
          </div>
          ${
            state.meta?.storage?.can_reset_sandbox
              ? '<button type="button" class="btn btn-subtle btn-sm" id="btn-onboard-demo">Isi Data Contoh</button>'
              : ""
          }
        </div>
        <div class="onboarding-steps">
          <div class="onboarding-step ${ob.has_period ? "is-done" : ""}">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="step-num">${ob.has_period ? "✓" : "1"}</span>
              <strong>Atur Target Budget</strong>
            </div>
            <p class="text-muted" style="font-size:0.78rem;">Atur target manual atau tarik persentase dari saldo akun di Budget Planner.</p>
            <div>
              <button type="button" class="btn btn-primary btn-xs" id="btn-onboard-period">Buka Budget Planner</button>
            </div>
          </div>
          <div class="onboarding-step ${ob.has_accounts ? "is-done" : ""}">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="step-num">${ob.has_accounts ? "✓" : "2"}</span>
              <strong>Tambah Rekening / Dompet</strong>
            </div>
            <p class="text-muted" style="font-size:0.78rem;">Catat rekening bank, e-wallet, kas tunai, atau tabunganmu.</p>
            <div>
              <button type="button" class="btn btn-subtle btn-xs" id="btn-onboard-account">+ Tambah Akun</button>
            </div>
          </div>
          <div class="onboarding-step ${ob.has_transactions ? "is-done" : ""}">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="step-num">${ob.has_transactions ? "✓" : "3"}</span>
              <strong>Catat Transaksi Pertama</strong>
            </div>
            <p class="text-muted" style="font-size:0.78rem;">Cukup ketik 1 baris di kotak Catat Cepat di bawah.</p>
            <div>
              <button type="button" class="btn btn-subtle btn-xs" id="btn-onboard-quick">Fokus Catat Cepat</button>
            </div>
          </div>
        </div>
      </section>
    `
    : "";

  const utilPct = Math.min(100, Math.max(0, ms.budget_utilization_pct || 0));
  const utilBarClass = utilPct >= 100 ? "is-danger" : utilPct >= 85 ? "is-warn" : "";

  const burnPct = Math.min(100, Math.max(0, Number(proj?.burn_rate_pct_of_daily_budget || 0)));
  const burnBarClass =
    (proj?.burn_rate_pct_of_daily_budget || 0) > 105
      ? "is-danger"
      : (proj?.burn_rate_pct_of_daily_budget || 0) > 85
        ? "is-warn"
        : "";

  const projectionHtml = proj
    ? `
      <section class="section-block projection-card" id="dashboard-projection-card">
        <div class="card-title-row" style="margin-bottom:6px;">
          <div>
            <h2>Proyeksi Otomatis ${escapeHtml(ms.month_label)}</h2>
            <p class="text-secondary" style="font-size:0.82rem;margin-top:2px;">${escapeHtml(proj.headline)}</p>
          </div>
          <span class="${badgeClass(proj.status_tone)}">
            ${proj.estimated_depletion_label ? `Habis ${escapeHtml(proj.estimated_depletion_label)}` : proj.projected_end_balance >= 0 ? "Estimasi Surplus" : "Perlu Rem"}
          </span>
        </div>

        <div class="projection-grid">
          <div class="projection-stat">
            <div class="metric-label">Jatah Aman Adaptif (${proj.days_remaining_including_today} hari sisa)</div>
            <div class="projection-stat-val num">${escapeHtml(proj.adaptive_daily_limit_formatted)}<span style="font-size:0.74rem;font-weight:600;color:var(--text-muted);">/hari</span></div>
            <div class="metric-sub">Batas nyaman agar budget cukup sampai akhir bulan</div>
          </div>
          <div class="projection-stat">
            <div class="metric-label">Kecepatan Belanja (Burn Rate)</div>
            <div class="projection-stat-val num">${escapeHtml(proj.burn_rate_daily_formatted)}</div>
            <div class="progress-track"><div class="progress-fill ${burnBarClass}" style="width:${burnPct}%"></div></div>
            <div class="metric-sub">${proj.burn_rate_pct_of_daily_budget}% dari budget dasar harian</div>
          </div>
          <div class="projection-stat">
            <div class="metric-label">Estimasi Akhir Bulan</div>
            <div class="projection-stat-val num ${proj.projected_end_balance < 0 ? "text-neg" : "text-pos"}">
              ${proj.estimated_depletion_label ? `Habis ${escapeHtml(proj.estimated_depletion_label)}` : escapeHtml(proj.projected_end_balance_formatted)}
            </div>
            <div class="metric-sub">${escapeHtml(proj.detail_text)}</div>
          </div>
        </div>
      </section>
    `
    : "";

  const allocProgressHtml = catAllocs.length
    ? `
      <section class="section-block card" id="dashboard-allocations-card">
        <div class="card-title-row">
          <div>
            <h3>Realisasi vs Rencana Alokasi Kategori</h3>
            <p class="text-muted" style="font-size:0.76rem;margin-top:2px;">Pantau porsi kategori yang sudah kamu atur di Budget Planner.</p>
          </div>
          <button type="button" class="btn btn-ghost btn-xs" id="btn-edit-allocations">Sesuaikan Slider →</button>
        </div>
        <div class="grid-2" style="gap:12px;">
          ${catAllocs
            .map((a) => {
              const barW = Math.min(100, Math.max(0, Number(a.used_pct || 0)));
              const barCls = a.is_over ? "is-danger" : barW >= 85 ? "is-warn" : "";
              return `
                <div class="slider-item">
                  <div class="slider-item-head">
                    <span class="slider-item-title">${escapeHtml(a.category_name)} <span class="text-muted" style="font-weight:500;">(${a.percentage}%)</span></span>
                    <span class="num ${a.is_over ? "text-neg" : ""}" style="font-weight:800;font-size:0.82rem;">${escapeHtml(a.spent_formatted)} / ${escapeHtml(a.allocated_formatted)}</span>
                  </div>
                  <div class="progress-track"><div class="progress-fill ${barCls}" style="width:${barW}%"></div></div>
                  <div class="slider-item-meta">
                    <span>Jatah harian: <strong class="num">${escapeHtml(a.daily_formatted)}/hari</strong></span>
                    <span class="num ${a.remaining_amount < 0 ? "text-neg" : "text-pos"}">Sisa ${escapeHtml(a.remaining_formatted)}</span>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      </section>
    `
    : "";

  const accountsStripHtml =
    ledger.accounts && ledger.accounts.length
      ? `
        <div class="grid-auto-wallets" style="margin-top:12px;">
          ${ledger.accounts
            .slice(0, 6)
            .map(
              (acc) => `
              <div class="wallet-card type-${escapeHtml(acc.account_type)}" style="padding:13px 14px;gap:6px;">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                  <span style="font-weight:700;font-size:0.86rem;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(acc.name)}</span>
                  <span class="badge badge-neutral">${escapeHtml(acc.account_type_label)}</span>
                </div>
                <div class="wallet-balance" style="font-size:1.12rem;">${escapeHtml(acc.current_balance_formatted)}</div>
              </div>
            `
            )
            .join("")}
        </div>
      `
      : `
        <div class="callout" style="margin-top:10px;">
          Belum ada akun dompet terdaftar. Kamu bisa menambahkan rekening bank, e-wallet, atau tunai di menu <b>Dompet</b>.
        </div>
      `;

  tabBody.innerHTML = `
    ${onboardingHtml}

    <!-- Hero Sisa Jatah Hari Ini -->
    <section class="hero-card" id="dashboard-hero">
      <div>
        <div class="hero-eyebrow">Sisa Jatah Hari Ini (${escapeHtml(hero.focus_date_label)})</div>
        <div class="hero-value" id="hero-remaining-value">${escapeHtml(hero.remaining_today_formatted)}</div>
        <p class="hero-subtitle">${escapeHtml(hero.subtitle)}</p>
        <div class="hero-meta-row">
          <span class="hero-pill ${heroPillClass}">${escapeHtml(hero.status_label)}</span>
          ${hero.guardrail_message ? `<span class="hero-pill hero-pill-warn">${escapeHtml(hero.guardrail_message)}</span>` : ""}
          <button type="button" class="hero-pill" style="border:none;cursor:pointer;" id="btn-hero-open-planner">
            Atur Budget Visual
          </button>
          <button type="button" class="hero-pill" style="border:none;cursor:pointer;" id="btn-hero-edit-period">
            Edit Cepat Target
          </button>
        </div>
      </div>
      <div class="hero-stats">
        <div class="hero-stat-box">
          <div class="hero-stat-label">Jatah Hari Ini</div>
          <div class="hero-stat-val num">${escapeHtml(hero.effective_available_formatted)}</div>
        </div>
        <div class="hero-stat-box">
          <div class="hero-stat-label">Terpakai Hari Ini</div>
          <div class="hero-stat-val num">${escapeHtml(hero.actual_today_formatted)}</div>
        </div>
        <div class="hero-stat-box">
          <div class="hero-stat-label">Budget Dasar</div>
          <div class="hero-stat-val num">${escapeHtml(hero.daily_base_formatted)}</div>
        </div>
        <div class="hero-stat-box">
          <div class="hero-stat-label">Rollover Kemarin</div>
          <div class="hero-stat-val num">${escapeHtml(hero.usable_opening_formatted)}</div>
        </div>
      </div>
    </section>

    <!-- Catat Cepat 1 Baris -->
    <section class="section-block" id="dashboard-quick-slot"></section>

    <!-- Proyeksi Otomatis Bulan Ini -->
    ${projectionHtml}

    <!-- 6 Kartu Ringkasan Bulan -->
    <section class="section-block">
      <div class="section-head">
        <h2>Ringkasan Budget ${escapeHtml(ms.month_label)}</h2>
        <span class="${badgeClass(ms.pacing_status_tone)}">${escapeHtml(ms.pacing_status_label)}</span>
      </div>
      <div class="grid-3">
        <div class="metric-card">
          <div class="metric-label">Target Budget Bulan Ini</div>
          <div class="kpi-value">${escapeHtml(ms.monthly_budget_formatted)}</div>
          <div class="metric-sub">Dasar harian ${escapeHtml(ms.default_daily_budget_formatted)} (${ms.elapsed_days}/${ms.total_days_in_month} hari)</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Terpakai dari Budget</div>
          <div class="kpi-value">${escapeHtml(ms.core_budget_expense_formatted)}</div>
          <div class="progress-track"><div class="progress-fill ${utilBarClass}" style="width:${utilPct}%"></div></div>
          <div class="metric-sub">${escapeHtml(ms.budget_utilization_formatted)} terpakai dari target</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Sisa Budget Bulan Ini</div>
          <div class="kpi-value ${ms.remaining_budget < 0 ? "text-neg" : "text-pos"}">${escapeHtml(ms.remaining_budget_formatted)}</div>
          <div class="metric-sub">Rata-rata ${escapeHtml(ms.average_daily_spending_formatted)}/hari</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Pengeluaran Reward</div>
          <div class="kpi-value text-amber">${escapeHtml(ms.reward_expense_formatted)}</div>
          <div class="metric-sub">Terpisah dari jatah budget harian</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Total Uang Keluar</div>
          <div class="kpi-value">${escapeHtml(ms.total_cash_outflow_formatted)}</div>
          <div class="metric-sub">${ms.active_transaction_count} transaksi tercatat bulan ini</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Pemasukan & Arus Kas</div>
          <div class="kpi-value">${escapeHtml(ms.total_cash_inflow_formatted)}</div>
          <div class="metric-sub">Arus kas bersih: <strong class="num ${ms.net_cash_flow < 0 ? "text-neg" : "text-pos"}">${escapeHtml(ms.net_cash_flow_formatted)}</strong></div>
        </div>
      </div>
    </section>

    ${allocProgressHtml}

    <!-- Ringkasan Saldo Akun -->
    <section class="section-block">
      <div class="section-head">
        <h2>Saldo Dompet & Rekening</h2>
        <button type="button" class="btn btn-subtle btn-sm" id="btn-go-wallets">Kelola Dompet</button>
      </div>
      <div class="grid-4">
        <div class="metric-card">
          <div class="metric-label">Total Saldo Dompet</div>
          <div class="kpi-value">${escapeHtml(ledger.total_net_worth_formatted)}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Dana Cair</div>
          <div class="kpi-value">${escapeHtml(ledger.liquid_balance_formatted)}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Tabungan</div>
          <div class="kpi-value">${escapeHtml(ledger.savings_balance_formatted)}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Dompet Reward</div>
          <div class="kpi-value text-amber">${escapeHtml(ledger.reward_wallet_balance_formatted)}</div>
        </div>
      </div>
      ${accountsStripHtml}
    </section>

    <!-- 3 Grafik Interaktif -->
    <section class="section-block">
      <div class="card">
        <div class="card-title-row">
          <div>
            <h2>Tren Belanja Harian vs Jatah</h2>
            <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Arahkan kursor atau sentuh grafik untuk melihat angka pasti tiap tanggal.</p>
          </div>
          <button type="button" class="btn btn-ghost btn-xs" id="btn-go-calendar">Buka Kalender →</button>
        </div>
        <div id="chart-daily-slot"></div>
      </div>
    </section>

    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <h3>Ringkasan Mingguan (Senin sampai Minggu)</h3>
        </div>
        <div id="chart-weekly-slot"></div>
      </div>
      <div class="card">
        <div class="card-title-row">
          <h3>Pengeluaran per Kategori</h3>
        </div>
        <div id="chart-category-slot"></div>
      </div>
    </section>
  `;

  // Mount Catat Cepat
  renderQuickInputWidget(tabBody.querySelector("#dashboard-quick-slot"), {
    state,
    inputId: "quick-input-box",
    onSaved: () => app.refreshAll(),
  });

  // Mount 3 Grafik Interaktif
  renderDailyTrendChart(tabBody.querySelector("#chart-daily-slot"), data.charts.daily, data.period_exists);
  renderWeeklyBarChart(tabBody.querySelector("#chart-weekly-slot"), data.charts.weekly, data.period_exists);
  renderCategoryChart(tabBody.querySelector("#chart-category-slot"), data.charts.categories);

  // Handlers
  const openPlannerTab = () => {
    state.dashboardTab = "planner";
    app.navigate("dashboard");
  };
  tabBody.querySelector("#btn-hero-open-planner")?.addEventListener("click", openPlannerTab);
  tabBody.querySelector("#btn-onboard-period")?.addEventListener("click", openPlannerTab);
  tabBody.querySelector("#btn-edit-allocations")?.addEventListener("click", openPlannerTab);
  tabBody.querySelector("#btn-hero-edit-period")?.addEventListener("click", () => {
    openBudgetPeriodEditor({ ...period, exists: Boolean(data.period_exists) }, { onSaved: () => app.refreshAll() });
  });
  tabBody.querySelector("#btn-onboard-account")?.addEventListener("click", () => {
    openAccountEditor(null, { state, onSaved: () => app.refreshAll() });
  });
  tabBody.querySelector("#btn-onboard-quick")?.addEventListener("click", () => {
    app.openQuickAdd();
  });
  tabBody.querySelector("#btn-onboard-demo")?.addEventListener("click", () => app.handleLoadDemo());
  tabBody.querySelector("#btn-go-wallets")?.addEventListener("click", () => app.navigate("wallets"));
  tabBody.querySelector("#btn-go-calendar")?.addEventListener("click", () => app.navigate("calendar"));
}

function renderAnalyticsTab(tabBody, data, app) {
  const { state } = app;
  const period = data.period;
  const ms = data.monthly_summary;
  const fc = data.forecast;
  const rw = data.reward;

  const kpiCardsHtml = data.kpis
    .map(
      (kpi) => `
      <div class="metric-card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
          <span class="metric-label">${escapeHtml(kpi.label)}</span>
          <span class="${badgeClass(kpi.status_tone)}">${escapeHtml(kpi.status_label)}</span>
        </div>
        <div class="kpi-value">${escapeHtml(kpi.formatted_value)}</div>
        <div class="metric-sub">${escapeHtml(kpi.explanation)}</div>
      </div>
    `
    )
    .join("");

  const checksHtml = [
    ...(rw.passed_checks || []).map((c) => `<li class="text-pos" style="margin-bottom:4px;">✓ ${escapeHtml(c)}</li>`),
    ...(rw.lock_reasons || []).map((r) => `<li class="text-neg" style="margin-bottom:4px;">✕ ${escapeHtml(r)}</li>`),
  ].join("");

  // Panel Tutup / Buka Periode
  let closeControlHtml = "";
  if (!data.period_exists) {
    closeControlHtml = `<div class="callout">Atur target budget ${escapeHtml(ms.month_label)} dulu agar fitur tutup periode dan reward aktif.</div>`;
  } else if (rw.can_reopen) {
    closeControlHtml = `
      <div class="callout callout-ok" style="margin-bottom:10px;">
        Periode <b>${escapeHtml(ms.month_label)}</b> sudah ditutup dan dikonfirmasi. Transaksi bulan ini terkunci agar angka reward tetap konsisten.
      </div>
      <button type="button" class="btn btn-subtle btn-sm" id="btn-reopen-period">Buka Kembali Periode</button>
    `;
  } else if (rw.can_close) {
    closeControlHtml = `
      <form id="form-close-period" style="display:flex;flex-direction:column;gap:10px;">
        <label class="checkbox-row">
          <input type="checkbox" name="confirmed" id="chk-close-confirm" />
          <span>Saya pastikan seluruh transaksi bulan ${escapeHtml(ms.month_label)} sudah dicatat lengkap.</span>
        </label>
        <div>
          <button type="submit" class="btn btn-navy btn-sm" id="btn-close-period">Tutup & Konfirmasi Periode</button>
        </div>
      </form>
    `;
  } else {
    closeControlHtml = `
      <div class="callout">
        Periode <b>${escapeHtml(ms.month_label)}</b> masih berjalan atau belum selesai. Penutupan dan pencairan reward baru bisa dilakukan setelah bulan berakhir.
      </div>
    `;
  }

  // Panel Pindah Dana ke Tabungan & Dompet Reward
  let disburseHtml = "";
  if (rw.is_disbursed) {
    disburseHtml = `
      <div class="callout callout-ok" style="margin-top:12px;">
        Alokasi Tabungan & Dompet Reward bulan ini sudah dipindahkan ke dompet tujuan.
      </div>
    `;
  } else if (rw.can_disburse) {
    disburseHtml = `
      <form id="form-disburse" style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border-subtle);">
        <h3 style="margin-bottom:10px;">Pindahkan Dana ke Tabungan & Dompet Reward</h3>
        <div class="form-grid-3">
          <div class="field">
            <label>Dari Akun Sumber</label>
            <select class="select" name="source_account_id">
              ${rw.source_accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label>Ke Akun Tabungan (${escapeHtml(rw.savings_allocation_formatted)})</label>
            <select class="select" name="savings_account_id">
              ${rw.savings_accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label>Ke Dompet Reward (${escapeHtml(rw.reward_allowance_formatted)})</label>
            <select class="select" name="reward_account_id">
              ${rw.reward_accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-sm">Pindahkan Dana Sekarang</button>
        </div>
      </form>
    `;
  }

  tabBody.innerHTML = `
    <!-- 8 Indikator Kesehatan Budget -->
    <section>
      <div class="section-head">
        <h2>8 Indikator Kesehatan Budget</h2>
      </div>
      <div class="grid-4">${kpiCardsHtml}</div>
    </section>

    <!-- Perkiraan Akhir Bulan + Evaluasi Reward -->
    <section class="section-block grid-2">
      <div class="card">
        <div class="card-title-row">
          <h3>Perkiraan Akhir Bulan</h3>
          <span class="${badgeClass(fc.status_tone)}">${escapeHtml(fc.status_label)}</span>
        </div>
        <div class="grid-2" style="margin-bottom:12px;">
          <div>
            <div class="metric-label">Perkiraan Total Belanja</div>
            <div class="kpi-value">${escapeHtml(fc.projected_end_of_month_formatted)}</div>
          </div>
          <div>
            <div class="metric-label">Perkiraan Sisa / Kurang</div>
            <div class="kpi-value ${fc.is_projected_deficit ? "text-neg" : "text-pos"}">${escapeHtml(fc.projected_surplus_or_deficit_formatted)}</div>
          </div>
          <div>
            <div class="metric-label">Rata-rata Harian</div>
            <div class="num" style="font-weight:700;">${escapeHtml(fc.average_daily_spending_formatted)}</div>
          </div>
          <div>
            <div class="metric-label">Batas Aman Sisa Hari</div>
            <div class="num" style="font-weight:700;">${escapeHtml(ms.required_daily_spending_limit_formatted)}</div>
          </div>
        </div>
        <div class="callout">${escapeHtml(fc.explanation)}</div>
      </div>

      <div class="card">
        <div class="card-title-row">
          <h3>Reward & Alokasi Sisa Akhir Bulan</h3>
          <span class="${badgeClass(rw.status_tone)}">${escapeHtml(rw.status_label)}</span>
        </div>
        <div class="grid-3" style="margin-bottom:12px;">
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Tabungan (${rw.savings_percentage}%)</div>
            <div class="num" style="font-weight:800;">${escapeHtml(rw.is_unlocked ? rw.savings_allocation_formatted : rw.projected_savings_formatted)}</div>
          </div>
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Reward (${rw.reward_percentage}%)</div>
            <div class="num text-amber" style="font-weight:800;">${escapeHtml(rw.is_unlocked ? rw.reward_allowance_formatted : rw.projected_reward_formatted)}</div>
          </div>
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Cadangan (${rw.next_month_buffer_percentage}%)</div>
            <div class="num" style="font-weight:800;">${escapeHtml(rw.is_unlocked ? rw.next_month_buffer_formatted : rw.projected_buffer_formatted)}</div>
          </div>
        </div>
        <p class="text-muted" style="font-size:0.76rem;margin-bottom:10px;">
          Batas maksimal reward: <strong class="num">${escapeHtml(rw.maximum_reward_formatted)}</strong> |
          Minimal konsistensi harian: <strong class="num">${rw.min_adherence_required_pct}%</strong>
          ${rw.is_unlocked ? "" : " (angka di atas adalah simulasi sampai periode ditutup)."}
        </p>
        <ul style="margin:0 0 14px;padding-left:16px;font-size:0.8rem;list-style:none;">
          ${checksHtml}
        </ul>
        ${closeControlHtml}
        ${disburseHtml}
      </div>
    </section>

    <!-- Tabel Rincian Mingguan -->
    <section class="section-block card">
      <div class="card-title-row">
        <h3>Rincian Mingguan (Senin sampai Minggu)</h3>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Minggu</th>
              <th>Rentang Tanggal</th>
              <th class="text-right">Rencana</th>
              <th class="text-right">Terpakai</th>
              <th class="text-right">Selisih</th>
              <th class="text-right">Konsistensi</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            ${data.weekly_rows
              .map(
                (w) => `
              <tr>
                <td><strong>${escapeHtml(w.label)}</strong></td>
                <td>${escapeHtml(w.date_range)}</td>
                <td class="text-right num">${escapeHtml(w.planned_base_formatted)}</td>
                <td class="text-right num">${escapeHtml(w.actual_expenses_formatted)}</td>
                <td class="text-right num ${w.variance < 0 ? "text-neg" : "text-pos"}">${escapeHtml(w.variance_formatted)}</td>
                <td class="text-right num">${escapeHtml(w.adherence_formatted)}</td>
                <td><span class="${badgeClass(w.status_tone)}">${escapeHtml(w.status_label)}</span></td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </section>

    <!-- Tabel Rincian Harian (Ringkas / Collapsible) -->
    <section class="section-block card">
      <details>
        <summary style="cursor:pointer;font-weight:700;font-size:0.94rem;">
          Lihat Tabel Rincian Harian Lengkap (${data.daily_rows.length} hari)
        </summary>
        <div class="table-wrap" style="margin-top:12px;">
          <table class="data-table">
            <thead>
              <tr>
                <th>Tanggal</th>
                <th class="text-right">Dasar</th>
                <th class="text-right">Rollover Kemarin</th>
                <th class="text-right">Jatah Hari Ini</th>
                <th class="text-right">Terpakai</th>
                <th class="text-right">Sisa ke Besok</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${data.daily_rows
                .map(
                  (d) => `
                <tr>
                  <td>${escapeHtml(d.date_label)}</td>
                  <td class="text-right num">${escapeHtml(d.daily_base_formatted)}</td>
                  <td class="text-right num">${escapeHtml(d.usable_opening_formatted)}</td>
                  <td class="text-right num">${escapeHtml(d.effective_available_formatted)}</td>
                  <td class="text-right num">${escapeHtml(d.actual_formatted)}</td>
                  <td class="text-right num ${d.closing_rollover < 0 ? "text-neg" : d.closing_rollover > 0 ? "text-pos" : ""}">${escapeHtml(d.closing_rollover_formatted)}</td>
                  <td><span class="${badgeClass(d.status_tone)}">${escapeHtml(d.status_label)}</span></td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  `;

  // Event Handlers Tutup / Buka / Salurkan
  tabBody.querySelector("#form-close-period")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const confirmed = Boolean(tabBody.querySelector("#chk-close-confirm")?.checked);
    try {
      const res = await api.closePeriod(period.year, period.month, {
        confirmed,
        as_of_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  tabBody.querySelector("#btn-reopen-period")?.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: `Buka kembali ${ms.month_label}?`,
      message: "Transaksi bulan ini akan bisa diubah lagi, dan status reward kembali terkunci sampai ditutup ulang.",
      okLabel: "Buka Kembali",
      danger: false,
    });
    if (!ok) return;
    try {
      const res = await api.reopenPeriod(period.year, period.month);
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  tabBody.querySelector("#form-disburse")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    try {
      const res = await api.disbursePeriod(period.year, period.month, {
        source_account_id: fd.get("source_account_id") ? Number(fd.get("source_account_id")) : null,
        savings_account_id: fd.get("savings_account_id") ? Number(fd.get("savings_account_id")) : null,
        reward_account_id: fd.get("reward_account_id") ? Number(fd.get("reward_account_id")) : null,
        as_of_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}
