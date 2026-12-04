/* Komponen Visual Budget Planner (Sumber Saldo Akun + Slider Kategori Live + Preset + Donut SVG) */

import { api } from "../api.js";
import { CAT_COLORS, renderAllocationDonutChart } from "../charts.js";
import { escapeHtml, formatNominalInputValue, formatRupiah, parseNominal, showToast } from "../utils.js";

function round2(n) {
  return Math.round((Number(n) || 0) * 100) / 100;
}

export async function renderBudgetPlanner(container, app, { idPrefix = "bp" } = {}) {
  if (!container) return;
  const { state } = app;

  container.innerHTML = `<div class="card"><p class="text-muted">Memuat Visual Budget Planner...</p></div>`;

  const data = await api.getBudgetPlanner({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const period = data.period;
  const hasSavedPeriod = Boolean(data.period_exists);
  const daysInMonth = Math.max(1, Number(data.days_in_month || 30));
  const isClosed = Boolean(period.period_closed);

  // Jangan pre-fill angka dummy 3000000 bila periode belum diatur
  let fundingMode = data.funding_mode === "accounts" ? "accounts" : "manual";
  let manualMonthly = hasSavedPeriod ? Number(period.monthly_budget || 0) : 0;
  let dailyOverride = hasSavedPeriod ? Number(period.default_daily_budget || 0) : 0;
  let dailyEditedManually = hasSavedPeriod && dailyOverride > 0;

  const sources = (data.funding_sources || []).map((s) => ({
    ...s,
    percentage: Number(s.percentage || 0),
    current_balance: Number(s.current_balance || 0),
  }));

  const categories = (data.category_allocations || []).map((c, idx) => ({
    ...c,
    percentage: Number(c.percentage || 0),
    color: CAT_COLORS[idx % CAT_COLORS.length],
  }));

  const presets = data.presets || {};

  function getActiveMonthlyBudget() {
    if (fundingMode === "accounts") {
      return round2(sources.reduce((sum, s) => sum + round2((Math.max(0, s.current_balance) * s.percentage) / 100), 0));
    }
    return round2(Math.max(0, manualMonthly));
  }

  function getActiveDailyBudget() {
    const monthly = getActiveMonthlyBudget();
    if (dailyEditedManually && dailyOverride > 0) {
      return round2(Math.min(monthly, dailyOverride));
    }
    return monthly > 0 ? round2(Math.max(1, Math.floor((monthly / daysInMonth) * 100) / 100)) : 0;
  }

  function buildHtml() {
    const totalMonthly = getActiveMonthlyBudget();
    const activeDaily = getActiveDailyBudget();
    const totalPct = categories.reduce((sum, c) => sum + c.percentage, 0);

    const accountsSlidersHtml = sources.length
      ? sources
          .map((s) => {
            const drawn = round2((Math.max(0, s.current_balance) * s.percentage) / 100);
            const safeRem = round2(s.current_balance - drawn);
            return `
              <div class="slider-item" data-acc-slider-box="${s.account_id}">
                <div class="slider-item-head">
                  <span class="slider-item-title">
                    <span>${escapeHtml(s.account_name)}</span>
                    <span class="badge badge-neutral" style="font-size:0.68rem;">${escapeHtml(s.account_type_label)}</span>
                  </span>
                  <span class="num" style="font-weight:800;color:var(--brand-accent);" data-acc-pct-label="${s.account_id}">${s.percentage}%</span>
                </div>
                <input
                  type="range"
                  class="range-slider"
                  min="0"
                  max="100"
                  step="5"
                  value="${s.percentage}"
                  data-acc-slider="${s.account_id}"
                  aria-label="Persentase dari ${escapeHtml(s.account_name)}"
                  ${isClosed || s.current_balance <= 0 ? "disabled" : ""}
                />
                <div class="slider-item-meta">
                  <span>Tarik ke budget: <strong class="num" data-acc-drawn="${s.account_id}">${formatRupiah(drawn)}</strong></span>
                  <span>Sisa saldo aman: <strong class="num text-pos" data-acc-safe="${s.account_id}">${formatRupiah(safeRem)}</strong></span>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="callout">Belum ada akun dompet aktif dengan saldo. Tambahkan rekening dulu di menu <b>Dompet</b> atau pakai mode <b>Target Manual</b>.</div>`;

    const catSlidersHtml = categories
      .map((c) => {
        const allocAmt = round2((totalMonthly * c.percentage) / 100);
        const dailyAmt = round2(allocAmt / daysInMonth);
        return `
          <div class="slider-item" data-cat-slider-box="${c.category_id}">
            <div class="slider-item-head">
              <span class="slider-item-title">
                <span class="slider-swatch" style="background:${c.color}"></span>
                <span>${escapeHtml(c.category_name)}</span>
              </span>
              <span class="num" style="font-weight:800;" data-cat-pct-label="${c.category_id}">${c.percentage}%</span>
            </div>
            <input
              type="range"
              class="range-slider"
              min="0"
              max="100"
              step="1"
              value="${c.percentage}"
              data-cat-slider="${c.category_id}"
              aria-label="Persentase alokasi ${escapeHtml(c.category_name)}"
              ${isClosed ? "disabled" : ""}
            />
            <div class="slider-item-meta">
              <span>Bulanan: <strong class="num" data-cat-monthly="${c.category_id}">${formatRupiah(allocAmt)}</strong></span>
              <span>Harian: <strong class="num" data-cat-daily="${c.category_id}">${formatRupiah(dailyAmt)}/hari</strong></span>
              ${c.spent_amount > 0 ? `<span class="text-muted">Terpakai: <strong class="num">${formatRupiah(c.spent_amount)}</strong></span>` : ""}
            </div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="planner-grid" id="${idPrefix}-root">
        <div style="display:flex;flex-direction:column;gap:16px;min-width:0;">
          <!-- 1. Sumber Budget -->
          <section class="card">
            <div class="card-title-row">
              <div>
                <h2>1. Sumber Budget ${escapeHtml(data.month_label)}</h2>
                <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">
                  Tentukan nominal manual atau tarik persentase dari saldo akun yang ada.
                </p>
              </div>
              <span class="badge ${isClosed ? "badge-neutral" : "badge-teal"}">${daysInMonth} hari</span>
            </div>

            ${isClosed ? '<div class="callout callout-warn" style="margin-bottom:12px;">Periode ini sudah ditutup. Buka periode di Dashboard (Analitik & Reward) bila ingin mengubah rencana budget.</div>' : ""}

            <div class="source-mode-tabs" role="tablist">
              <button type="button" class="source-mode-btn ${fundingMode === "manual" ? "is-active" : ""}" data-src-mode="manual" id="${idPrefix}-mode-manual">
                Target Manual
              </button>
              <button type="button" class="source-mode-btn ${fundingMode === "accounts" ? "is-active" : ""}" data-src-mode="accounts" id="${idPrefix}-mode-accounts">
                Tarik dari Saldo Akun
              </button>
            </div>

            <div id="${idPrefix}-manual-panel" ${fundingMode === "manual" ? "" : "hidden"}>
              <div class="form-grid">
                <div class="field">
                  <label for="${idPrefix}-monthly-input">Target Budget Bulanan (Rp)</label>
                  <input id="${idPrefix}-monthly-input" type="text" class="input num" inputmode="decimal" data-nominal value="${manualMonthly > 0 ? formatNominalInputValue(manualMonthly) : ""}" placeholder="Contoh: 3.000.000" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-daily-input">Budget Dasar Harian (Rp)</label>
                  <input id="${idPrefix}-daily-input" type="text" class="input num" inputmode="decimal" data-nominal value="${activeDaily > 0 ? formatNominalInputValue(activeDaily) : ""}" placeholder="Contoh: 100.000" ${isClosed ? "disabled" : ""} />
                </div>
              </div>
            </div>

            <div id="${idPrefix}-accounts-panel" ${fundingMode === "accounts" ? "" : "hidden"}>
              <div class="list-stack">${accountsSlidersHtml}</div>
            </div>

            <div class="callout callout-ok" style="margin-top:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
              <div>
                <div style="font-size:0.75rem;font-weight:700;opacity:0.85;">Total Budget Terbentuk</div>
                <div class="num" style="font-size:1.2rem;font-weight:800;" id="${idPrefix}-total-formed">${formatRupiah(totalMonthly)}</div>
              </div>
              <div style="text-align:right;">
                <div style="font-size:0.75rem;font-weight:700;opacity:0.85;">Jatah Harian Otomatis</div>
                <div class="num" style="font-size:1.05rem;font-weight:800;" id="${idPrefix}-daily-formed">${formatRupiah(activeDaily)}/hari</div>
              </div>
            </div>
          </section>

          <!-- 2. Alokasi Kategori dengan Slider Live -->
          <section class="card">
            <div class="card-title-row">
              <div>
                <h2>2. Bagi Porsi Kategori (Live Slider)</h2>
                <p class="text-muted" style="font-size:0.8rem;margin-top:2px;">
                  Geser persentase atau klik preset cepat untuk langsung membagi jatah bulanan & harian.
                </p>
              </div>
              <span class="badge ${totalPct > 100 ? "badge-red" : totalPct === 100 ? "badge-green" : "badge-teal"}" id="${idPrefix}-alloc-total-badge">
                Total ${totalPct}%
              </span>
            </div>

            <div class="preset-row">
              <span class="text-muted" style="font-size:0.74rem;font-weight:700;">Preset cepat:</span>
              <button type="button" class="chip" data-preset="balanced_50_30_20" ${isClosed ? "disabled" : ""}>50/30/20 Seimbang</button>
              <button type="button" class="chip" data-preset="frugal" ${isClosed ? "disabled" : ""}>Mode Hemat</button>
              <button type="button" class="chip" data-preset="history" ${isClosed ? "disabled" : ""}>Rekomendasi Riwayat</button>
              <button type="button" class="chip" data-preset="equal" ${isClosed ? "disabled" : ""}>Bagi Rata</button>
            </div>

            <div class="list-stack">${catSlidersHtml}</div>

            <!-- Aturan Lanjutan Rollover & Reward -->
            <details style="margin-top:14px;">
              <summary style="cursor:pointer;font-weight:700;font-size:0.84rem;color:var(--text-secondary);">
                Aturan Lanjutan Rollover & Reward (Opsional)
              </summary>
              <div class="form-grid-3" style="margin-top:12px;">
                <div class="field">
                  <label for="${idPrefix}-sav-pct">Tabungan Sisa (%)</label>
                  <input id="${idPrefix}-sav-pct" type="number" class="input num" min="0" max="100" value="${period.savings_percentage}" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-rew-pct">Porsi Reward (%)</label>
                  <input id="${idPrefix}-rew-pct" type="number" class="input num" min="0" max="100" value="${period.reward_percentage}" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-buf-pct">Cadangan (%)</label>
                  <input id="${idPrefix}-buf-pct" type="number" class="input num" min="0" max="100" value="${period.next_month_buffer_percentage}" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-max-rew">Maks Reward (Rp)</label>
                  <input id="${idPrefix}-max-rew" type="text" class="input num" inputmode="decimal" data-nominal value="${hasSavedPeriod ? formatNominalInputValue(period.maximum_reward) : ""}" placeholder="Contoh: 100.000" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-roll-rel">Pelepasan Rollover (%)</label>
                  <input id="${idPrefix}-roll-rel" type="number" class="input num" min="0" max="100" value="${period.rollover_release_percentage}" ${isClosed ? "disabled" : ""} />
                </div>
                <div class="field">
                  <label for="${idPrefix}-roll-cap">Batas Rollover Harian (kosong=bebas)</label>
                  <input id="${idPrefix}-roll-cap" type="text" class="input num" inputmode="decimal" data-nominal value="${hasSavedPeriod && period.max_daily_rollover_cap ? formatNominalInputValue(period.max_daily_rollover_cap, { keepZero: false }) : ""}" placeholder="Contoh: 150.000" ${isClosed ? "disabled" : ""} />
                </div>
              </div>
            </details>

            <div class="form-actions">
              <button type="button" class="btn btn-primary" id="${idPrefix}-btn-save" ${isClosed ? "disabled" : ""}>
                Simpan Rencana Budget
              </button>
            </div>
          </section>
        </div>

        <!-- Kolom Kanan: Preview Donut Live -->
        <div class="planner-donut-col">
          <section class="card">
            <div class="card-title-row">
              <h3>Visualisasi Alokasi</h3>
              <span class="text-muted" style="font-size:0.75rem;">Update real-time</span>
            </div>
            <div id="${idPrefix}-donut-slot"></div>
          </section>
        </div>
      </div>
    `;
  }

  function syncLiveVisuals() {
    const totalMonthly = getActiveMonthlyBudget();
    const activeDaily = getActiveDailyBudget();
    const totalPct = categories.reduce((sum, c) => sum + c.percentage, 0);

    const totalFormedEl = container.querySelector(`#${idPrefix}-total-formed`);
    const dailyFormedEl = container.querySelector(`#${idPrefix}-daily-formed`);
    if (totalFormedEl) totalFormedEl.textContent = formatRupiah(totalMonthly);
    if (dailyFormedEl) dailyFormedEl.textContent = `${formatRupiah(activeDaily)}/hari`;

    if (!dailyEditedManually) {
      const dailyInp = container.querySelector(`#${idPrefix}-daily-input`);
      if (dailyInp) dailyInp.value = activeDaily > 0 ? formatNominalInputValue(activeDaily) : "";
    }

    // Update label sumber akun
    sources.forEach((s) => {
      const drawn = round2((Math.max(0, s.current_balance) * s.percentage) / 100);
      const safeRem = round2(s.current_balance - drawn);
      const pctEl = container.querySelector(`[data-acc-pct-label="${s.account_id}"]`);
      const drEl = container.querySelector(`[data-acc-drawn="${s.account_id}"]`);
      const sfEl = container.querySelector(`[data-acc-safe="${s.account_id}"]`);
      if (pctEl) pctEl.textContent = `${s.percentage}%`;
      if (drEl) drEl.textContent = formatRupiah(drawn);
      if (sfEl) sfEl.textContent = formatRupiah(safeRem);
    });

    // Update label kategori
    categories.forEach((c) => {
      const allocAmt = round2((totalMonthly * c.percentage) / 100);
      const dailyAmt = round2(allocAmt / daysInMonth);
      const pctEl = container.querySelector(`[data-cat-pct-label="${c.category_id}"]`);
      const mEl = container.querySelector(`[data-cat-monthly="${c.category_id}"]`);
      const dEl = container.querySelector(`[data-cat-daily="${c.category_id}"]`);
      if (pctEl) pctEl.textContent = `${c.percentage}%`;
      if (mEl) mEl.textContent = formatRupiah(allocAmt);
      if (dEl) dEl.textContent = `${formatRupiah(dailyAmt)}/hari`;
    });

    // Update badge total %
    const badgeEl = container.querySelector(`#${idPrefix}-alloc-total-badge`);
    if (badgeEl) {
      badgeEl.textContent = totalPct > 100 ? `Total ${totalPct}% (Melebihi 100%)` : `Total ${totalPct}%`;
      badgeEl.className = `badge ${totalPct > 100 ? "badge-red" : totalPct === 100 ? "badge-green" : "badge-teal"}`;
    }

    const saveBtn = container.querySelector(`#${idPrefix}-btn-save`);
    if (saveBtn && !isClosed) {
      saveBtn.disabled = totalPct > 100 || totalMonthly <= 0;
    }

    renderAllocationDonutChart(container.querySelector(`#${idPrefix}-donut-slot`), categories, totalMonthly);
  }

  container.innerHTML = buildHtml();
  syncLiveVisuals();

  // Switch Mode Manual vs Tarik Saldo Akun
  container.querySelectorAll("[data-src-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      fundingMode = btn.dataset.srcMode === "accounts" ? "accounts" : "manual";
      container.querySelectorAll("[data-src-mode]").forEach((b) => {
        b.classList.toggle("is-active", b.dataset.srcMode === fundingMode);
      });
      const manPanel = container.querySelector(`#${idPrefix}-manual-panel`);
      const accPanel = container.querySelector(`#${idPrefix}-accounts-panel`);
      if (manPanel) manPanel.hidden = fundingMode !== "manual";
      if (accPanel) accPanel.hidden = fundingMode !== "accounts";
      dailyEditedManually = false;
      syncLiveVisuals();
    });
  });

  // Input manual bulanan & harian
  container.querySelector(`#${idPrefix}-monthly-input`)?.addEventListener("input", (ev) => {
    manualMonthly = parseNominal(ev.target.value) || 0;
    dailyEditedManually = false;
    syncLiveVisuals();
  });

  container.querySelector(`#${idPrefix}-daily-input`)?.addEventListener("input", (ev) => {
    dailyOverride = parseNominal(ev.target.value) || 0;
    dailyEditedManually = dailyOverride > 0;
    syncLiveVisuals();
  });

  // Slider sumber akun
  container.querySelectorAll("[data-acc-slider]").forEach((slider) => {
    slider.addEventListener("input", () => {
      const accId = Number(slider.dataset.accSlider);
      const item = sources.find((s) => s.account_id === accId);
      if (item) {
        item.percentage = Number(slider.value || 0);
        dailyEditedManually = false;
        syncLiveVisuals();
      }
    });
  });

  // Slider kategori
  container.querySelectorAll("[data-cat-slider]").forEach((slider) => {
    slider.addEventListener("input", () => {
      const catId = Number(slider.dataset.catSlider);
      const item = categories.find((c) => c.category_id === catId);
      if (item) {
        item.percentage = Number(slider.value || 0);
        syncLiveVisuals();
      }
    });
  });

  // Preset rekomendasi cepat
  container.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.preset;
      const presetEntry = presets[key] || {};
      const presetMap = presetEntry.percentages || presetEntry;
      categories.forEach((c) => {
        const nextPct = Number(presetMap[String(c.category_id)] ?? presetMap[c.category_id] ?? 0);
        c.percentage = nextPct;
        const slider = container.querySelector(`[data-cat-slider="${c.category_id}"]`);
        if (slider) slider.value = String(nextPct);
      });
      syncLiveVisuals();
      showToast(`Preset "${btn.textContent.trim()}" diterapkan. Klik Simpan kalau sudah pas.`, {
        type: "success",
        duration: 2400,
      });
    });
  });

  // Simpan ke backend
  container.querySelector(`#${idPrefix}-btn-save`)?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const totalMonthly = getActiveMonthlyBudget();
    const totalPct = categories.reduce((sum, c) => sum + c.percentage, 0);
    if (totalMonthly <= 0) {
      showToast("Target budget bulanan harus lebih dari Rp0.", { type: "error" });
      return;
    }
    if (totalPct > 100) {
      showToast("Total alokasi kategori melebihi 100%. Kurangi sebagian slider dulu ya.", { type: "error" });
      return;
    }

    const maxRewRaw = String(container.querySelector(`#${idPrefix}-max-rew`)?.value || "").trim();
    const rollCapRaw = String(container.querySelector(`#${idPrefix}-roll-cap`)?.value || "").trim();

    btn.disabled = true;
    const orig = btn.textContent;
    btn.textContent = "Menyimpan...";
    try {
      const body = {
        funding_mode: fundingMode,
        monthly_budget: totalMonthly,
        default_daily_budget: getActiveDailyBudget(),
        funding_sources: sources.map((s) => ({ account_id: s.account_id, percentage: s.percentage })),
        category_allocations: categories.map((c) => ({ category_id: c.category_id, percentage: c.percentage })),
        savings_percentage: Number(container.querySelector(`#${idPrefix}-sav-pct`)?.value ?? period.savings_percentage),
        reward_percentage: Number(container.querySelector(`#${idPrefix}-rew-pct`)?.value ?? period.reward_percentage),
        next_month_buffer_percentage: Number(
          container.querySelector(`#${idPrefix}-buf-pct`)?.value ?? period.next_month_buffer_percentage
        ),
        maximum_reward: maxRewRaw ? (parseNominal(maxRewRaw) ?? 0) : Number(period.maximum_reward || 100000),
        rollover_release_percentage: Number(
          container.querySelector(`#${idPrefix}-roll-rel`)?.value ?? period.rollover_release_percentage
        ),
        max_daily_rollover_cap: rollCapRaw ? (parseNominal(rollCapRaw) ?? 0) : 0,
        update_rollover_cap: true,
      };
      const res = await api.saveBudgetPlanner(data.year, data.month, body);
      showToast(res.message || "Rencana budget tersimpan.", { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message || "Gagal menyimpan rencana budget.", { type: "error" });
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });
}
