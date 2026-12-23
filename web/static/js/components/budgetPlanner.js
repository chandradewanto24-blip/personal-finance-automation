/* Visual Budget Planner (Cutoff Tanggal Mulai + Sumber Akun + Pos Terkunci + Tambah Kategori + Slider Alokasi) */

import { api } from "../api.js";
import {
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  openDrawer,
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
  const catList = (data.category_allocations || []).map((c) => ({ ...c }));
  const lockedPockets = data.locked_pockets || [];
  const totalLockedNominal = Number(data.locked_pocket_total || 0);
  const rawPresets = data.presets;
  const presets = Array.isArray(rawPresets)
    ? rawPresets
    : Object.entries(rawPresets || {}).map(([key, val]) => ({ key, ...(val || {}) }));
  const accounts = state.meta?.accounts || [];
  const pocketTypes = state.meta?.locked_pocket_types || [
    { value: "savings_buffer", label: "Tabungan / Buffer" },
    { value: "routine_obligation", label: "Kewajiban Rutin" },
    { value: "other", label: "Lainnya" },
  ];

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

  function currentDailyBase(monthlyTot, activeDays) {
    if (fundingMode === "accounts") {
      return Math.round((monthlyTot / Math.max(1, activeDays)) * 100) / 100;
    }
    return manualDaily > 0 ? manualDaily : Math.round((monthlyTot / Math.max(1, activeDays)) * 100) / 100;
  }

  container.innerHTML = `
    <div class="card">
      <div class="card-title-row">
        <div>
          <h2>Visual Budget Planner (${escapeHtml(data.month_label)})</h2>
          <p class="text-muted" style="font-size:0.8rem;margin:2px 0 0;">
            Atur cutoff tanggal mulai, porsi dana, Pos Terkunci non-operasional, dan alokasi slider kategori.
          </p>
        </div>
        <span class="badge ${isClosed ? "badge-neutral" : data.period_exists ? "badge-green" : "badge-yellow"}">
          ${isClosed ? "Periode Tertutup" : data.period_exists ? "Aktif" : "Belum Diatur"}
        </span>
      </div>

      ${isClosed ? '<div class="callout" style="margin-bottom:12px;">Periode ini sudah ditutup. Buka kembali periode di Analitik & Reward untuk mengubah alokasi.</div>' : ""}

      <!-- 1. Cutoff Tanggal Mulai & Sumber Target -->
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
          <label for="${idPrefix}-monthly">Target Budget Operasional Bulanan (Rp)</label>
          <input id="${idPrefix}-monthly" type="text" class="input num" inputmode="decimal" data-nominal value="${manualMonthly ? formatNominalInputValue(manualMonthly, { keepZero: false }) : ""}" placeholder="Contoh: 3.000.000" ${isClosed ? "disabled" : ""} />
        </div>
        <div class="field">
          <label for="${idPrefix}-daily">Budget Dasar Harian (Rp, otomatis bila kosong)</label>
          <input id="${idPrefix}-daily" type="text" class="input num" inputmode="decimal" data-nominal value="${manualDaily ? formatNominalInputValue(manualDaily, { keepZero: false }) : ""}" placeholder="Contoh: 100.000" ${isClosed ? "disabled" : ""} />
        </div>
      </div>

      <div id="${idPrefix}-auto-box" ${fundingMode === "accounts" ? "" : "hidden"} style="margin-bottom:14px;">
        ${
          srcList.length
            ? `<div class="list-stack" id="${idPrefix}-sources-list">
                ${srcList
                  .map((s, idx) => {
                    const lockedAmt = Number(s.locked_amount || 0);
                    const freeAmt = freeBaseOfSource(s);
                    const subInfo =
                      lockedAmt > 0
                        ? `Saldo asli: ${escapeHtml(s.current_balance_formatted)} | Terkunci: ${escapeHtml(s.locked_amount_formatted || formatRupiah(lockedAmt))} | Bebas: <strong class="num text-pos">${escapeHtml(s.available_free_balance_formatted || formatRupiah(freeAmt))}</strong>`
                        : `Saldo bebas: <strong class="num">${escapeHtml(s.available_free_balance_formatted || s.current_balance_formatted)}</strong>`;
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

      <!-- Strip Ringkasan Operasional vs Pos Terkunci -->
      <div class="compact-stat-strip" id="${idPrefix}-summary-strip" style="margin-bottom:16px;"></div>

      <!-- 2. Pos Terkunci Non-Operasional (Kos, Subscription, Gift, Buffer) -->
      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);margin-bottom:16px;">
        <div class="card-title-row" style="margin-bottom:10px;">
          <div>
            <h3>Pos Terkunci Non-Operasional (${lockedPockets.length})</h3>
            <p class="text-muted" style="font-size:0.76rem;margin:2px 0 0;">Kos, tagihan rutin, gift, tabungan atau buffer yang tidak mengganggu jatah belanja harian.</p>
          </div>
          <button type="button" class="btn btn-subtle btn-xs" id="${idPrefix}-add-pocket">+ Tambah Pos Terkunci</button>
        </div>
        ${
          lockedPockets.length
            ? `<div class="pocket-grid">
                ${lockedPockets
                  .map(
                    (p) => `
                  <div class="pocket-card" style="padding:10px 12px;">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
                      <div>
                        <div style="font-weight:800;font-size:0.86rem;">${escapeHtml(p.name)}</div>
                        <div class="text-muted" style="font-size:0.72rem;">${escapeHtml(p.pocket_type_label)}${p.account_name ? ` | ${escapeHtml(p.account_name)}` : ""}</div>
                      </div>
                      <strong class="num" style="font-size:0.88rem;">${escapeHtml(p.remaining_amount_formatted)}</strong>
                    </div>
                    <div class="row-actions">
                      <button type="button" class="btn btn-subtle btn-xs" data-bp-edit-pocket="${p.id}">Edit</button>
                      <button type="button" class="btn btn-danger-soft btn-xs" data-bp-del-pocket="${p.id}">Hapus</button>
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.8rem;">Belum ada Pos Terkunci. Ketuk + Tambah Pos Terkunci bila ingin mengunci dana kos, gift, atau buffer.</p>`
        }
      </div>

      <!-- 3. Alokasi Slider Kategori + Tambah Kategori Langsung -->
      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);">
        <div class="card-title-row" style="margin-bottom:8px;">
          <div>
            <h3>Alokasi Kategori <span id="${idPrefix}-cat-total-badge" class="badge badge-neutral">Total 0%</span></h3>
            <p class="text-muted" style="font-size:0.76rem;margin:2px 0 0;">Bagi porsi budget bulanan ke tiap pos kategori. Kategori yang dialokasikan juga mencatat pemakaian Pos Terkunci tanpa memotong jatah harian.</p>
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

        <form id="${idPrefix}-inline-cat-form" style="display:flex;gap:8px;align-items:center;margin-bottom:10px;" hidden>
          <input id="${idPrefix}-inline-cat-name" type="text" class="input" placeholder="Nama kategori baru (misal: Kopi, Skin Care)" required />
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

  function updateSummaryAndCatRows() {
    const activeDays = calcActiveDays();
    if (activeDaysNote) {
      activeDaysNote.textContent = `${activeDays} hari aktif dari ${data.days_in_month} hari (kosong = tanggal 1).`;
    }
    const monthlyTot = Math.round(currentMonthlyTotal() * 100) / 100;
    const dailyBase = currentDailyBase(monthlyTot, activeDays);
    const totalWallet = Number(app.state.meta?.accounts?.reduce((a, x) => a + Number(x.current_balance || 0), 0) || 0);
    const estFree = Math.round((totalWallet - monthlyTot - totalLockedNominal) * 100) / 100;

    if (summaryStrip) {
      summaryStrip.innerHTML = `
        <div class="compact-stat-box">
          <div class="compact-stat-label">Target Budget Operasional</div>
          <div class="compact-stat-value">${escapeHtml(formatRupiah(monthlyTot))}</div>
          <div class="compact-stat-sub">Dasar: ${escapeHtml(formatRupiah(dailyBase))}/hari (${activeDays} hari)</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Total Pos Terkunci</div>
          <div class="compact-stat-value">${escapeHtml(formatRupiah(totalLockedNominal))}</div>
          <div class="compact-stat-sub">Non-operasional & terpisah</div>
        </div>
        <div class="compact-stat-box">
          <div class="compact-stat-label">Sisa Dana Bebas</div>
          <div class="compact-stat-value ${estFree < 0 ? "text-neg" : "text-pos"}">${escapeHtml(formatRupiah(estFree))}</div>
          <div class="compact-stat-sub">Saldo dompet dikurangi target & pos terkunci</div>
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
      const pct = Number(catList[idx].percentage || 0);
      const alloc = Math.round(((monthlyTot * pct) / 100) * 100) / 100;
      const dailyCat = Math.round((alloc / Math.max(1, activeDays)) * 100) / 100;
      const opSpent = Number(catList[idx].operational_spent_amount ?? catList[idx].spent_amount ?? 0);
      const lpSpent = Number(catList[idx].locked_pocket_spent_amount || 0);
      const pctEl = catSlidersEl.querySelector(`[data-bp-cat-pct="${idx}"]`);
      const amtEl = catSlidersEl.querySelector(`[data-bp-cat-amt="${idx}"]`);
      const subEl = catSlidersEl.querySelector(`[data-bp-cat-daily="${idx}"]`);
      if (pctEl) pctEl.textContent = `${pct}%`;
      if (amtEl) amtEl.textContent = formatRupiah(alloc);
      if (subEl) {
        subEl.textContent =
          alloc > 0 && lpSpent > 0
            ? `${formatRupiah(dailyCat)}/hari | Terpakai ${formatRupiah(opSpent + lpSpent)} (Pos Terkunci ${formatRupiah(lpSpent)})`
            : `${formatRupiah(dailyCat)}/hari | Terpakai ${formatRupiah(opSpent)}`;
      }
    });
  }

  function renderCategoryRows() {
    catSlidersEl.innerHTML = catList
      .map(
        (c, idx) => `
      <div class="list-row bp-slider-row">
        <div class="list-row-main">
          <div class="list-row-title">${escapeHtml(c.category_name)}</div>
          <div class="list-row-sub num" data-bp-cat-daily="${idx}">-</div>
        </div>
        <div class="bp-slider-controls">
          <input type="range" class="slider-input" min="0" max="100" step="1" value="${Number(c.percentage || 0)}" data-bp-cat-idx="${idx}" ${isClosed ? "disabled" : ""} />
          <span class="num bp-slider-pct" data-bp-cat-pct="${idx}">${Number(c.percentage || 0)}%</span>
          <span class="num bp-slider-amt" data-bp-cat-amt="${idx}">Rp0</span>
        </div>
      </div>
    `
      )
      .join("");

    catSlidersEl.querySelectorAll("[data-bp-cat-idx]").forEach((slider) => {
      slider.addEventListener("input", () => {
        const idx = Number(slider.dataset.bpCatIdx);
        catList[idx].percentage = Number(slider.value || 0);
        updateSummaryAndCatRows();
      });
    });

    updateSummaryAndCatRows();
  }

  renderCategoryRows();

  container.querySelectorAll("[data-bp-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      fundingMode = btn.dataset.bpMode;
      container.querySelectorAll("[data-bp-mode]").forEach((b) => b.classList.toggle("is-active", b.dataset.bpMode === fundingMode));
      manualBox.hidden = fundingMode !== "manual";
      autoBox.hidden = fundingMode !== "accounts";
      updateSummaryAndCatRows();
    });
  });

  effInput?.addEventListener("change", () => {
    effStartDate = effInput.value || "";
    updateSummaryAndCatRows();
  });

  monthlyInput?.addEventListener("input", () => {
    manualMonthly = parseNominal(monthlyInput.value) || 0;
    const autoDaily = Math.round((manualMonthly / Math.max(1, calcActiveDays())) * 100) / 100;
    if (dailyInput && !dailyInput.dataset.touched) {
      dailyInput.value = autoDaily > 0 ? formatNominalInputValue(autoDaily, { keepZero: false }) : "";
      manualDaily = autoDaily;
    }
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
      renderCategoryRows();
      showToast(`Preset "${preset.label}" diterapkan.`, { type: "info" });
    });
  });

  // + Tambah Kategori Langsung
  const inlineCatForm = container.querySelector(`#${idPrefix}-inline-cat-form`);
  const inlineCatInput = container.querySelector(`#${idPrefix}-inline-cat-name`);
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
    if (!name) return;
    const submitBtn = inlineCatForm.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      const res = await api.createCategory({ name });
      const createdCat = res.category;
      if (createdCat && !catList.some((c) => c.category_id === createdCat.id)) {
        catList.push({
          category_id: createdCat.id,
          category_name: createdCat.name,
          percentage: 0,
          allocated_amount: 0,
          daily_amount: 0,
          spent_amount: 0,
          remaining_amount: 0,
        });
      }
      inlineCatInput.value = "";
      inlineCatForm.hidden = true;
      renderCategoryRows();
      await app.refreshMeta();
      showToast(res.message || `Kategori '${name}' ditambahkan ke slider.`, { type: "success" });
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      submitBtn.disabled = false;
    }
  });

  // CRUD Pos Terkunci dari Planner
  const openPocketModal = (pocket = null) => {
    const isEdit = Boolean(pocket);
    openDrawer({
      title: isEdit ? `Edit Pos Terkunci: ${pocket.name}` : "Tambah Pos Terkunci",
      subtitle: "Pos non-operasional (Kos, Subscription, Gift, Tabungan/Buffer).",
      html: `
        <form id="bp-pocket-form">
          <div class="form-grid">
            <div class="field field-full">
              <label for="bpp-name">Nama Pos</label>
              <input id="bpp-name" name="name" type="text" class="input" value="${escapeHtml(pocket?.name || "")}" placeholder="Misal: Kos, Dana Darurat, Kado" required />
            </div>
            <div class="field">
              <label for="bpp-type">Tipe Pos</label>
              <select id="bpp-type" name="pocket_type" class="select">
                ${pocketTypes
                  .map(
                    (t) =>
                      `<option value="${escapeHtml(t.value)}" ${t.value === (pocket?.pocket_type || "savings_buffer") ? "selected" : ""}>${escapeHtml(t.label)}</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="field">
              <label for="bpp-amt">Nominal (Rp)</label>
              <input id="bpp-amt" name="allocated_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${pocket ? formatNominalInputValue(pocket.allocated_amount) : ""}" placeholder="1.000.000" required />
            </div>
            <div class="field field-full">
              <label for="bpp-acc">Rekening Acuan (Opsional)</label>
              <select id="bpp-acc" name="account_id" class="select">
                <option value="">(Tidak ditautkan)</option>
                ${accounts.map((a) => `<option value="${a.id}" ${a.id === pocket?.account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`).join("")}
              </select>
            </div>
            <div class="field field-full">
              <label for="bpp-notes">Catatan</label>
              <input id="bpp-notes" name="notes" type="text" class="input" value="${escapeHtml(pocket?.notes || "")}" />
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
            <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Tambah Pos"}</button>
          </div>
        </form>
      `,
      onMount(bodyEl) {
        bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
        bodyEl.querySelector("#bp-pocket-form")?.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.currentTarget);
          const amt = parseNominal(fd.get("allocated_amount"));
          if (amt === null || amt < 0) {
            showToast("Nominal tidak valid.", { type: "error" });
            return;
          }
          const btn = ev.currentTarget.querySelector('button[type="submit"]');
          btn.disabled = true;
          try {
            const payload = {
              name: String(fd.get("name") || "").trim(),
              pocket_type: String(fd.get("pocket_type") || "savings_buffer"),
              allocated_amount: amt,
              account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
              notes: String(fd.get("notes") || "").trim(),
              is_active: true,
            };
            const res = isEdit
              ? await api.updateLockedPocket(pocket.id, payload)
              : await api.createLockedPocket(payload);
            showToast(res.message, { type: "success" });
            closeDrawer();
            await app.refreshAll();
          } catch (err) {
            showToast(err.message, { type: "error" });
          } finally {
            btn.disabled = false;
          }
        });
      },
    });
  };

  container.querySelector(`#${idPrefix}-add-pocket`)?.addEventListener("click", () => openPocketModal(null));
  container.querySelectorAll("[data-bp-edit-pocket]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = lockedPockets.find((x) => x.id === Number(btn.dataset.bpEditPocket));
      if (p) openPocketModal(p);
    });
  });
  container.querySelectorAll("[data-bp-del-pocket]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Hapus Pos Terkunci ini?",
        message: "Saldo bank tidak berubah; hanya pos terkunci non-operasional yang dihapus.",
        okLabel: "Hapus",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteLockedPocket(Number(btn.dataset.bpDelPocket));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  // Simpan Rencana Budget
  container.querySelector(`#${idPrefix}-save-btn`)?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const monthlyVal = Math.round(currentMonthlyTotal() * 100) / 100;
    const dailyVal = currentDailyBase(monthlyVal, calcActiveDays());
    if (monthlyVal <= 0) {
      showToast("Target budget bulanan wajib lebih dari Rp0.", { type: "error" });
      return;
    }
    btn.disabled = true;
    try {
      const res = await api.saveBudgetPlanner(data.year, data.month, {
        funding_mode: fundingMode,
        monthly_budget: fundingMode === "manual" ? monthlyVal : undefined,
        default_daily_budget: fundingMode === "manual" ? dailyVal : undefined,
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
