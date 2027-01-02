/* Menu 2: Kalender Harian Dinamis (Jatah Custom per Tanggal, Multi-Select, Preset Hari Kerja/Akhir Pekan) */

import { api } from "../api.js";
import { openIncomeDrawer } from "../components/accountMutationsDrawer.js";
import { openTransactionEditor } from "../components/editors.js";
import {
  PRIVACY_MASK,
  applyPrivacyMask,
  badgeClass,
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatCompactAxis,
  formatNominalInputValue,
  formatRupiah,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

export async function renderCalendarView(container, app, { embeddedInBudget = false } = {}) {
  const { state } = app;
  const data = await api.getCalendar({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  if (!Array.isArray(state.calSelectedDates)) {
    state.calSelectedDates = [];
  }
  const multiSelectMode = Boolean(state.calMultiSelectMode);
  const selectedSet = new Set(state.calSelectedDates);

  const stats = data.month_stats;
  const dyn = data.dynamic_plan || {
    monthly_budget: 0,
    monthly_budget_formatted: "Rp0",
    default_daily_budget: 0,
    default_daily_budget_formatted: "Rp0",
    override_count: 0,
    override_total: 0,
    override_total_formatted: "Rp0",
    active_days_count: 0,
    non_override_active_days: 0,
    remaining_for_non_overrides: 0,
    remaining_for_non_overrides_formatted: "Rp0",
    auto_rebalanced_daily_amount: 0,
    auto_rebalanced_daily_formatted: "Rp0",
    is_over_allocated: false,
    warning_message: null,
    overrides: [],
  };

  const adherenceText = !data.period_exists
    ? "Target Budget Belum Diatur"
    : stats.elapsed_days > 0
      ? `${stats.adherent_days} dari ${stats.elapsed_days} hari sesuai budget`
      : "Belum ada hari berjalan";

  const weekdayHeaders = data.weekdays
    .map((wd) => `<div class="cal-weekday">${escapeHtml(wd)}</div>`)
    .join("");

  const activeWeeksRaw =
    Array.isArray(data.active_weeks) && data.active_weeks.length ? data.active_weeks : data.weeks;
  const activeWeeks = activeWeeksRaw
    .map((week) =>
      week.map((cell) => {
        if (!cell) return null;
        if (cell.is_before_cutoff || cell.is_after_cutoff || cell.status_code === "cutoff") {
          return null;
        }
        return cell;
      })
    )
    .filter((week) => week.some((cell) => cell !== null));

  const nonDailyDaysCount = activeWeeks
    .flat()
    .filter((c) => c && Number(c.non_daily_spent || 0) > 0).length;

  const activeDaysTotal = Number(data.active_days_count || dyn.active_days_count || 0);
  const rangeHeading = data.period_range_label
    ? `${data.period_range_label}${activeDaysTotal > 0 ? ` (${activeDaysTotal} hari aktif)` : ""}`
    : data.month_label;

  const cellsHtml = activeWeeks
    .flat()
    .map((cell) => {
      if (!cell) return '<div class="cal-empty" aria-hidden="true"></div>';
      const classes = ["cal-cell", `st-${cell.status_code}`];
      if (cell.is_today) classes.push("is-today");
      if (cell.is_custom_override) classes.push("is-custom-override");
      if (multiSelectMode && selectedSet.has(cell.date)) classes.push("is-multi-selected");
      else if (!multiSelectMode && state.selectedCalDate === cell.date) classes.push("is-selected");
      const monthShortLabel = cell.month_short || "";
      const cellYear = cell.year || data.year;
      const monthBadge =
        cell.show_month_badge && monthShortLabel
          ? `<span class="cal-month-badge">${escapeHtml(monthShortLabel)}</span>`
          : "";
      const nonDailyAmt = Number(cell.non_daily_spent || 0);
      const nonDailyRaw = `+${formatCompactAxis(nonDailyAmt)}`;
      const nonDailyPill =
        nonDailyAmt > 0
          ? `<div class="cal-nondaily-pill num" data-privacy-raw="${escapeHtml(nonDailyRaw)}" data-privacy-mask="${escapeHtml(PRIVACY_MASK)}">${escapeHtml(isPrivacyMode() ? PRIVACY_MASK : nonDailyRaw)}</div>`
          : "";
      const nonDailyAria = nonDailyAmt > 0 ? `, Non-Harian +${formatCompactAxis(nonDailyAmt)}` : "";

      return `
        <button
          type="button"
          class="${classes.join(" ")}"
          data-date="${escapeHtml(cell.date)}"
          data-cutoff="0"
          title="${escapeHtml(cell.tooltip)}"
          aria-label="Tanggal ${cell.day} ${escapeHtml(monthShortLabel)} ${escapeHtml(cellYear)}, ${escapeHtml(cell.status_label)}, ${escapeHtml(cell.primary_text)}${cell.is_custom_override ? ", jatah custom" : ""}${escapeHtml(nonDailyAria)}"
        >
          <div class="cal-cell-top">
            <span class="cal-day-num">
              ${cell.day}
              ${monthBadge}
              ${cell.is_custom_override ? '<span class="cal-custom-dot" title="Jatah harian custom">Custom</span>' : ""}
            </span>
            <span class="cal-status-dot" aria-hidden="true"></span>
            <span class="cal-status-tag">${escapeHtml(cell.status_label)}</span>
          </div>
          <div class="cal-primary cal-primary-desktop">${escapeHtml(cell.primary_text)}</div>
          <div class="cal-primary-mobile num">${escapeHtml(cell.mobile_text || cell.primary_text)}</div>
          <div class="cal-sub">${escapeHtml(cell.sub_text)}</div>
          <div class="cal-roll ${escapeHtml(cell.roll_sign)}">${escapeHtml(cell.roll_text)}</div>
          ${nonDailyPill}
        </button>
      `;
    })
    .join("");

  container.innerHTML = `
    ${
      embeddedInBudget
        ? ""
        : `<div class="page-header">
            <div>
              <h1>Kalender Budget ${escapeHtml(rangeHeading)}</h1>
              <p class="page-header-sub">Ketuk tanggal untuk melihat detail, sisa kemarin, dan jatah harian custom.</p>
            </div>
            <span class="${badgeClass(!data.period_exists ? "yellow" : stats.over_days === 0 ? "green" : "yellow")}">
              ${escapeHtml(adherenceText)}
            </span>
          </div>`
    }

    ${
      !data.period_exists
        ? `<div class="callout callout-warn" style="margin-bottom:14px;">
            Target budget <b>${escapeHtml(data.month_label)}</b> belum diatur (Rp0). Kamu tetap bisa ketuk tanggal atau atur target dulu di tab <b>Atur Budget</b>.
          </div>`
        : ""
    }

    <!-- Strip Jatah Harian Dinamis & Auto-Rebalance -->
    <section class="section-block card cal-dynamic-bar">
      <div class="card-title-row" style="margin-bottom:10px;">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2>Kalender & Jatah Harian</h2>
            <span class="badge badge-neutral">${escapeHtml(rangeHeading)}</span>
            <span class="${badgeClass(!data.period_exists ? "yellow" : stats.over_days === 0 ? "green" : "yellow")}">${escapeHtml(adherenceText)}</span>
            ${
              dyn.override_count > 0
                ? `<span class="badge badge-teal">${dyn.override_count} tgl custom aktif</span>`
                : `<span class="badge badge-neutral">Otomatis rata</span>`
            }
          </div>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin:2px 0 0;">
            Ubah jatah pada tanggal tertentu atau aktifkan pilih banyak tanggal. Sisa target periode otomatis dibagi rata ke hari lain.
          </p>
        </div>
        <div class="cal-dynamic-actions">
          <button type="button" class="btn ${multiSelectMode ? "btn-primary" : "btn-subtle"} btn-sm" id="btn-cal-toggle-multi" ${data.period_closed ? "disabled" : ""}>
            ${multiSelectMode ? `Selesai Pilih (${selectedSet.size})` : "Pilih Banyak Tanggal"}
          </button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-cal-preset-ww" ${data.period_closed ? "disabled" : ""}>
            Atur Pola Hari Kerja vs Akhir Pekan
          </button>
          ${
            dyn.override_count > 0
              ? `<button type="button" class="btn btn-danger-soft btn-sm" id="btn-cal-reset-all" ${data.period_closed ? "disabled" : ""}>Reset Otomatis</button>`
              : ""
          }
        </div>
      </div>

      ${
        dyn.warning_message
          ? `<div class="callout ${dyn.is_over_allocated ? "callout-danger" : "callout-warn"}" style="margin-bottom:10px;">
              <strong>Peringatan Pembagian Ulang:</strong> ${escapeHtml(dyn.warning_message)}
            </div>`
          : ""
      }

      ${(() => {
        const flatCells = activeWeeks.flat().filter(Boolean);
        const scopeSum = data.period_scope_summary || {};
        const calDailySpent = Number(
          scopeSum.daily_spent ??
            flatCells.reduce((acc, c) => acc + Number(c.actual_today || 0), 0)
        );
        const calDailyBudget = Number(scopeSum.daily_budget_total ?? dyn.monthly_budget ?? 0);
        const calDailyRem = Number(
          scopeSum.daily_remaining ?? calDailyBudget - calDailySpent
        );
        const calDailyOver = Boolean(data.period_exists && (scopeSum.daily_is_over || calDailyRem < 0));
        const calDailySub = !data.period_exists
          ? "Target belum diatur"
          : calDailyOver
            ? `Lewat ${formatRupiah(Math.abs(calDailyRem))} dari ${scopeSum.daily_budget_total_formatted || formatRupiah(calDailyBudget)}`
            : `Sisa ${scopeSum.daily_remaining_formatted || formatRupiah(calDailyRem)} dari ${scopeSum.daily_budget_total_formatted || formatRupiah(calDailyBudget)}`;

        const calNonDailySpent = Number(
          scopeSum.non_daily_spent ??
            flatCells.reduce((acc, c) => acc + Number(c.non_daily_spent || 0), 0)
        );
        const calNonDailyBudget = Number(scopeSum.non_daily_budget_total ?? 0);
        const calNonDailyDays = Number(scopeSum.non_daily_days_count ?? nonDailyDaysCount);
        const hasNdBudget = calNonDailyBudget > 0;
        const calNonDailyRem = hasNdBudget
          ? Number(scopeSum.non_daily_remaining ?? calNonDailyBudget - calNonDailySpent)
          : null;
        const calNonDailyOver = Boolean(
          hasNdBudget && (scopeSum.non_daily_is_over || (calNonDailyRem !== null && calNonDailyRem < 0))
        );
        const calNonDailySub = hasNdBudget
          ? calNonDailyOver
            ? `Lewat ${formatRupiah(Math.abs(calNonDailyRem))} dari ${scopeSum.non_daily_budget_total_formatted || formatRupiah(calNonDailyBudget)}`
            : `Sisa ${scopeSum.non_daily_remaining_formatted || formatRupiah(calNonDailyRem)} dari ${scopeSum.non_daily_budget_total_formatted || formatRupiah(calNonDailyBudget)}`
          : calNonDailyDays > 0
            ? `${calNonDailyDays} hari tercatat · Tanpa batas`
            : "Tanpa batas";

        return `
          <div class="cal-scope-strip" id="cal-scope-strip" aria-label="Ringkasan Harian dan Non-Harian periode ini">
            <div class="cal-scope-item">
              <div class="cal-scope-head">
                <span class="cal-scope-title">Harian</span>
                <span class="badge ${!data.period_exists ? "badge-neutral" : calDailyOver ? "badge-red" : "badge-teal"}">${!data.period_exists ? "Belum diatur" : calDailyOver ? "Lewat" : "Aman"}</span>
              </div>
              <div class="cal-scope-val num nowrap-val">Terpakai ${escapeHtml(scopeSum.daily_spent_formatted || formatRupiah(calDailySpent))}</div>
              <div class="cal-scope-sub num ${calDailyOver ? "text-neg" : ""}">${escapeHtml(calDailySub)}</div>
            </div>
            <div class="cal-scope-item is-nondaily">
              <div class="cal-scope-head">
                <span class="cal-scope-title is-nondaily">Non-Harian</span>
                <span class="badge ${!hasNdBudget ? "badge-neutral" : calNonDailyOver ? "badge-red" : "badge-terracotta"}">${!hasNdBudget ? "Fleksibel" : calNonDailyOver ? "Lewat" : "Terpantau"}</span>
              </div>
              <div class="cal-scope-val num nowrap-val">Terpakai ${escapeHtml(scopeSum.non_daily_spent_formatted || formatRupiah(calNonDailySpent))}</div>
              <div class="cal-scope-sub num ${calNonDailyOver ? "text-neg" : ""}">${escapeHtml(calNonDailySub)}</div>
            </div>
          </div>
        `;
      })()}

      <div class="grid-4 cal-rebalance-grid">
        <div class="metric-card">
          <div class="metric-label">Target Periode</div>
          <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(dyn.monthly_budget_formatted)}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Total Terkunci Custom</div>
          <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(dyn.override_total_formatted)}</div>
          <div class="metric-sub">${dyn.override_count} dari ${dyn.active_days_count} hari aktif</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Sisa Target Periode</div>
          <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(dyn.remaining_for_non_overrides_formatted)}</div>
          <div class="metric-sub">Untuk ${dyn.non_override_active_days} hari otomatis</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Jatah / Hari Otomatis</div>
          <div class="num text-pos" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(dyn.auto_rebalanced_daily_formatted)}</div>
          <div class="metric-sub">Dibagi rata ke sisa hari</div>
        </div>
      </div>

      ${
        multiSelectMode
          ? `<div class="cal-multiselect-bar" id="cal-multiselect-bar">
              <div class="cal-ms-info">
                <strong>${selectedSet.size} tanggal dipilih</strong>
                <span class="text-muted" style="font-size:var(--fs-subhead);">Ketuk tanggal pada kalender untuk menambah atau melepas pilihan.</span>
              </div>
              <form id="cal-multiselect-form" class="cal-ms-form">
                <input type="text" id="cal-ms-amount" class="input num" placeholder="Nominal jatah/hari (Rp)" inputmode="decimal" data-nominal ${selectedSet.size === 0 ? "disabled" : ""} />
                <button type="submit" class="btn btn-primary btn-sm" ${selectedSet.size === 0 ? "disabled" : ""}>Terapkan</button>
                <button type="button" class="btn btn-subtle btn-sm" id="btn-cal-ms-reset" ${selectedSet.size === 0 ? "disabled" : ""}>Reset Tanggal Ini</button>
                <button type="button" class="btn btn-subtle btn-sm" id="btn-cal-ms-cancel">Batal</button>
              </form>
            </div>`
          : ""
      }
    </section>

    <section class="card">
      <div class="cal-stats-bar">
        <span class="badge badge-green">Hemat: ${stats.hemat_days}</span>
        <span class="badge badge-teal">Rp0: ${stats.no_spend_days}</span>
        <span class="badge badge-yellow">Mepet: ${stats.mepet_days}</span>
        <span class="badge badge-red">Lewat: ${stats.over_days}</span>
        ${nonDailyDaysCount > 0 ? `<span class="badge badge-terracotta">Non-Harian: ${nonDailyDaysCount} hari</span>` : ""}
      </div>

      <div class="cal-grid-wrap">
        <div class="cal-grid" id="calendar-grid">
          ${weekdayHeaders}
          ${cellsHtml}
        </div>
      </div>

      <div class="chart-legend cal-legend-desktop" style="margin-top:14px;padding-top:10px;border-top:1px solid var(--border-subtle);">
        <span><strong>Angka utama</strong> = Terpakai</span>
        <span><strong>Batas</strong> = Jatah hari itu</span>
        <span><strong class="text-pos">+</strong> / <strong class="text-neg">-</strong> = Sisa ke besok</span>
        <span><strong>Custom</strong> = Jatah harian diatur khusus</span>
        <span><span class="cal-nondaily-pill">+460rb</span> = Ada Non-Harian</span>
      </div>
    </section>
  `;

  // Multi-select toggle & actions
  container.querySelector("#btn-cal-toggle-multi")?.addEventListener("click", () => {
    state.calMultiSelectMode = !multiSelectMode;
    if (!state.calMultiSelectMode) {
      state.calSelectedDates = [];
    }
    renderCalendarView(container, app, { embeddedInBudget });
  });

  container.querySelector("#btn-cal-ms-cancel")?.addEventListener("click", () => {
    state.calMultiSelectMode = false;
    state.calSelectedDates = [];
    renderCalendarView(container, app, { embeddedInBudget });
  });

  container.querySelector("#cal-multiselect-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!state.calSelectedDates.length) return;
    const rawAmt = container.querySelector("#cal-ms-amount")?.value;
    const parsed = parseNominal(rawAmt);
    if (parsed === null || parsed < 0) {
      showToast("Masukkan nominal jatah harian custom (Rp0 atau lebih).", { type: "error" });
      return;
    }
    try {
      const res = await api.saveCalendarOverrides({
        year: state.year,
        month: state.month,
        dates: state.calSelectedDates,
        custom_amount: parsed,
      });
      showToast(res.message, { type: "success" });
      state.calMultiSelectMode = false;
      state.calSelectedDates = [];
      await app.refreshMeta();
      await renderCalendarView(container, app, { embeddedInBudget });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  container.querySelector("#btn-cal-ms-reset")?.addEventListener("click", async () => {
    if (!state.calSelectedDates.length) return;
    try {
      const res = await api.saveCalendarOverrides({
        year: state.year,
        month: state.month,
        dates: state.calSelectedDates,
        reset_to_auto: true,
      });
      showToast(res.message, { type: "success" });
      state.calMultiSelectMode = false;
      state.calSelectedDates = [];
      await app.refreshMeta();
      await renderCalendarView(container, app, { embeddedInBudget });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  container.querySelector("#btn-cal-reset-all")?.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: "Kembalikan seluruh jatah tanggal ke otomatis?",
      message: `Semua jatah custom pada ${data.month_label} akan dihapus dan dibagi rata mengikuti target periode.`,
      okLabel: "Reset Semua",
      danger: true,
    });
    if (!ok) return;
    try {
      const res = await api.applyCalendarPreset({
        year: state.year,
        month: state.month,
        preset_type: "reset_all",
      });
      showToast(res.message, { type: "success" });
      await app.refreshMeta();
      await renderCalendarView(container, app, { embeddedInBudget });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  container.querySelector("#btn-cal-preset-ww")?.addEventListener("click", () => {
    openWeekdayWeekendPresetDrawer(data, container, app, embeddedInBudget);
  });

  container.querySelectorAll(".cal-cell[data-date]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dateStr = btn.dataset.date;
      if (multiSelectMode) {
        if (btn.dataset.cutoff === "1") {
          showToast("Tanggal di luar rentang aktif periode tidak bisa diubah.", { type: "error" });
          return;
        }
        const cur = new Set(state.calSelectedDates || []);
        if (cur.has(dateStr)) cur.delete(dateStr);
        else cur.add(dateStr);
        state.calSelectedDates = [...cur];
        renderCalendarView(container, app, { embeddedInBudget });
        return;
      }
      state.selectedCalDate = dateStr;
      container.querySelectorAll(".cal-cell.is-selected").forEach((el) => el.classList.remove("is-selected"));
      btn.classList.add("is-selected");
      openCalendarDayDrawer(dateStr, container, app, embeddedInBudget);
    });
  });

  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}

function openWeekdayWeekendPresetDrawer(calData, calContainer, app, embeddedInBudget) {
  const { state } = app;
  const dyn = calData.dynamic_plan || {};
  const sourceWeeks =
    Array.isArray(calData.active_weeks) && calData.active_weeks.length
      ? calData.active_weeks
      : calData.weeks;
  const allCells = sourceWeeks.flat().filter((c) => c && !c.is_before_cutoff && !c.is_after_cutoff && c.status_code !== "cutoff");
  let wdCount = 0;
  let weCount = 0;
  for (const c of allCells) {
    const dt = new Date(`${c.date}T12:00:00Z`);
    const dayIdx = dt.getUTCDay(); // 0 = Sun, 6 = Sat
    if (dayIdx === 0 || dayIdx === 6) weCount += 1;
    else wdCount += 1;
  }
  const monthlyBudget = Number(dyn.monthly_budget || 0);
  const baseDaily = Number(dyn.default_daily_budget || 0);
  // Saran awal 1.4x lebih longgar di weekend jika target bulanan tersedia
  const denom = wdCount + weCount * 1.4;
  const suggestedWd = denom > 0 && monthlyBudget > 0 ? Math.floor(monthlyBudget / denom / 1000) * 1000 : baseDaily;
  const suggestedWe =
    weCount > 0 && monthlyBudget > 0
      ? Math.max(0, Math.floor((monthlyBudget - suggestedWd * wdCount) / weCount))
      : baseDaily;

  openDrawer({
    title: `Atur Pola Hari Kerja vs Akhir Pekan (${calData.month_label})`,
    subtitle: `${wdCount} hari kerja (Sen-Jum) & ${weCount} hari akhir pekan (Sab-Min).`,
    html: `
      <div class="live-free-banner" id="ww-preview-banner">
        <div>
          <div class="live-free-label">Estimasi Total Bulan Ini</div>
          <div class="live-free-value num" id="ww-total-val">${escapeHtml(formatRupiah(suggestedWd * wdCount + suggestedWe * weCount))}</div>
        </div>
        <div class="live-free-hint" id="ww-total-hint">Target bulanan: ${escapeHtml(formatRupiah(monthlyBudget))}</div>
      </div>

      <form id="ww-preset-form">
        <div class="form-grid">
          <div class="field">
            <label for="ww-weekday">Jatah Hari Kerja / Sen-Jum (Rp)</label>
            <input id="ww-weekday" name="weekday_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(suggestedWd))}" placeholder="Kosongkan untuk bagi rata otomatis" />
            <div class="form-hint">${wdCount} hari kerja aktif</div>
          </div>
          <div class="field">
            <label for="ww-weekend">Jatah Akhir Pekan / Sab-Min (Rp)</label>
            <input id="ww-weekend" name="weekend_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(suggestedWe))}" placeholder="Kosongkan untuk bagi rata otomatis" />
            <div class="form-hint">${weCount} hari akhir pekan aktif</div>
          </div>
        </div>

        <div style="margin-top:8px;">
          <button type="button" class="btn btn-subtle btn-xs" id="btn-ww-fit-target">Hitung Pas Target Bulanan (Akhir Pekan +40%)</button>
        </div>

        <div class="form-actions" style="margin-top:16px;">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Terapkan Pola ke Kalender</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const wdInput = bodyEl.querySelector("#ww-weekday");
      const weInput = bodyEl.querySelector("#ww-weekend");
      const bannerEl = bodyEl.querySelector("#ww-preview-banner");
      const totEl = bodyEl.querySelector("#ww-total-val");
      const hintEl = bodyEl.querySelector("#ww-total-hint");

      const updatePreview = () => {
        const wd = parseNominal(wdInput.value);
        const we = parseNominal(weInput.value);
        if (wd !== null && we !== null) {
          const sum = wd * wdCount + we * weCount;
          const diff = monthlyBudget - sum;
          totEl.textContent = formatRupiah(sum);
          bannerEl.classList.toggle("is-deficit", sum > monthlyBudget && monthlyBudget > 0);
          hintEl.textContent =
            diff === 0
              ? `Pas 100% dengan target bulanan (${formatRupiah(monthlyBudget)})`
              : diff > 0
                ? `Kurang ${formatRupiah(diff)} dari target (${formatRupiah(monthlyBudget)})`
                : `Melebihi target (${formatRupiah(monthlyBudget)}) sebesar ${formatRupiah(Math.abs(diff))}`;
        } else if (we !== null && weCount > 0) {
          const rem = Math.max(0, monthlyBudget - we * weCount);
          const autoWd = wdCount > 0 ? Math.floor(rem / wdCount) : 0;
          totEl.textContent = formatRupiah(monthlyBudget);
          bannerEl.classList.toggle("is-deficit", we * weCount > monthlyBudget && monthlyBudget > 0);
          hintEl.textContent = `Bagi otomatis Hari Kerja: ${formatRupiah(autoWd)}/hari`;
        } else if (wd !== null && wdCount > 0) {
          const rem = Math.max(0, monthlyBudget - wd * wdCount);
          const autoWe = weCount > 0 ? Math.floor(rem / weCount) : 0;
          totEl.textContent = formatRupiah(monthlyBudget);
          bannerEl.classList.toggle("is-deficit", wd * wdCount > monthlyBudget && monthlyBudget > 0);
          hintEl.textContent = `Bagi otomatis Akhir Pekan: ${formatRupiah(autoWe)}/hari`;
        }
      };

      wdInput.addEventListener("input", updatePreview);
      weInput.addEventListener("input", updatePreview);
      updatePreview();

      bodyEl.querySelector("#btn-ww-fit-target")?.addEventListener("click", () => {
        wdInput.value = formatNominalInputValue(suggestedWd);
        weInput.value = formatNominalInputValue(suggestedWe);
        updatePreview();
      });

      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);

      bodyEl.querySelector("#ww-preset-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const wd = String(wdInput.value || "").trim() ? parseNominal(wdInput.value) : null;
        const we = String(weInput.value || "").trim() ? parseNominal(weInput.value) : null;
        if (wd === null && we === null) {
          showToast("Isi minimal nominal Hari Kerja atau Akhir Pekan.", { type: "error" });
          return;
        }
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.applyCalendarPreset({
            year: state.year,
            month: state.month,
            preset_type: "weekday_weekend",
            weekday_amount: wd,
            weekend_amount: we,
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          await app.refreshMeta();
          await renderCalendarView(calContainer, app, { embeddedInBudget });
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

async function openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget = false) {
  const { state } = app;
  const dayData = await api.getCalendarDay({
    date: dateStr,
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ds = dayData.day_summary;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];
  const toneMap = { hemat: "green", nospend: "teal", tight: "yellow", over: "red", future: "neutral", cutoff: "neutral" };
  const tone = toneMap[ds.status_code] || "neutral";

  const isNonDailyTx = (tx) =>
    Boolean(
      tx.is_non_daily ||
        tx.is_reward ||
        tx.category_budget_scope === "special" ||
        tx.is_special_budget ||
        tx.locked_pocket_id
    );
  const dailyExpenses = Array.isArray(dayData.daily_expenses)
    ? dayData.daily_expenses
    : (dayData.expenses || []).filter((t) => !isNonDailyTx(t));
  const nonDailyExpenses = Array.isArray(dayData.non_daily_expenses)
    ? dayData.non_daily_expenses
    : (dayData.expenses || []).filter((t) => isNonDailyTx(t));

  const renderExpenseRow = (tx, showNonDailyBadge = false) => `
    <div class="list-row">
      <div class="list-row-main">
        <div class="list-row-title">
          <span>${escapeHtml(tx.description || tx.category_name)}</span>
          ${showNonDailyBadge ? '<span class="badge badge-terracotta">Non-Harian</span>' : ""}
          ${tx.split_bill_id ? '<span class="badge badge-teal">Split Bill</span>' : ""}
        </div>
        <div class="list-row-sub">${escapeHtml(tx.category_name)} | ${escapeHtml(tx.account_name)}</div>
      </div>
      <div class="list-row-right">
        <span class="tx-amount num">${escapeHtml(tx.amount_formatted)}</span>
        ${
          dayData.period_closed
            ? ""
            : `<div class="row-actions">
                <button type="button" class="btn btn-subtle btn-xs" data-edit-tx="${tx.id}" aria-label="Edit pengeluaran ${escapeHtml(tx.description || tx.category_name)}">Edit</button>
                <button type="button" class="btn btn-danger-soft btn-xs" data-del-tx="${tx.id}" aria-label="Hapus pengeluaran ${escapeHtml(tx.description || tx.category_name)}">Hapus</button>
              </div>`
        }
      </div>
    </div>
  `;

  const dailyExpensesHtml = dailyExpenses.length
    ? dailyExpenses.map((tx) => renderExpenseRow(tx, false)).join("")
    : `<p class="text-muted" style="font-size:var(--fs-body);">Belum ada belanja Harian di tanggal ini.</p>`;

  const nonDailyExpensesHtml = nonDailyExpenses.length
    ? `
      <div style="margin-top:14px;">
        <h3 style="margin-bottom:8px;">Non-Harian (${nonDailyExpenses.length})</h3>
        <div class="list-stack" id="drawer-day-nondaily-list">
          ${nonDailyExpenses.map((tx) => renderExpenseRow(tx, true)).join("")}
        </div>
      </div>
    `
    : "";

  const incomesHtml = dayData.incomes.length
    ? `
      <div style="margin-top:14px;">
        <h3 style="margin-bottom:8px;">Pemasukan Tanggal Ini (${dayData.incomes.length})</h3>
        <div class="list-stack" id="drawer-day-inc-list">
          ${dayData.incomes
            .map(
              (inc) => `
            <div class="list-row">
              <div class="list-row-main">
                <div class="list-row-title">
                  <span>${escapeHtml(inc.source)}</span>
                  <span class="badge badge-green">Pemasukan</span>
                </div>
                <div class="list-row-sub">${escapeHtml(inc.account_name)}${inc.notes ? ` | ${escapeHtml(inc.notes)}` : ""}</div>
              </div>
              <div class="list-row-right">
                <span class="tx-amount num text-pos">+${escapeHtml(inc.amount_formatted)}</span>
                ${
                  dayData.period_closed
                    ? ""
                    : `<div class="row-actions">
                        <button type="button" class="btn btn-subtle btn-xs" data-edit-inc="${inc.id}" aria-label="Edit pemasukan ${escapeHtml(inc.source)}">Edit</button>
                        <button type="button" class="btn btn-danger-soft btn-xs" data-del-inc="${inc.id}" aria-label="Hapus pemasukan ${escapeHtml(inc.source)}">Hapus</button>
                      </div>`
                }
              </div>
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `
    : "";

  openDrawer({
    title: dayData.date_label,
    subtitle: dayData.is_today ? "Hari Ini (Tanggal Acuan)" : dayData.period_closed ? "Periode Terkunci" : "",
    html: `
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:14px;">
        <span class="${badgeClass(tone)}">${escapeHtml(ds.status_label)}</span>
        ${dayData.is_today ? '<span class="badge badge-teal">Hari Ini</span>' : ""}
        ${ds.is_custom_override ? '<span class="badge badge-teal">Jatah Custom</span>' : '<span class="badge badge-neutral">Jatah Otomatis</span>'}
        ${dayData.period_closed ? '<span class="badge badge-neutral">Terkunci</span>' : ""}
      </div>

      ${
        !dayData.period_exists || ds.is_elapsed
          ? `<div class="grid-2-fixed" style="margin-bottom:14px;">
              <div class="metric-card">
                <div class="metric-label">Jatah Hari Ini</div>
                <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(ds.effective_available_formatted)}</div>
                <div class="metric-sub">Dasar ${escapeHtml(ds.daily_base_formatted)}</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Terpakai</div>
                <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(ds.actual_formatted)}</div>
                <div class="metric-sub">Dari jatah harian</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Sisa Kemarin</div>
                <div class="num ${ds.usable_opening_rollover < 0 ? "text-neg" : ds.usable_opening_rollover > 0 ? "text-pos" : ""}" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(ds.usable_opening_formatted)}</div>
                <div class="metric-sub">Sisa hari sebelumnya</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Sisa ke Besok</div>
                <div class="num ${ds.closing_rollover < 0 ? "text-neg" : ds.closing_rollover > 0 ? "text-pos" : ""}" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(ds.closing_rollover_formatted)}</div>
                <div class="metric-sub">Non-Harian: ${escapeHtml(ds.non_daily_spent_formatted || ds.special_budget_spending_formatted || ds.reward_formatted || "Rp0")}</div>
              </div>
            </div>`
          : `<div class="grid-2-fixed" style="margin-bottom:14px;">
              <div class="metric-card">
                <div class="metric-label">Jatah Harian Tanggal Ini</div>
                <div class="num" style="font-weight:800;font-size:var(--fs-headline);">${escapeHtml(ds.daily_base_formatted)}</div>
                <div class="metric-sub">${ds.is_custom_override ? "Dikunci custom" : "Hasil pembagian otomatis"}</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Status</div>
                <div style="font-weight:800;font-size:var(--fs-headline);">${ds.is_after_cutoff || ds.is_before_cutoff ? "Di luar batas periode" : "Belum jalan"}</div>
                <div class="metric-sub">${ds.is_before_cutoff || ds.is_after_cutoff ? "Tidak dihitung dalam jatah harian periode ini" : "Tanggal belum dimulai"}</div>
              </div>
            </div>`
      }

      ${
        !dayData.period_closed && !ds.is_before_cutoff && !ds.is_after_cutoff
          ? `<div class="cal-day-override-box">
              <h3 style="margin-bottom:6px;">Atur Jatah Harian Custom Tanggal Ini</h3>
              <form id="drawer-day-override-form" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <input id="day-ov-amount" type="text" class="input num" style="flex:1;min-width:140px;" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(ds.daily_base_budget))}" placeholder="Nominal jatah (Rp)" />
                <button type="submit" class="btn btn-primary btn-xs">Simpan Custom</button>
                ${
                  ds.is_custom_override
                    ? `<button type="button" class="btn btn-subtle btn-xs" id="btn-day-ov-reset">Reset Otomatis</button>`
                    : ""
                }
              </form>
            </div>`
          : ""
      }

      <div style="margin-bottom:18px;">
        <h3 style="margin-bottom:8px;">Belanja Harian (${dailyExpenses.length})</h3>
        <div class="list-stack" id="drawer-day-tx-list">${dailyExpensesHtml}</div>
        ${nonDailyExpensesHtml}
        ${incomesHtml}
      </div>

      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);">
        <h3 style="margin-bottom:10px;">Tambah Pengeluaran di Tanggal Ini</h3>
        ${
          dayData.period_closed
            ? '<div class="callout">Periode ini sudah dikunci. Buka kembali periode di Budget (Atur Budget) jika ingin menambah transaksi.</div>'
            : `
          <form id="drawer-cal-add-form">
            <div class="form-grid">
              <div class="field">
                <label for="cal-add-amount">Nominal (Rp)</label>
                <input id="cal-add-amount" name="amount" type="text" class="input num" placeholder="Contoh: 35.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="cal-add-cat">Kategori</label>
                <select id="cal-add-cat" name="category_id" class="select">
                  ${categories.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field field-full">
                <label for="cal-add-acc">Akun (Opsional)</label>
                <select id="cal-add-acc" name="account_id" class="select">
                  <option value="">(Tanpa Akun)</option>
                  ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field field-full">
                <label for="cal-add-desc">Catatan</label>
                <input id="cal-add-desc" name="description" type="text" class="input" placeholder="Contoh: Makan siang" />
              </div>
              <div class="field field-full">
                <label class="checkbox-row">
                  <input type="checkbox" name="is_reward" />
                  <span>Jangan potong jatah hari ini</span>
                </label>
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-block">Simpan Pengeluaran</button>
            </div>
          </form>
        `
        }
      </div>
    `,
    onMount(bodyEl) {
      // Simpan Jatah Custom tanggal ini
      bodyEl.querySelector("#drawer-day-override-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const raw = bodyEl.querySelector("#day-ov-amount")?.value;
        const parsed = parseNominal(raw);
        if (parsed === null || parsed < 0) {
          showToast("Masukkan nominal jatah custom yang valid.", { type: "error" });
          return;
        }
        try {
          const res = await api.saveCalendarOverrides({
            year: state.year,
            month: state.month,
            dates: [dateStr],
            custom_amount: parsed,
          });
          showToast(res.message, { type: "success" });
          await app.refreshMeta();
          await renderCalendarView(calContainer, app, { embeddedInBudget });
          await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });

      bodyEl.querySelector("#btn-day-ov-reset")?.addEventListener("click", async () => {
        try {
          const res = await api.saveCalendarOverrides({
            year: state.year,
            month: state.month,
            dates: [dateStr],
            reset_to_auto: true,
          });
          showToast(res.message, { type: "success" });
          await app.refreshMeta();
          await renderCalendarView(calContainer, app, { embeddedInBudget });
          await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });

      // Edit / Hapus langsung dari panel tanggal
      bodyEl.querySelectorAll("[data-edit-tx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const txId = Number(btn.dataset.editTx);
          const tx = dayData.expenses.find((t) => Number(t.id) === txId);
          if (tx) {
            openTransactionEditor(tx, {
              state,
              onSaved: async () => {
                await app.refreshMeta();
                await renderCalendarView(calContainer, app, { embeddedInBudget });
                await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
              },
            });
          }
        });
      });

      bodyEl.querySelectorAll("[data-del-tx]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const txId = Number(btn.dataset.delTx);
          const ok = await confirmDialog({
            title: "Hapus transaksi ini?",
            message: "Saldo dompet dan sisa budget harian akan dikembalikan otomatis.",
            okLabel: "Hapus",
            danger: true,
          });
          if (!ok) return;
          try {
            const res = await api.deleteTransaction(txId);
            showToast(res.message, {
              type: "success",
              actionLabel: "Urungkan",
              onAction: async () => {
                await api.restoreTransaction(txId);
                await app.refreshMeta();
                await renderCalendarView(calContainer, app, { embeddedInBudget });
                await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
                showToast("Transaksi dipulihkan.", { type: "success" });
              },
            });
            await app.refreshMeta();
            await renderCalendarView(calContainer, app, { embeddedInBudget });
            await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
        });
      });

      bodyEl.querySelectorAll("[data-edit-inc]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const incId = Number(btn.dataset.editInc);
          const inc = dayData.incomes.find((i) => Number(i.id) === incId);
          if (inc) {
            openIncomeDrawer({
              accounts: state.meta?.accounts || [],
              income: inc,
              state,
              onSaved: async () => {
                await app.refreshMeta();
                await renderCalendarView(calContainer, app, { embeddedInBudget });
                await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
              },
            });
          }
        });
      });

      bodyEl.querySelectorAll("[data-del-inc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const incId = Number(btn.dataset.delInc);
          const ok = await confirmDialog({
            title: "Hapus catatan pemasukan ini?",
            message: "Saldo rekening tujuan akan disesuaikan kembali.",
            okLabel: "Hapus Pemasukan",
            danger: true,
          });
          if (!ok) return;
          try {
            const res = await api.deleteIncome(incId);
            showToast(res.message || "Catatan pemasukan berhasil dihapus.", {
              type: "success",
              actionLabel: "Urungkan",
              onAction: async () => {
                await api.restoreIncome(incId);
                await app.refreshMeta();
                await renderCalendarView(calContainer, app, { embeddedInBudget });
                await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
                showToast("Pemasukan dipulihkan kembali.", { type: "success" });
              },
            });
            await app.refreshMeta();
            await renderCalendarView(calContainer, app, { embeddedInBudget });
            await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
        });
      });

      // Tambah Pengeluaran Cepat di tanggal ini
      bodyEl.querySelector("#drawer-cal-add-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.createTransaction({
            transaction_date: dateStr,
            amount: String(fd.get("amount") || ""),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            description: String(fd.get("description") || ""),
            is_reward: fd.get("is_reward") === "on",
            is_complete: true,
          });
          showToast(res.message, { type: "success" });
          await app.refreshMeta();
          await renderCalendarView(calContainer, app, { embeddedInBudget });
          await openCalendarDayDrawer(dateStr, calContainer, app, embeddedInBudget);
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}
