/* Atur Budget Periode (Rentang Tanggal + Sumber Dompet + Kategori Harian vs Non-Harian) */

import { api } from "../api.js";
import {
  applyPrivacyMask,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  isPrivacyMode,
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
  let effEndDate = data.effective_end_date || period.effective_end_date || "";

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
    const sIso = effStartDate || minDate;
    const eIso = effEndDate || maxDate;
    const sMs = Date.parse(`${sIso}T12:00:00Z`);
    const eMs = Date.parse(`${eIso}T12:00:00Z`);
    if (!Number.isFinite(sMs) || !Number.isFinite(eMs) || eMs < sMs) return 1;
    return Math.max(1, Math.floor((eMs - sMs) / 86400000) + 1);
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

  function calcSpecialAllocated() {
    return catList.reduce((acc, c) => {
      if (c.budget_scope !== "special") return acc;
      return acc + Math.max(0, Number(c.allocated_amount || 0));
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

  container.innerHTML = `
    <div class="card">
      <div class="card-title-row">
        <div>
          <h2>Atur Budget (${escapeHtml(data.month_label)})</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin:2px 0 0;">
            Atur target Budget Harian, rentang periode bebas lintas bulan, dan batas opsional Non-Harian.
          </p>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-subtle btn-sm" id="${idPrefix}-start-new-period">+ Mulai Periode Baru</button>
          <span class="badge ${isClosed ? "badge-neutral" : data.period_exists ? "badge-green" : "badge-yellow"}">
            ${isClosed ? "Periode Terkunci" : data.period_exists ? "Aktif" : "Belum Diatur"}
          </span>
        </div>
      </div>

      ${isClosed ? '<div class="callout" style="margin-bottom:12px;">Periode ini sudah dikunci. Buka kembali lewat tombol Buka Kunci Periode di bagian bawah halaman ini untuk mengubah pembagian.</div>' : ""}

      <div class="form-grid" style="margin-bottom:14px;">
        <div class="field">
          <label for="${idPrefix}-eff-start">Mulai Periode (Opsional)</label>
          <input id="${idPrefix}-eff-start" type="date" class="input" value="${escapeHtml(effStartDate)}" ${isClosed ? "disabled" : ""} />
        </div>
        <div class="field">
          <label for="${idPrefix}-eff-end">Akhir Periode (Opsional)</label>
          <input id="${idPrefix}-eff-end" type="date" class="input" ${effStartDate ? `min="${escapeHtml(effStartDate)}"` : ""} value="${escapeHtml(effEndDate)}" ${isClosed ? "disabled" : ""} />
        </div>
        <div class="field field-full" style="margin-top:-6px;">
          <div class="form-hint" id="${idPrefix}-active-days-note">
            ${calcActiveDays()} hari aktif (kosong = tanggal 1 sampai akhir bulan; bebas lintas bulan).
          </div>
        </div>
        <div class="field field-full">
          <label>Metode Target Periode</label>
          <div class="tabs-bar" role="group" aria-label="Metode sumber dana">
            <button type="button" class="tab-btn ${fundingMode === "manual" ? "is-active" : ""}" data-bp-mode="manual" ${isClosed ? "disabled" : ""}>Input Nominal</button>
            <button type="button" class="tab-btn ${fundingMode === "accounts" ? "is-active" : ""}" data-bp-mode="accounts" ${isClosed ? "disabled" : ""}>Tarik dari Dompet</button>
          </div>
        </div>
      </div>

      <div id="${idPrefix}-manual-box" ${fundingMode === "manual" ? "" : "hidden"} class="form-grid" style="margin-bottom:14px;">
        <div class="field">
          <label for="${idPrefix}-monthly">Total Budget Harian Periode (Rp)</label>
          <input id="${idPrefix}-monthly" type="text" class="input num" inputmode="decimal" data-nominal value="${manualMonthly ? formatNominalInputValue(manualMonthly, { keepZero: false }) : ""}" placeholder="Contoh: 3.000.000" ${isClosed ? "disabled" : ""} />
        </div>
        <div class="field">
          <label for="${idPrefix}-daily">Jatah Harian (Rp, kosong = otomatis dari Budget Harian)</label>
          <input id="${idPrefix}-daily" type="text" class="input num" inputmode="decimal" data-nominal value="${manualDaily ? formatNominalInputValue(manualDaily, { keepZero: false }) : ""}" placeholder="Otomatis dari Budget Harian" ${isClosed ? "disabled" : ""} />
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

      <div class="dash-summary-grid bp-summary-strip" id="${idPrefix}-summary-strip" style="margin-bottom:16px;"></div>

      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);">
        <div class="card-title-row" style="margin-bottom:8px;">
          <div>
            <h3>Pembagian Harian <span id="${idPrefix}-cat-total-badge" class="badge badge-neutral">Total 0%</span></h3>
            <p class="text-muted" style="font-size:var(--fs-caption);margin:2px 0 0;">
              Geser persentase (0-100%) untuk kategori <b>Harian</b> yang memotong jatah harian Kalender.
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
          <select id="${idPrefix}-inline-cat-scope" class="select" style="min-width:150px;" aria-label="Jenis kategori baru">
            <option value="daily">Harian</option>
            <option value="special">Non-Harian</option>
          </select>
          <button type="submit" class="btn btn-primary btn-sm">Simpan Kategori</button>
          <button type="button" class="btn btn-subtle btn-sm" id="${idPrefix}-inline-cat-cancel">Batal</button>
        </form>

        <div class="list-stack" id="${idPrefix}-cat-sliders"></div>
      </div>

      <div style="margin-top:18px;padding-top:14px;border-top:1px solid var(--border-subtle);">
        <div class="card-title-row" style="margin-bottom:8px;">
          <div>
            <h3>Non-Harian (Nominal Bebas, Opsional) <span id="${idPrefix}-special-total-badge" class="badge badge-terracotta">Tanpa batas</span></h3>
            <p class="text-muted" style="font-size:var(--fs-caption);margin:2px 0 0;">
              Isi nominal Rupiah langsung (boleh 0 untuk tanpa batas kaku). Tidak memotong jatah harian Kalender dan tidak masuk hitungan 100% slider harian.
            </p>
          </div>
          <span id="${idPrefix}-free-cash-badge" class="badge badge-teal num nowrap-val">Uang Bebas: Rp0</span>
        </div>
        <div class="list-stack" id="${idPrefix}-special-cats"></div>
      </div>

      <div class="form-actions" style="margin-top:16px;">
        <button type="button" class="btn btn-primary" id="${idPrefix}-save-btn" ${isClosed ? "disabled" : ""}>Simpan Rencana Budget</button>
      </div>

      <div class="bp-close-period-section" id="${idPrefix}-close-period-section">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h3 class="bp-close-period-title">Kunci Periode (${escapeHtml(data.month_label)})</h3>
            <span class="badge ${isClosed ? "badge-neutral" : "badge-green"}">${isClosed ? "Terkunci" : "Terbuka"}</span>
          </div>
          <p class="bp-close-period-sub">
            ${isClosed ? "Periode ini sudah dikunci. Buka kembali jika perlu mengubah transaksi atau pembagian." : "Kunci transaksi periode ini setelah seluruh catatan selesai dicek."}
          </p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          ${data.can_close ? `<button type="button" class="btn btn-primary btn-sm" id="btn-close-period">Kunci Periode</button>` : ""}
          ${data.can_reopen ? `<button type="button" class="btn btn-subtle btn-sm" id="btn-reopen-period">Buka Kunci Periode</button>` : ""}
          ${
            !data.can_close && !data.can_reopen
              ? `<span class="text-muted" style="font-size:var(--fs-subhead);">Tombol Kunci Periode aktif setelah periode berakhir.</span>`
              : ""
          }
        </div>
      </div>
    </div>
  `;

  const effInput = container.querySelector(`#${idPrefix}-eff-start`);
  const effEndInput = container.querySelector(`#${idPrefix}-eff-end`);
  const activeDaysNote = container.querySelector(`#${idPrefix}-active-days-note`);
  const manualBox = container.querySelector(`#${idPrefix}-manual-box`);
  const autoBox = container.querySelector(`#${idPrefix}-auto-box`);
  const monthlyInput = container.querySelector(`#${idPrefix}-monthly`);
  const dailyInput = container.querySelector(`#${idPrefix}-daily`);
  const summaryStrip = container.querySelector(`#${idPrefix}-summary-strip`);
  const catBadge = container.querySelector(`#${idPrefix}-cat-total-badge`);
  const specialBadge = container.querySelector(`#${idPrefix}-special-total-badge`);
  const freeCashBadge = container.querySelector(`#${idPrefix}-free-cash-badge`);
  const catSlidersEl = container.querySelector(`#${idPrefix}-cat-sliders`);
  const specialCatsEl = container.querySelector(`#${idPrefix}-special-cats`);

  function syncAutoDailyInput() {
    if (!dailyInput || dailyInput.dataset.touched) return;
    const activeDays = calcActiveDays();
    const monthlyTot = Math.round(currentMonthlyTotal() * 100) / 100;
    const autoDaily = Math.round((monthlyTot / Math.max(1, activeDays)) * 100) / 100;
    dailyInput.value = autoDaily > 0 ? formatNominalInputValue(autoDaily, { keepZero: false }) : "";
    manualDaily = autoDaily;
  }

  function updateSummaryAndCatRows() {
    const activeDays = calcActiveDays();
    if (activeDaysNote) {
      activeDaysNote.textContent = `${activeDays} hari aktif (kosong = tanggal 1 sampai akhir bulan; bebas lintas bulan).`;
    }
    const monthlyTot = Math.round(currentMonthlyTotal() * 100) / 100;
    const specialTot = Math.round(calcSpecialAllocated() * 100) / 100;
    const specialCount = catList.filter((c) => c.budget_scope === "special").length;
    const dailyPool = Math.max(0, monthlyTot);
    const dailyBase = currentDailyBase(dailyPool, activeDays);
    const liquidFromCash = Number(data.cash_three_layers?.cash_runway?.liquid_cash);
    const totalWallet = Number.isFinite(liquidFromCash)
      ? liquidFromCash
      : Number(
          (app.state.meta?.accounts || [])
            .filter((x) => x.is_active !== false && ["bank", "ewallet", "cash"].includes(x.account_type))
            .reduce((a, x) => a + Number(x.current_balance || 0), 0)
        );
    const dailySpentThisMonth = catList.reduce((acc, c) => {
      if (c.budget_scope === "special") return acc;
      return acc + Number(c.operational_spent_amount ?? c.spent_amount ?? 0);
    }, 0);
    const nonDailyRemaining = catList.reduce((acc, c) => {
      if (c.budget_scope !== "special") return acc;
      const alloc = Math.max(0, Number(c.allocated_amount || 0));
      if (alloc <= 0) return acc;
      const spent = Math.max(0, Number(c.spent_amount || 0));
      return acc + Math.max(0, alloc - spent);
    }, 0);
    const remainingBudgetMonth = Math.max(0, monthlyTot - dailySpentThisMonth);
    const freeMoney = Math.round((totalWallet - remainingBudgetMonth - nonDailyRemaining) * 100) / 100;

    if (summaryStrip) {
      summaryStrip.innerHTML = `
        <div class="compact-stat-box">
          <div class="compact-stat-label">Total Budget Periode</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(formatRupiah(monthlyTot))}</div>
          <div class="compact-stat-sub">${activeDays} hari aktif</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Porsi Harian</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(formatRupiah(dailyPool))}</div>
          <div class="compact-stat-sub">Jatah ${escapeHtml(formatRupiah(dailyBase))}/hari</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Batas Non-Harian</div>
          <div class="compact-stat-value num nowrap-val">${escapeHtml(specialTot > 0 ? formatRupiah(specialTot) : "Tanpa batas")}</div>
          <div class="compact-stat-sub">${specialCount} kategori Non-Harian</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Uang Bebas</div>
          <div class="compact-stat-value num nowrap-val ${freeMoney < 0 ? "text-neg" : "text-pos"}">${escapeHtml(formatRupiah(freeMoney))}</div>
          <div class="compact-stat-sub">Dompet dikurangi sisa Harian & Non-Harian</div>
        </div>
      `;
    }

    const totalPct = catList.reduce(
      (acc, c) => acc + (c.budget_scope === "special" ? 0 : Number(c.percentage || 0)),
      0
    );
    if (catBadge) {
      catBadge.textContent = `Total ${totalPct}%`;
      catBadge.className = `badge ${totalPct === 100 ? "badge-green" : totalPct > 100 ? "badge-red" : "badge-yellow"}`;
    }
    if (specialBadge) {
      specialBadge.textContent = specialTot > 0 ? formatRupiah(specialTot) : "Tanpa batas";
    }
    if (freeCashBadge) {
      freeCashBadge.textContent = `Uang Bebas: ${formatRupiah(freeMoney)}`;
      freeCashBadge.className = `badge ${freeMoney < 0 ? "badge-red" : "badge-teal"} num nowrap-val`;
    }

    catSlidersEl.querySelectorAll("[data-bp-cat-idx]").forEach((slider) => {
      const idx = Number(slider.dataset.bpCatIdx);
      const item = catList[idx];
      if (!item) return;
      const pct = Number(item.percentage || 0);
      const alloc = Math.round(((monthlyTot * pct) / 100) * 100) / 100;
      const dailyCat = Math.round((alloc / Math.max(1, activeDays)) * 100) / 100;
      const spentVal = Number(item.spent_amount ?? item.operational_spent_amount ?? 0);
      const pctEl = catSlidersEl.querySelector(`[data-bp-cat-pct="${idx}"]`);
      const amtEl = catSlidersEl.querySelector(`[data-bp-cat-amt="${idx}"]`);
      const subEl = catSlidersEl.querySelector(`[data-bp-cat-daily="${idx}"]`);
      if (pctEl) pctEl.textContent = `${pct}%`;
      if (amtEl) amtEl.textContent = formatRupiah(alloc);
      if (subEl) {
        subEl.textContent = `${formatRupiah(dailyCat)}/hari | Terpakai ${formatRupiah(spentVal)}`;
      }
    });

    if (specialCatsEl) {
      specialCatsEl.querySelectorAll("[data-bp-special-sub]").forEach((subEl) => {
        const idx = Number(subEl.dataset.bpSpecialSub);
        const item = catList[idx];
        if (!item) return;
        const alloc = Math.max(0, Number(item.allocated_amount || 0));
        const spentVal = Number(item.spent_amount || 0);
        subEl.textContent =
          alloc > 0
            ? `Terpakai ${formatRupiah(spentVal)} dari ${formatRupiah(alloc)}`
            : `Terpakai ${formatRupiah(spentVal)} (fleksibel tanpa batas kaku)`;

        const statusEl = specialCatsEl.querySelector(`[data-bp-special-status="${idx}"]`);
        if (statusEl) {
          if (alloc <= 0) {
            statusEl.className = "badge badge-neutral";
            statusEl.textContent = "Tanpa batas";
          } else if (spentVal > alloc) {
            statusEl.className = "badge badge-red num nowrap-val";
            statusEl.textContent = `Lewat ${formatRupiah(spentVal - alloc)}`;
          } else {
            statusEl.className = "badge badge-green num nowrap-val";
            statusEl.textContent = `Sisa ${formatRupiah(alloc - spentVal)}`;
          }
        }

        const fillEl = specialCatsEl.querySelector(`[data-bp-special-bar="${idx}"]`);
        if (fillEl) {
          const pctBar = alloc > 0 ? Math.min(100, (spentVal / alloc) * 100) : (spentVal > 0 ? 100 : 0);
          fillEl.style.width = `${pctBar.toFixed(1)}%`;
          fillEl.className = `cat-thin-fill ${alloc > 0 && spentVal > alloc ? "is-over" : alloc > 0 && pctBar >= 85 ? "is-tight" : "is-nondaily"}`;
        }
      });
    }
    if (isPrivacyMode()) {
      applyPrivacyMask(container);
    }
  }

  function bindScopeToggleButtons(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll("[data-bp-scope-idx]").forEach((btn) => {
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
          item.budget_scope_label = nextScope === "special" ? "Non-Harian" : "Harian";
          if (nextScope === "special") {
            item.percentage = 0;
          } else {
            item.allocated_amount = 0;
          }
          if (dailyInput) delete dailyInput.dataset.touched;
          syncAutoDailyInput();
          renderCategoryRows();
          await app.refreshMeta();
          showToast(
            `Kategori '${item.category_name}' diubah ke ${nextScope === "special" ? "Non-Harian" : "Harian"}.`,
            { type: "success" }
          );
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });
  }

  function renderCategoryRows() {
    const dailyItems = [];
    const specialItems = [];
    catList.forEach((c, idx) => {
      if (c.budget_scope === "special") specialItems.push({ c, idx });
      else dailyItems.push({ c, idx });
    });

    catSlidersEl.innerHTML = dailyItems.length
      ? dailyItems
          .map(
            ({ c, idx }) => `
      <div class="list-row bp-slider-row">
        <div class="list-row-main">
          <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escapeHtml(c.category_name)}</span>
            <div class="scope-toggle-group" role="group" aria-label="Jenis kategori ${escapeHtml(c.category_name)}">
              <button type="button" class="scope-toggle-btn is-active" data-bp-scope-idx="${idx}" data-bp-scope-val="daily" ${isClosed ? "disabled" : ""}>Harian</button>
              <button type="button" class="scope-toggle-btn is-special" data-bp-scope-idx="${idx}" data-bp-scope-val="special" ${isClosed ? "disabled" : ""}>Non-Harian</button>
            </div>
          </div>
          <div class="list-row-sub num" data-bp-cat-daily="${idx}">-</div>
        </div>
        <div class="bp-slider-controls">
          <input type="range" class="slider-input" min="0" max="100" step="1" value="${Number(c.percentage || 0)}" data-bp-cat-idx="${idx}" aria-label="Persentase rencana ${escapeHtml(c.category_name)}" ${isClosed ? "disabled" : ""} />
          <span class="num bp-slider-pct" data-bp-cat-pct="${idx}">${Number(c.percentage || 0)}%</span>
          <span class="num bp-slider-amt" data-bp-cat-amt="${idx}">Rp0</span>
        </div>
      </div>
    `
          )
          .join("")
      : `<div class="callout">Belum ada kategori Harian aktif. Tambahkan kategori atau ubah salah satu kategori Non-Harian ke Harian.</div>`;

    if (specialCatsEl) {
      specialCatsEl.innerHTML = specialItems.length
        ? specialItems
            .map(({ c, idx }) => {
              const allocVal = Math.max(0, Number(c.allocated_amount || 0));
              const inputId = `${idPrefix}-special-amt-${c.category_id}`;
              return `
      <div class="list-row bp-slider-row">
        <div class="list-row-main">
          <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${escapeHtml(c.category_name)}</span>
            <div class="scope-toggle-group" role="group" aria-label="Jenis kategori ${escapeHtml(c.category_name)}">
              <button type="button" class="scope-toggle-btn" data-bp-scope-idx="${idx}" data-bp-scope-val="daily" ${isClosed ? "disabled" : ""}>Harian</button>
              <button type="button" class="scope-toggle-btn is-special is-active" data-bp-scope-idx="${idx}" data-bp-scope-val="special" ${isClosed ? "disabled" : ""}>Non-Harian</button>
            </div>
            <span class="badge badge-neutral" data-bp-special-status="${idx}">Tanpa batas</span>
          </div>
          <div class="list-row-sub num" data-bp-special-sub="${idx}">-</div>
          <div class="bp-special-progress-row">
            <div class="cat-thin-track">
              <div class="cat-thin-fill is-nondaily" data-bp-special-bar="${idx}" style="width:0%;"></div>
            </div>
          </div>
        </div>
        <div class="bp-slider-controls" style="justify-content:flex-end;">
          <label class="visually-hidden" for="${inputId}">Batas Non-Harian ${escapeHtml(c.category_name)}</label>
          <input id="${inputId}" type="text" class="input num" style="max-width:190px;text-align:right;" inputmode="decimal" data-nominal data-bp-special-idx="${idx}" value="${allocVal > 0 ? escapeHtml(formatNominalInputValue(allocVal, { keepZero: false })) : ""}" placeholder="Tanpa batas / Rp0" ${isClosed ? "disabled" : ""} />
        </div>
      </div>
    `;
            })
            .join("")
        : `<div class="callout">Belum ada kategori Non-Harian. Klik <b>Non-Harian</b> pada kategori di atas atau tambah kategori baru bertipe Non-Harian.</div>`;
    }

    catSlidersEl.querySelectorAll("[data-bp-cat-idx]").forEach((slider) => {
      slider.addEventListener("input", () => {
        const idx = Number(slider.dataset.bpCatIdx);
        catList[idx].percentage = Number(slider.value || 0);
        syncAutoDailyInput();
        updateSummaryAndCatRows();
      });
    });

    specialCatsEl?.querySelectorAll("[data-bp-special-idx]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const idx = Number(inp.dataset.bpSpecialIdx);
        const parsed = parseNominal(inp.value);
        catList[idx].allocated_amount = parsed !== null && parsed > 0 ? parsed : 0;
        catList[idx].percentage = 0;
        updateSummaryAndCatRows();
      });
    });

    bindScopeToggleButtons(catSlidersEl);
    bindScopeToggleButtons(specialCatsEl);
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

  container.querySelector(`#${idPrefix}-start-new-period`)?.addEventListener("click", () => {
    app.openStartNewPeriod?.();
  });

  effInput?.addEventListener("change", () => {
    effStartDate = effInput.value || "";
    if (effEndInput) {
      if (effStartDate) effEndInput.min = effStartDate;
      else effEndInput.removeAttribute("min");
    }
    syncAutoDailyInput();
    updateSummaryAndCatRows();
  });

  effEndInput?.addEventListener("change", () => {
    effEndDate = effEndInput.value || "";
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
        if (c.budget_scope === "special") return;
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
      showToast(`Preset "${preset.label}" diterapkan ke kategori Harian.`, { type: "info" });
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
          budget_scope_label: createdCat.budget_scope === "special" ? "Non-Harian" : "Harian",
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
      showToast("Target budget periode wajib lebih dari Rp0.", { type: "error" });
      return;
    }
    if (effStartDate && effEndDate && effEndDate < effStartDate) {
      showToast("Akhir Periode tidak boleh lebih awal dari Mulai Periode.", { type: "error" });
      return;
    }
    const dailyTotalPct = catList.reduce(
      (acc, c) => acc + (c.budget_scope === "special" ? 0 : Number(c.percentage || 0)),
      0
    );
    if (dailyTotalPct > 100) {
      showToast(`Total pembagian kategori Harian maksimal 100% (saat ini ${dailyTotalPct}%).`, { type: "error" });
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
        category_allocations: catList.map((c) =>
          c.budget_scope === "special"
            ? {
                category_id: c.category_id,
                percentage: 0,
                allocated_amount: Math.max(0, Number(c.allocated_amount || 0)),
              }
            : {
                category_id: c.category_id,
                percentage: Number(c.percentage || 0),
              }
        ),
        effective_start_date: effStartDate || null,
        update_effective_start_date: true,
        effective_end_date: effEndDate || null,
        update_effective_end_date: true,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  container.querySelector("#btn-close-period")?.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: `Kunci periode ${data.month_label || ""}?`,
      message: "Transaksi pada periode yang terkunci tidak bisa diubah sebelum dibuka kembali.",
      okLabel: "Ya, Kunci Periode",
    });
    if (!ok) return;
    try {
      const res = await api.closePeriod(data.year, data.month, {
        confirmed: true,
        as_of_date: state.asOfDate,
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  container.querySelector("#btn-reopen-period")?.addEventListener("click", async () => {
    try {
      const res = await api.reopenPeriod(data.year, data.month);
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}
