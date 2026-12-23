/* Atur Budget Bulanan (Cutoff Tanggal Mulai + Sumber Akun + Kategori Harian vs Budget Khusus) */

import { api } from "../api.js";
import {
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  parseNominal,
  showToast,
} from "../utils.js";

export async function renderBudgetPlanner(container, app, { idPrefix = "bp" } = {}) {
  if (!container) return;
  const { state } = app;
  const data = await api.getBudgetPlanner({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const period = data.period || {};
  const isClosed = Boolean(period.period_closed);
  const mm = String(data.month).padStart(2, "0");
  const minDate = `${data.year}-${mm}-01`;
  const maxDate = `${data.year}-${mm}-${String(data.days_in_month).padStart(2, "0")}`;

  let fundingMode = data.funding_mode === "accounts" ? "accounts" : "manual";
  let manualMonthly = Number(period.monthly_budget || 0);
  let manualDaily = Number(period.default_daily_budget || 0);
  let effStartDate = data.effective_start_date || period.effective_start_date || "";

  const srcList = (data.funding_sources || []).map((s) => ({ ...s }));
  const catList = (data.category_allocations || []).map((c) => ({
    ...c,
    budget_scope: c.budget_scope === "special" ? "special" : "daily",
  }));
  const rawPresets = data.presets;
  const presets = Array.isArray(rawPresets)
    ? rawPresets
    : Object.entries(rawPresets || {}).map(([key, val]) => ({ key, ...(val || {}) }));

  function calcActiveDays() {
    if (!effStartDate) return Number(data.days_in_month || 30);
    const parts = effStartDate.split("-");
    const dayNum = Number(parts[2] || 1);
    return Math.max(1, Number(data.days_in_month || 30) - dayNum + 1);
  }

  function freeBaseOfSource(s) {
    return Math.max(0, Number(s.available_free_balance ?? s.current_balance ?? 0));
  }

  function currentMonthlyTotal() {
    if (fundingMode === "accounts") {
      return srcList.reduce(
        (acc, s) => acc + freeBaseOfSource(s) * (Number(s.percentage || 0) / 100),
        0
      );
    }
    return manualMonthly;
  }

  function calcSpecialAllocated(monthlyTot) {
    return catList.reduce((acc, c) => {
      if (c.budget_scope !== "special") return acc;
      const pct = Number(c.percentage || 0);
      return acc + Math.round(((monthlyTot * pct) / 100) * 100) / 100;
    }, 0);
  }

  function currentDailyBase(dailyPool, activeDays) {
    const safePool = Math.max(0, dailyPool);
    if (fundingMode === "accounts") {
      return Math.round((safePool / Math.max(1, activeDays)) * 100) / 100;
    }
    return manualDaily > 0
      ? manualDaily
      : Math.round((safePool / Math.max(1, activeDays)) * 100) / 100;
  }

  const totalSpentThisMonth = catList.reduce((acc, c) => {
    const sp =
      c.budget_scope === "special"
        ? Number(c.spent_amount || 0)
        : Number(c.operational_spent_amount ?? c.spent_amount ?? 0);
    return acc + sp;
  }, 0);

  container.innerHTML = `
    <div class="card">
      <div class="card-title-row">
        <div>
          <h2>Atur Budget (${escapeHtml(data.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">
            Atur target bulanan, porsi kategori Harian vs Budget Khusus, dan jatah harian otomatis dari sisa kolam Harian.
          </p>
        </div>
        <span class="badge ${isClosed ? "badge-neutral" : data.period_exists ? "badge-green" : "badge-yellow"}">
          ${isClosed ? "Periode Tertutup" : data.period_exists ? "Aktif" : "Belum Diatur"}
        </span>
      </div>

      ${isClosed ? '<div class="callout" style="margin-bottom:12px;">Periode ini sudah ditutup. Buka kembali periode di tab Analitik untuk mengubah alokasi.</div>' : ""}

      <div class="form-grid" style="margin-bottom:14px;">
        <div class="field">
          <label for="${idPrefix}-eff-start">Mulai Efektif Periode (Cutoff)</label>
          <input id="${idPrefix}-eff-start" type="date" class="input" min="${minDate}" max="${maxDate}" value="${escapeHtml(effStartDate)}" ${isClosed ? "disabled" : ""} />
          <div class="form-hint" id="${idPrefix}-active-days-note">
            ${calcActiveDays()} hari aktif dari ${data.days_in_month} hari (kosong = tanggal 1).
          </div>
        </div>
        <div class="field">
          <label>Metode Target Bulanan</label>
          <div class="tabs-bar" role="group" aria-label="Metode sumber dana">
            <button type="button" class="tab-btn ${fundingMode === "manual" ? "is-active" : ""}" data-bp-mode="manual" ${isClosed ? "disabled" : ""}>Input Nominal</button>
            <button type="button" class="tab-btn ${fundingMode === "accounts" ? "is-active" : ""}" data-bp-mode="accounts" ${isClosed ? "disabled" : ""}>Tarik dari Dompet</button>
          </div>
        </div>
      </div>

      <div id="${idPrefix}-manual-box" ${fundingMode === "manual" ? "" : "hidden"} class="form-grid" style="margin-bottom:14px;">
        <div class="field">
          <label for="${idPrefix}-monthly">Total Budget Bulanan (Rp)</label>
          <input id="${idPrefix}-monthly" type="text" class="input num" inputmode="decimal" data-nominal value="${manualMonthly ? formatNominalInputValue(manualMonthly, { keepZero: false }) : ""}" placeholder="Contoh: 3.000.000" ${isClosed ? "disabled" : ""} />
        </div>
        <div class="field">
          <label for="${idPrefix}-daily">Jatah Harian (Rp, kosong = otomatis dari porsi Harian)</label>
          <input id="${idPrefix}-daily" type="text" class="input num" inputmode="decimal" data-nominal value="${manualDaily ? formatNominalInputValue(manualDaily, { keepZero: false }) : ""}" placeholder="Otomatis dari kolam Harian" ${isClosed ? "disabled" : ""} />
        </div>
      </div>

      <div id="${idPrefix}-auto-box" ${fundingMode === "accounts" ? "" : "hidden"} style="margin-bottom:14px;">
        ${
          srcList.length
            ? `<div class="list-stack" id="${idPrefix}-sources-list">
                ${srcList
                  .map((s, idx) => {
                    const freeAmt = freeBaseOfSource(s);
                    const subInfo = `Saldo tersedia: <strong class="num">${escapeHtml(s.available_free_balance_formatted || s.current_balance_formatted)}</strong>`;
                    return `
                  <div class="list-row bp-slider-row">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(s.account_name || s.name || "")} <span class="badge badge-neutral">${escapeHtml(s.account_type_label || "")}</span></div>
                      <div class="list-row-sub">${subInfo}</div>
                    </div>
                    <div class="bp-slider-controls">
                      <input type="range" class="slider-input" min="0" max="100" step="1" value="${Number(s.percentage || 0)}" data-bp-src-idx="${idx}" ${isClosed || freeAmt <= 0 ? "disabled" : ""} />
                      <span class="num bp-slider-pct" data-bp-src-pct="${idx}">${Number(s.percentage || 0)}%</span>
                      <span class="num bp-slider-amt" data-bp-src-amt="${idx}">${escapeHtml(s.drawn_amount_formatted)}</span>
                    </div>
                  </div>
                `;
                  })
                  .join("")}
              </div>`
            : `<div class="callout">Tambahkan akun rekening/dompet aktif di menu Dompet untuk mode Tarik dari Dompet.</div>`
        }
      </div>

      <div class="dash-summary-grid" id="${idPrefix}-summary-strip" style="margin-bottom:16px;"></div>

      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);">
        <div class="card-title-row" style="margin-bottom:8px;">
          <div>
            <h3>Alokasi Kategori <span id="${idPrefix}-cat-total-badge" class="badge badge-neutral">Total 0%</span></h3>
            <p class="text-muted" style="font-size:0.76rem;margin:2px 0 0;">
              Pilih <b>Harian</b> untuk kategori yang memotong jatah harian, atau <b>Khusus</b> untuk pengeluaran terpisah yang tetap memotong saldo dompet dan alokasi kategorinya.
            </p>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${presets
              .map(
                (pr) =>
                  `<button type="button" class="btn btn-ghost btn-xs" data-bp-preset="${escapeHtml(pr.key)}" ${isClosed ? "disabled" : ""}>${escapeHtml(pr.label)}</button>`
              )
              .join("")}
            <button type="button" class="btn btn-subtle btn-xs" id="${idPrefix}-toggle-new-cat" ${isClosed ? "disabled" : ""}>+ Tambah Kategori</button>
          </div>
        </div>

        <form id="${idPrefix}-inline-cat-form" style="display:flex;gap:8px;align-items:center;margin-bottom:10px;flex-wrap:wrap;" hidden>
          <input id="${idPrefix}-inline-cat-name" type="text" class="input" style="flex:1;min-width:180px;" placeholder="Nama kategori baru (misal: Relationship, Kopi)" required />
          <select id="${idPrefix}-inline-cat-scope" class="select" style="min-width:150px;" aria-label="Tipe budget kategori baru">
            <option value="daily">Harian</option>
            <option value="special">Budget Khusus</option>
          </select>
          <button type="submit" class="btn btn-primary btn-sm">Simpan Kategori</button>
          <button type="button" class="btn btn-subtle btn-sm" id="${idPrefix}-inline-cat-cancel">Batal</button>
        </form>

        <div class="list-stack" id="${idPrefix}-cat-sliders"></div>
      </div>

      <div class="form-actions" style="margin-top:16px;">
        <button type="button" class="btn btn-primary" id="${idPrefix}-save-btn" ${isClosed ? "disabled" : ""}>Simpan Rencana Budget</button>
      </div>
    </div>
  `;

  const effInput = container.querySelector(`#${idPrefix}-eff-start`);
  const activeDaysNote = container.querySelector(`#${idPrefix}-active-days-note`);
  const manualBox = container.querySelector(`#${idPrefix}-manual-box`);
  const autoBox = container.querySelector(`#${idPrefix}-auto-box`);
  const monthlyInput = container.querySelector(`#${idPrefix}-monthly`);
  const dailyInput = container.querySelector(`#${idPrefix}-daily`);
  const summaryStrip = container.querySelector(`#${idPrefix}-summary-strip`);
  const catBadge = container.querySelector(`#${idPrefix}-cat-total-badge`);
  const catSlidersEl = container.querySelector(`#${idPrefix}-cat-sliders`);

  function syncAutoDailyInput() {
    if (!dailyInput || dailyInput.dataset.touched) return;
    const activeDays = calcActiveDays();
    const monthlyTot = Math.round(currentMonthlyTotal() * 100) / 100;
    const specialTot = calcSpecialAllocated(monthlyTot);
    const dailyPool = Math.max(0, monthlyTot - specialTot);
    const autoDaily = Math.round((dailyPool / Math.max(1, activeDays)) * 100) / 100;
    dailyInput.value = autoDaily > 0 ? formatNominalInputValue(autoDaily, { keepZero: false }) : "";
    manualDaily = autoDaily;
  }

  function updateSummaryAndCatRows() {
    const activeDays = calcActiveDays();
    if (activeDaysNote) {
      activeDaysNote.textContent = `${activeDays} hari aktif dari ${data.days_in_month} hari (kosong = tanggal 1).`;
    }
    const monthlyTot = Math.round(currentMonthlyTotal() * 100) / 100;
    const specialTot = calcSpecialAllocated(monthlyTot);
    const specialCount = catList.filter((c) => c.budget_scope === "special").length;
    const dailyPool = Math.max(0, Math.round((monthlyTot - specialTot) * 100) / 100);
    const dailyBase = currentDailyBase(dailyPool, activeDays);
    const totalWallet = Number(
      app.state.meta?.accounts?.reduce((a, x) => a + Number(x.current_balance || 0), 0) || 0
    );
    const remainingBudgetMonth = Math.max(0, monthlyTot - totalSpentThisMonth);
    const freeMoney = Math.round((totalWallet - remainingBudgetMonth) * 100) / 100;

    if (summaryStrip) {
      summaryStrip.innerHTML = `
        <div class="compact-stat-box">
          <div class="compact-stat-label">Total Budget Bulanan</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(formatRupiah(monthlyTot))}</div>
          <div class="compact-stat-sub">${activeDays} hari aktif</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Porsi Budget Harian</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(formatRupiah(dailyPool))}</div>
          <div class="compact-stat-sub">Jatah ${escapeHtml(formatRupiah(dailyBase))}/hari</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Porsi Budget Khusus</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(formatRupiah(specialTot))}</div>
          <div class="compact-stat-sub">${specialCount} kategori khusus</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Sisa Uang Bebas</div>
          <div class="compact-stat-value num nowrap-val ${freeMoney < 0 ? "text-neg" : "text-pos"}">${escapeHtml(formatRupiah(freeMoney))}</div>
          <div class="compact-stat-sub">Total Dompet - Sisa Budget Bulan Ini</div>
        </div>
      `;
    }

    const totalPct = catList.reduce((acc, c) => acc + Number(c.percentage || 0), 0);
    if (catBadge) {
      catBadge.textContent = `Total ${totalPct}%`;
      catBadge.className = `badge ${totalPct === 100 ? "badge-green" : totalPct > 100 ? "badge-red" : "badge-yellow"}`;
    }

    catSlidersEl.querySelectorAll("[data-bp-cat-idx]").forEach((slider) => {
      const idx = Number(slider.dataset.bpCatIdx);
      const item = catList[idx];
      const pct = Number(item.percentage || 0);
      const alloc = Math.round(((monthlyTot * pct) / 100) * 100) / 100;
      const isSpecial = item.budget_scope === "special";
      const dailyCat = isSpecial ? 0 : Math.round((alloc / Math.max(1, activeDays)) * 100) / 100;
      const spentVal = isSpecial
        ? Number(item.spent_amount || 0)
        : Number(item.operational_spent_amount ?? item.spent_amount ?? 0);
      const pctEl = catSlidersEl.querySelector(`[data-bp-cat-pct="${idx}"]`);
      const amtEl = catSlidersEl.querySelector(`[data-bp-cat-amt="${idx}"]`);
      const subEl = catSlidersEl.querySelector(`[data-bp-cat-daily="${idx}"]`);
      if (pctEl) pctEl.textContent = `${pct}%`;
      if (amtEl) amtEl.textContent = formatRupiah(alloc);
      if (subEl) {
        subEl.textContent = isSpecial
          ? `Budget Khusus | Terpakai ${formatRupiah(spentVal)} dari ${formatRupiah(alloc)}`
          : `${formatRupiah(dailyCat)}/hari | Terpakai ${formatRupiah(spentVal)}`;
      }
    });
  }

  function renderCategoryRows() {
    catSlidersEl.innerHTML = catList
      .map((c, idx) => {
        const isSpecial = c.budget_scope === "special";
        return `
      <div class="list-row bp-slider-row">
        <div class="list-row-main">
          <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escapeHtml(c.category_name)}</span>
            <div class="scope-toggle-group" role="group" aria-label="Tipe budget ${escapeHtml(c.category_name)}">
              <button type="button" class="scope-toggle-btn ${!isSpecial ? "is-active" : ""}" data-bp-scope-idx="${idx}" data-bp-scope-val="daily" ${isClosed ? "disabled" : ""}>Harian</button>
              <button type="button" class="scope-toggle-btn is-special ${isSpecial ? "is-active" : ""}" data-bp-scope-idx="${idx}" data-bp-scope-val="special" ${isClosed ? "disabled" : ""}>Khusus</button>
            </div>
          </div>
          <div class="list-row-sub num" data-bp-cat-daily="${idx}">-</div>
        </div>
        <div class="bp-slider-controls">
          <input type="range" class="slider-input" min="0" max="100" step="1" value="${Number(c.percentage || 0)}" data-bp-cat-idx="${idx}" ${isClosed ? "disabled" : ""} />
          <span class="num bp-slider-pct" data-bp-cat-pct="${idx}">${Number(c.percentage || 0)}%</span>
          <span class="num bp-slider-amt" data-bp-cat-amt="${idx}">Rp0</span>
        </div>
      </div>
    `;
      })
      .join("");

    catSlidersEl.querySelectorAll("[data-bp-cat-idx]").forEach((slider) => {
      slider.addEventListener("input", () => {
        const idx = Number(slider.dataset.bpCatIdx);
        catList[idx].percentage = Number(slider.value || 0);
        syncAutoDailyInput();
        updateSummaryAndCatRows();
      });
    });

    catSlidersEl.querySelectorAll("[data-bp-scope-idx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.bpScopeIdx);
        const nextScope = btn.dataset.bpScopeVal === "special" ? "special" : "daily";
        const item = catList[idx];
        if (!item || item.budget_scope === nextScope) return;
        btn.disabled = true;
        try {
          await api.updateCategory(item.category_id, {
            name: item.category_name,
            is_active: true,
            budget_scope: nextScope,
          });
          item.budget_scope = nextScope;
          item.budget_scope_label = nextScope === "special" ? "Budget Khusus" : "Harian";
          if (dailyInput) delete dailyInput.dataset.touched;
          syncAutoDailyInput();
          renderCategoryRows();
          await app.refreshMeta();
          showToast(
            `Kategori '${item.category_name}' diubah ke ${nextScope === "special" ? "Budget Khusus" : "Harian"}.`,
            { type: "success" }
          );
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });

    updateSummaryAndCatRows();
  }

  renderCategoryRows();

  container.querySelectorAll("[data-bp-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      fundingMode = btn.dataset.bpMode;
      container.querySelectorAll("[data-bp-mode]").forEach((b) =>
        b.classList.toggle("is-active", b.dataset.bpMode === fundingMode)
      );
      manualBox.hidden = fundingMode !== "manual";
      autoBox.hidden = fundingMode !== "accounts";
      syncAutoDailyInput();
      updateSummaryAndCatRows();
    });
  });

  effInput?.addEventListener("change", () => {
    effStartDate = effInput.value || "";
    syncAutoDailyInput();
    updateSummaryAndCatRows();
  });

  monthlyInput?.addEventListener("input", () => {
    manualMonthly = parseNominal(monthlyInput.value) || 0;
    syncAutoDailyInput();
    updateSummaryAndCatRows();
  });

  dailyInput?.addEventListener("input", () => {
    dailyInput.dataset.touched = "1";
    manualDaily = parseNominal(dailyInput.value) || 0;
    updateSummaryAndCatRows();
  });

  container.querySelectorAll("[data-bp-src-idx]").forEach((slider) => {
    slider.addEventListener("input", () => {
      const idx = Number(slider.dataset.bpSrcIdx);
      const pct = Number(slider.value || 0);
      srcList[idx].percentage = pct;
      const amt = Math.round((freeBaseOfSource(srcList[idx]) * pct) / 100);
      const pctEl = container.querySelector(`[data-bp-src-pct="${idx}"]`);
      const amtEl = container.querySelector(`[data-bp-src-amt="${idx}"]`);
      if (pctEl) pctEl.textContent = `${pct}%`;
      if (amtEl) amtEl.textContent = formatRupiah(amt);
      syncAutoDailyInput();
      updateSummaryAndCatRows();
    });
  });

  container.querySelectorAll("[data-bp-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = presets.find((p) => p.key === btn.dataset.bpPreset);
      if (!preset) return;
      const pctMap = preset.percentages || preset.weights || {};
      catList.forEach((c) => {
        const byId = String(c.category_id);
        const lower = String(c.category_name || "").toLowerCase();
        if (Object.prototype.hasOwnProperty.call(pctMap, byId)) {
          c.percentage = Number(pctMap[byId] || 0);
        } else if (Object.prototype.hasOwnProperty.call(pctMap, lower)) {
          c.percentage = Number(pctMap[lower] || 0);
        }
      });
      syncAutoDailyInput();
      renderCategoryRows();
      showToast(`Preset "${preset.label}" diterapkan.`, { type: "info" });
    });
  });

  const inlineCatForm = container.querySelector(`#${idPrefix}-inline-cat-form`);
  const inlineCatInput = container.querySelector(`#${idPrefix}-inline-cat-name`);
  const inlineCatScope = container.querySelector(`#${idPrefix}-inline-cat-scope`);
  container.querySelector(`#${idPrefix}-toggle-new-cat`)?.addEventListener("click", () => {
    inlineCatForm.hidden = !inlineCatForm.hidden;
    if (!inlineCatForm.hidden) inlineCatInput?.focus();
  });
  container.querySelector(`#${idPrefix}-inline-cat-cancel`)?.addEventListener("click", () => {
    inlineCatForm.hidden = true;
  });
  inlineCatForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = (inlineCatInput?.value || "").trim();
    const budgetScope = inlineCatScope?.value === "special" ? "special" : "daily";
    if (!name) return;
    const submitBtn = inlineCatForm.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      const res = await api.createCategory({ name, budget_scope: budgetScope });
      const createdCat = res.category;
      if (createdCat && !catList.some((c) => c.category_id === createdCat.id)) {
        catList.push({
          category_id: createdCat.id,
          category_name: createdCat.name,
          budget_scope: createdCat.budget_scope === "special" ? "special" : "daily",
          budget_scope_label: createdCat.budget_scope === "special" ? "Budget Khusus" : "Harian",
          percentage: 0,
          allocated_amount: 0,
          daily_amount: 0,
          operational_spent_amount: 0,
          spent_amount: 0,
          remaining_amount: 0,
        });
      }
      inlineCatInput.value = "";
      if (inlineCatScope) inlineCatScope.value = "daily";
      inlineCatForm.hidden = true;
      renderCategoryRows();
      await app.refreshMeta();
      showToast(res.message || `Kategori '${name}' ditambahkan.`, { type: "success" });
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      submitBtn.disabled = false;
    }
  });

  container.querySelector(`#${idPrefix}-save-btn`)?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const monthlyVal = Math.round(currentMonthlyTotal() * 100) / 100;
    const dailyTouched = Boolean(dailyInput && dailyInput.dataset.touched);
    const dailyVal = dailyTouched ? (parseNominal(dailyInput.value) || 0) : undefined;
    if (monthlyVal <= 0) {
      showToast("Target budget bulanan wajib lebih dari Rp0.", { type: "error" });
      return;
    }
    btn.disabled = true;
    try {
      const res = await api.saveBudgetPlanner(data.year, data.month, {
        funding_mode: fundingMode,
        monthly_budget: fundingMode === "manual" ? monthlyVal : undefined,
        default_daily_budget: fundingMode === "manual" && dailyVal && dailyVal > 0 ? dailyVal : undefined,
        funding_sources:
          fundingMode === "accounts"
            ? srcList.map((s) => ({ account_id: s.account_id, percentage: Number(s.percentage || 0) }))
            : undefined,
        category_allocations: catList.map((c) => ({
          category_id: c.category_id,
          percentage: Number(c.percentage || 0),
        })),
        effective_start_date: effStartDate || null,
        update_effective_start_date: true,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}
