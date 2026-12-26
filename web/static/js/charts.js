/* Grafik SVG responsif tanpa CDN untuk Ringkasan, Analitik, dan Kekayaan */

import { escapeHtml, formatCompactAxis, formatRupiah, isPrivacyMode } from "./utils.js";

function emptyChartHtml(title, subtitle) {
  return `
    <div class="empty-state" style="padding: 24px 14px;">
      <h3>${escapeHtml(title)}</h3>
      <p style="margin-bottom:0;">${escapeHtml(subtitle)}</p>
    </div>
  `;
}

function niceUpperBound(maxVal) {
  const safe = Math.max(50_000, Number(maxVal) || 0);
  if (safe <= 200_000) return Math.ceil(safe / 25_000) * 25_000;
  if (safe <= 1_000_000) return Math.ceil(safe / 100_000) * 100_000;
  if (safe <= 5_000_000) return Math.ceil(safe / 500_000) * 500_000;
  return Math.ceil(safe / 1_000_000) * 1_000_000;
}

function compactRpLabel(val) {
  const num = Number(val) || 0;
  if (Math.abs(num) === 0) return "Rp0";
  return `Rp${formatCompactAxis(num)}`;
}

/**
 * 1. Laju Belanja Periode Ini (akumulasi belanja harian vs garis ideal + perkiraan akhir)
 */
export function renderPeriodBurnUpChart(
  container,
  dailySeries,
  projection,
  { periodExists = true, compact = false, totalBudget = 0 } = {}
) {
  if (!container) return;
  const rows = Array.isArray(dailySeries) ? dailySeries : [];
  if (rows.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada data periode",
      "Catat pengeluaran pertama supaya laju belanja periode ini tampil di sini."
    );
    return;
  }

  const elapsedRows = rows
    .map((d, idx) => ({ d, idx }))
    .filter((it) => !it.d.is_future && it.d.cumulative_daily !== null && it.d.cumulative_daily !== undefined);
  const hasAnySpend = elapsedRows.some((it) => Number(it.d.cumulative_daily || 0) > 0);
  const hasIdeal = periodExists && rows.some((d) => Number(d.ideal_cumulative || 0) > 0);

  if (!hasAnySpend && !hasIdeal) {
    container.innerHTML = emptyChartHtml(
      "Laju belanja siap dipakai",
      "Atur target budget periode ini atau catat transaksi pertama agar garis laju muncul."
    );
    return;
  }

  const W = compact ? 420 : 760;
  const H = compact ? 186 : 246;
  const pad = compact
    ? { top: 20, right: 16, bottom: 26, left: 48 }
    : { top: 24, right: 56, bottom: 32, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const n = rows.length;
  const xAt = (idx) => (n <= 1 ? pad.left + plotW / 2 : pad.left + (idx / (n - 1)) * plotW);

  const canProject = Boolean(
    projection &&
      projection.has_enough_data &&
      elapsedRows.length > 0 &&
      elapsedRows[elapsedRows.length - 1].idx < n - 1 &&
      projection.projected_end_daily !== null &&
      projection.projected_end_daily !== undefined
  );
  const projEndVal = canProject ? Number(projection.projected_end_daily || 0) : 0;

  const maxCandidate = Math.max(
    Number(totalBudget || 0),
    ...rows.map((d) => Number(d.ideal_cumulative || 0)),
    ...elapsedRows.map((it) => Number(it.d.cumulative_daily || 0)),
    projEndVal
  );
  const niceMax = niceUpperBound(maxCandidate * 1.06);
  const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;

  const ticks = compact ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1];
  const yAxisFont = isPrivacyMode() ? "8.5" : compact ? "10" : "11";
  const gridLines = ticks
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${(W - pad.right).toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="${yAxisFont}">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  let idealLine = "";
  if (hasIdeal) {
    const idealPts = rows.map((d, idx) => `${xAt(idx).toFixed(1)},${yScale(d.ideal_cumulative).toFixed(1)}`).join(" ");
    idealLine = `<polyline points="${idealPts}" fill="none" stroke="var(--chart-ideal)" stroke-width="1.8" stroke-dasharray="5 5" />`;
  }

  let actualLine = "";
  let actualArea = "";
  let todayDot = "";
  let todayLabel = "";
  if (elapsedRows.length > 0) {
    const pts = elapsedRows.map((it) => `${xAt(it.idx).toFixed(1)},${yScale(it.d.cumulative_daily).toFixed(1)}`);
    const last = elapsedRows[elapsedRows.length - 1];
    const firstX = xAt(elapsedRows[0].idx).toFixed(1);
    const lastX = xAt(last.idx).toFixed(1);
    const lastY = yScale(last.d.cumulative_daily).toFixed(1);
    const baseY = (pad.top + plotH).toFixed(1);
    actualArea = `<polygon points="${firstX},${baseY} ${pts.join(" ")} ${lastX},${baseY}" fill="var(--chart-daily)" fill-opacity="0.10" />`;
    actualLine = `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--chart-daily)" stroke-width="${compact ? "2.4" : "2.8"}" stroke-linecap="round" stroke-linejoin="round" />`;
    todayDot = `<circle cx="${lastX}" cy="${lastY}" r="${compact ? "3.8" : "4.5"}" fill="var(--chart-daily)" stroke="var(--bg-surface)" stroke-width="2" />`;
    if (!compact) {
      todayLabel = `<text x="${lastX}" y="${Math.max(12, Number(lastY) - 9).toFixed(1)}" text-anchor="middle" fill="var(--text-primary)" font-size="10.5" font-weight="700">${escapeHtml(formatCompactAxis(last.d.cumulative_daily))}</text>`;
    }
  }

  let projLine = "";
  let projEndMarker = "";
  if (canProject) {
    const last = elapsedRows[elapsedRows.length - 1];
    const lx = xAt(last.idx);
    const ly = yScale(last.d.cumulative_daily);
    const ex = xAt(n - 1);
    const ey = yScale(projEndVal);
    const isOver = projection.status === "lewat";
    const projColor = isOver ? "var(--chart-spike)" : "var(--chart-daily)";
    projLine = `<line x1="${lx.toFixed(1)}" y1="${ly.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="${projColor}" stroke-width="2" stroke-dasharray="4 4" />`;
    projEndMarker = `<circle cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="4" fill="${projColor}" stroke="var(--bg-surface)" stroke-width="1.5" />`;
    if (!compact) {
      projEndMarker += `<text x="${(ex + 6).toFixed(1)}" y="${(ey + 4).toFixed(1)}" fill="${projColor}" font-size="10.5" font-weight="700">${escapeHtml(formatCompactAxis(projEndVal))}</text>`;
    }
  }

  const labelIndices = new Set([0, n - 1]);
  if (n >= 7) {
    const mid = Math.floor((n - 1) / 2);
    labelIndices.add(mid);
    if (!compact && n >= 16) {
      labelIndices.add(Math.floor((n - 1) / 4));
      labelIndices.add(Math.floor(((n - 1) * 3) / 4));
    }
  }
  const xLabels = Array.from(labelIndices)
    .sort((a, b) => a - b)
    .map((idx) => {
      const anchor = idx === 0 ? "start" : idx === n - 1 ? "end" : "middle";
      return `<text x="${xAt(idx).toFixed(1)}" y="${H - 8}" text-anchor="${anchor}" fill="var(--chart-axis)" font-size="${compact ? "10" : "10.5"}">${escapeHtml(rows[idx].day_label || "")}</text>`;
    })
    .join("");

  const insufficientMsg =
    projection && !projection.has_enough_data && projection.projection_message
      ? `<p class="chart-note">${escapeHtml(projection.projection_message)}</p>`
      : "";

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Laju Belanja Periode Ini">
        ${gridLines}
        ${idealLine}
        ${actualArea}
        ${actualLine}
        ${projLine}
        ${todayDot}
        ${projEndMarker}
        ${todayLabel}
        ${xLabels}
        <line class="chart-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="chart-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch is-line" style="background:var(--chart-daily)"></i>Belanja harian</span>
      ${hasIdeal ? '<span class="legend-item"><i class="legend-swatch is-dash" style="border-color:var(--chart-ideal)"></i>Target ideal</span>' : ""}
      ${canProject ? `<span class="legend-item"><i class="legend-swatch is-dash" style="border-color:${projection.status === "lewat" ? "var(--chart-spike)" : "var(--chart-daily)"}"></i>Perkiraan akhir</span>` : ""}
    </div>
    ${compact ? "" : insufficientMsg}
  `;

  const wrap = container.querySelector(".chart-wrap");
  const svg = container.querySelector("svg");
  const crosshair = container.querySelector(".chart-crosshair");
  const hit = container.querySelector(".chart-hit-area");
  const tip = container.querySelector(".chart-tooltip");

  const showAt = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    const rawIdx = n <= 1 ? 0 : Math.round(((relX - pad.left) / plotW) * (n - 1));
    const idx = Math.max(0, Math.min(n - 1, rawIdx));
    const d = rows[idx];
    const cx = xAt(idx);
    crosshair.setAttribute("x1", cx.toFixed(1));
    crosshair.setAttribute("x2", cx.toFixed(1));
    crosshair.setAttribute("visibility", "visible");

    const actualVal = d.cumulative_daily;
    tip.innerHTML = `
      <div class="tip-title">${escapeHtml(d.day_label)}</div>
      ${actualVal !== null && actualVal !== undefined ? `<div>Total terpakai: <b class="num">${escapeHtml(formatRupiah(actualVal))}</b></div>` : `<div>Status: <b>Belum berjalan</b></div>`}
      ${hasIdeal ? `<div>Target ideal: <b class="num">${escapeHtml(formatRupiah(d.ideal_cumulative || 0))}</b></div>` : ""}
      ${!d.is_future ? `<div>Belanja hari ini: <b class="num">${escapeHtml(formatRupiah(d.daily_spent || 0))}</b></div>` : ""}
    `;
    tip.hidden = false;
    const half = (tip.offsetWidth || 120) / 2 + 6;
    const cxPx = (cx / W) * rect.width;
    tip.style.left = `${Math.max(half, Math.min(rect.width - half, cxPx))}px`;
    tip.style.top = "6px";
    tip.style.transform = "translate(-50%, 0)";
  };

  hit.addEventListener("mousemove", (ev) => showAt(ev.clientX));
  hit.addEventListener("click", (ev) => showAt(ev.clientX));
  hit.addEventListener("touchstart", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  hit.addEventListener("touchmove", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

/**
 * 2. Pola Belanja Harian (batang harian + garis kebiasaan + garis belanja normal + hari lonjakan + titik Non-Harian)
 */
export function renderDailyPatternChart(container, dailySeries, dailyStats) {
  if (!container) return;
  const rows = (Array.isArray(dailySeries) ? dailySeries : []).filter((d) => !d.is_future);
  if (rows.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada pola harian",
      "Setelah beberapa hari berjalan, arah kebiasaan dan hari lonjakan akan terlihat di sini."
    );
    return;
  }

  const stats = dailyStats || {};
  const medianVal = Number(stats.median_daily || 0);
  const maxVal = Math.max(
    medianVal,
    ...rows.map((d) => Math.max(Number(d.daily_spent || 0), Number(d.ewma_smoothed ?? d.ma7_smoothed ?? 0)))
  );
  const niceMax = niceUpperBound(maxVal * 1.12);

  const W = 760;
  const H = 250;
  const pad = { top: 26, right: 20, bottom: 32, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
  const slotW = plotW / rows.length;
  const barW = Math.max(6, Math.min(20, slotW * 0.6));
  const xCenter = (idx) => pad.left + slotW * idx + slotW / 2;

  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const gridLines = ticks
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="${isPrivacyMode() ? "8.5" : "11"}">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  const labelStep = Math.max(1, Math.ceil(rows.length / 8));
  const bars = rows
    .map((d, idx) => {
      const cx = xCenter(idx);
      const amt = Number(d.daily_spent || 0);
      const y = yScale(amt);
      const h = Math.max(amt > 0 ? 2 : 0, pad.top + plotH - y);
      const barFill = d.is_spike ? "var(--tone-red-bg)" : "var(--chart-daily-soft)";
      const barStroke = d.is_spike ? "var(--chart-spike)" : "none";
      const spikeDot = d.is_spike
        ? `<circle cx="${cx.toFixed(1)}" cy="${Math.max(pad.top + 4, y).toFixed(1)}" r="4.5" fill="var(--chart-spike)" stroke="var(--bg-surface)" stroke-width="1.6" />`
        : "";
      const nonDailyMark =
        Number(d.non_daily_spent || 0) > 0
          ? `<rect x="${(cx - 3).toFixed(1)}" y="${Math.max(pad.top - 10, y - 13).toFixed(1)}" width="6" height="6" rx="2" fill="var(--chart-terracotta)" />`
          : "";
      const showLbl = idx === 0 || idx === rows.length - 1 || idx % labelStep === 0;
      const xLbl = showLbl
        ? `<text x="${cx.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">${escapeHtml(d.day_label || "")}</text>`
        : "";
      return `
        <rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="4" fill="${barFill}" stroke="${barStroke}" stroke-width="${d.is_spike ? "1.2" : "0"}" />
        ${spikeDot}
        ${nonDailyMark}
        ${xLbl}
      `;
    })
    .join("");

  const medianY = yScale(medianVal);
  const medianLine =
    medianVal > 0
      ? `
        <line x1="${pad.left}" y1="${medianY.toFixed(1)}" x2="${W - pad.right}" y2="${medianY.toFixed(1)}" stroke="var(--chart-ideal)" stroke-width="1.6" stroke-dasharray="6 4" />
        <text x="${W - pad.right}" y="${Math.max(14, medianY - 5).toFixed(1)}" text-anchor="end" fill="var(--text-secondary)" font-size="10.5" font-weight="700">Normal ${escapeHtml(formatCompactAxis(medianVal))}</text>
      `
      : "";

  const trendPts = rows
    .map((d, idx) => {
      const val = d.ewma_smoothed ?? d.ma7_smoothed;
      if (val === null || val === undefined) return null;
      return `${xCenter(idx).toFixed(1)},${yScale(val).toFixed(1)}`;
    })
    .filter(Boolean);
  const trendLine =
    trendPts.length >= 2
      ? `<polyline points="${trendPts.join(" ")}" fill="none" stroke="var(--chart-daily)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />`
      : "";

  const hasSpikes = rows.some((d) => d.is_spike);
  const hasNonDaily = rows.some((d) => Number(d.non_daily_spent || 0) > 0);

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Pola Belanja Harian">
        ${gridLines}
        ${bars}
        ${medianLine}
        ${trendLine}
        <line class="chart-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="chart-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily-soft)"></i>Harian</span>
      <span class="legend-item"><i class="legend-swatch is-line" style="background:var(--chart-daily)"></i>Arah kebiasaan</span>
      ${medianVal > 0 ? '<span class="legend-item"><i class="legend-swatch is-dash" style="border-color:var(--chart-ideal)"></i>Belanja normal</span>' : ""}
      ${hasSpikes ? '<span class="legend-item"><i class="legend-swatch is-dot" style="background:var(--chart-spike)"></i>Hari lonjakan</span>' : ""}
      ${hasNonDaily ? '<span class="legend-item"><i class="legend-swatch" style="background:var(--chart-terracotta)"></i>Ada Non-Harian</span>' : ""}
    </div>
    ${stats.spike_summary ? `<p class="chart-note">${escapeHtml(stats.spike_summary)}</p>` : ""}
  `;

  const wrap = container.querySelector(".chart-wrap");
  const svg = container.querySelector("svg");
  const crosshair = container.querySelector(".chart-crosshair");
  const hit = container.querySelector(".chart-hit-area");
  const tip = container.querySelector(".chart-tooltip");

  const showAt = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    const idx = Math.max(0, Math.min(rows.length - 1, Math.floor((relX - pad.left) / slotW)));
    const d = rows[idx];
    const cx = xCenter(idx);
    crosshair.setAttribute("x1", cx.toFixed(1));
    crosshair.setAttribute("x2", cx.toFixed(1));
    crosshair.setAttribute("visibility", "visible");

    const habitVal = d.ewma_smoothed ?? d.ma7_smoothed ?? 0;
    tip.innerHTML = `
      <div class="tip-title">${escapeHtml(d.day_label)}${d.is_spike ? " (Hari lonjakan)" : ""}</div>
      <div>Harian: <b class="num">${escapeHtml(formatRupiah(d.daily_spent || 0))}</b></div>
      <div>Arah kebiasaan: <b class="num">${escapeHtml(formatRupiah(habitVal))}</b></div>
      ${Number(d.non_daily_spent || 0) > 0 ? `<div>Non-Harian: <b class="num">${escapeHtml(formatRupiah(d.non_daily_spent))}</b></div>` : ""}
    `;
    tip.hidden = false;
    const half = (tip.offsetWidth || 130) / 2 + 6;
    const cxPx = (cx / W) * rect.width;
    tip.style.left = `${Math.max(half, Math.min(rect.width - half, cxPx))}px`;
    tip.style.top = "6px";
    tip.style.transform = "translate(-50%, 0)";
  };

  hit.addEventListener("mousemove", (ev) => showAt(ev.clientX));
  hit.addEventListener("click", (ev) => showAt(ev.clientX));
  hit.addEventListener("touchstart", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  hit.addEventListener("touchmove", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

/**
 * 3. Pengeluaran per Kategori (2 blok bullet bar Harian & Non-Harian langsung tampil) + 5 Pengeluaran Terbesar
 */
export function renderCategoryBulletSection(
  container,
  categoryMap,
  topTransactions,
  { onSelectCategory = null, showTopTransactions = true, scopeFilter = "all" } = {}
) {
  if (!container) return;
  const cmap = categoryMap || {};
  const dailyCats = Array.isArray(cmap.daily_categories) ? cmap.daily_categories : [];
  const nonDailyCats = Array.isArray(cmap.non_daily_categories) ? cmap.non_daily_categories : [];
  const topList = Array.isArray(topTransactions) ? topTransactions : [];

  const showDaily = scopeFilter === "all" || scopeFilter === "daily";
  const showNonDaily = scopeFilter === "all" || scopeFilter === "non_daily";

  if (
    (scopeFilter === "all" && dailyCats.length === 0 && nonDailyCats.length === 0) ||
    (scopeFilter === "daily" && dailyCats.length === 0) ||
    (scopeFilter === "non_daily" && nonDailyCats.length === 0)
  ) {
    const emptyTitle =
      scopeFilter === "daily"
        ? "Belum ada pengeluaran Harian"
        : scopeFilter === "non_daily"
          ? "Belum ada pengeluaran Non-Harian"
          : "Belum ada pengeluaran kategori";
    const emptySub =
      scopeFilter === "daily"
        ? "Catat belanja harian pertamamu supaya progres kategori Harian tampil di sini."
        : scopeFilter === "non_daily"
          ? "Tambahkan kategori Non-Harian atau catat pengeluaran Non-Harian untuk melihat progresnya."
          : "Catat pengeluaran pertama supaya pembagian Harian dan Non-Harian langsung terlihat.";
    container.innerHTML = emptyChartHtml(emptyTitle, emptySub);
    return;
  }

  const maxDaily = Math.max(
    1,
    ...dailyCats.map((c) => Math.max(Number(c.spent || 0), Number(c.allocated || 0)))
  );
  const maxNonDaily = Math.max(
    1,
    ...nonDailyCats.map((c) => Math.max(Number(c.spent || 0), Number(c.allocated || 0)))
  );

  const renderDailyRows = () =>
    dailyCats.length
      ? dailyCats
          .map((c) => {
            const spent = Number(c.spent || 0);
            const alloc = Number(c.allocated || 0);
            const fillW = Math.min(100, (spent / maxDaily) * 100);
            const tickPos = alloc > 0 ? Math.min(100, (alloc / maxDaily) * 100) : null;
            const fillTone = c.is_over ? "is-over" : Number(c.used_pct || 0) >= 85 && alloc > 0 ? "is-tight" : "is-daily";
            const momHtml =
              c.mom_delta_pct !== null && c.mom_delta_pct !== undefined
                ? `<span class="badge ${Number(c.mom_delta_pct) > 0 ? "badge-red" : Number(c.mom_delta_pct) < 0 ? "badge-green" : "badge-neutral"} num">${Number(c.mom_delta_pct) > 0 ? "+" : ""}${Math.round(Number(c.mom_delta_pct))}% vs lalu</span>`
                : "";
            const isBtn = Boolean(c.category_id && typeof onSelectCategory === "function");
            const tag = isBtn ? "button" : "div";
            const attrs = isBtn
              ? `type="button" class="bullet-row is-clickable" data-bullet-cat-id="${c.category_id}"`
              : `class="bullet-row"`;
            return `
              <${tag} ${attrs}>
                <div class="bullet-row-head">
                  <span class="bullet-name">
                    ${escapeHtml(c.category_name)}
                    <span class="bullet-count">${Number(c.tx_count || 0)}x</span>
                    ${momHtml}
                  </span>
                  <span class="bullet-val num">
                    <strong>${escapeHtml(c.spent_formatted || "Rp0")}</strong>
                    <span class="text-muted">${alloc > 0 ? ` / ${escapeHtml(c.allocated_formatted)}` : ""} (${Math.round(Number(c.pct_of_total || 0))}%)</span>
                  </span>
                </div>
                <div class="bullet-track">
                  <div class="bullet-fill ${fillTone}" style="width:${fillW.toFixed(1)}%"></div>
                  ${tickPos !== null ? `<span class="bullet-target-tick" style="left:${tickPos.toFixed(1)}%" title="Target ${escapeHtml(c.allocated_formatted)}"></span>` : ""}
                </div>
              </${tag}>
            `;
          })
          .join("")
      : `<p class="text-muted" style="font-size:0.82rem;margin:0;">Belum ada kategori Harian.</p>`;

  const renderNonDailyRows = () =>
    nonDailyCats.length
      ? nonDailyCats
          .map((c) => {
            const spent = Number(c.spent || 0);
            const alloc = Number(c.allocated || 0);
            const fillW = Math.min(100, (spent / maxNonDaily) * 100);
            const tickPos = alloc > 0 ? Math.min(100, (alloc / maxNonDaily) * 100) : null;
            const statusCls =
              c.status === "over" ? "badge-red" : c.status === "safe" ? "badge-green" : "badge-neutral";
            const fillTone = c.status === "over" ? "is-over" : "is-nondaily";
            const isBtn = Boolean(c.category_id && typeof onSelectCategory === "function");
            const tag = isBtn ? "button" : "div";
            const attrs = isBtn
              ? `type="button" class="bullet-row is-clickable" data-bullet-cat-id="${c.category_id}"`
              : `class="bullet-row"`;
            return `
              <${tag} ${attrs}>
                <div class="bullet-row-head">
                  <span class="bullet-name">
                    ${escapeHtml(c.category_name)}
                    <span class="bullet-count">${Number(c.tx_count || 0)}x</span>
                    <span class="badge ${statusCls} num">${escapeHtml(c.status_label || "Tanpa batas")}</span>
                  </span>
                  <span class="bullet-val num">
                    <strong>${escapeHtml(c.spent_formatted || "Rp0")}</strong>
                    <span class="text-muted">${alloc > 0 ? ` / ${escapeHtml(c.allocated_formatted)}` : ""}</span>
                  </span>
                </div>
                <div class="bullet-track">
                  <div class="bullet-fill ${fillTone}" style="width:${fillW.toFixed(1)}%"></div>
                  ${tickPos !== null ? `<span class="bullet-target-tick" style="left:${tickPos.toFixed(1)}%" title="Batas ${escapeHtml(c.allocated_formatted)}"></span>` : ""}
                </div>
              </${tag}>
            `;
          })
          .join("")
      : `<p class="text-muted" style="font-size:0.82rem;margin:0;">Belum ada pengeluaran Non-Harian.</p>`;

  const topHtml =
    showTopTransactions && topList.length > 0
      ? `
        <div class="bullet-subblock">
          <div class="bullet-group-head">
            <h3>5 Pengeluaran Terbesar</h3>
            <span class="text-muted" style="font-size:0.76rem;">Gabungan Harian dan Non-Harian</span>
          </div>
          <ol class="top-tx-list">
            ${topList
              .map(
                (tx) => `
              <li class="top-tx-row">
                <div class="top-tx-main">
                  <div class="top-tx-title">
                    <span>${escapeHtml(tx.title)}</span>
                    <span class="badge ${tx.is_non_daily ? "badge-terracotta" : "badge-teal"}">${escapeHtml(tx.scope_label || (tx.is_non_daily ? "Non-Harian" : "Harian"))}</span>
                  </div>
                  <div class="top-tx-sub">${escapeHtml(tx.date_label)} | ${escapeHtml(tx.category_name)} | ${escapeHtml(tx.account_name)}</div>
                </div>
                <strong class="top-tx-amt num">${escapeHtml(tx.amount_formatted)}</strong>
              </li>
            `
              )
              .join("")}
          </ol>
        </div>
      `
      : "";

  const dailyBlockHtml = showDaily
    ? `
      <div class="bullet-subblock">
        <div class="bullet-group-head">
          <h3>Harian</h3>
          <span class="num text-muted" style="font-size:0.8rem;font-weight:700;">${escapeHtml(cmap.daily_spent_formatted || "Rp0")}</span>
        </div>
        <div class="bullet-list">${renderDailyRows()}</div>
      </div>
    `
    : "";

  const nonDailyBlockHtml = showNonDaily
    ? `
      <div class="bullet-subblock">
        <div class="bullet-group-head">
          <h3>Non-Harian</h3>
          <span class="num text-muted" style="font-size:0.8rem;font-weight:700;">${escapeHtml(cmap.non_daily_spent_formatted || "Rp0")}</span>
        </div>
        <div class="bullet-list">${renderNonDailyRows()}</div>
      </div>
    `
    : "";

  container.innerHTML = `
    ${scopeFilter === "all" && cmap.top_concentration_summary ? `<p class="chart-note" style="margin-top:0;margin-bottom:14px;">${escapeHtml(cmap.top_concentration_summary)}</p>` : ""}
    <div class="bullet-groups-stack">
      ${dailyBlockHtml}
      ${nonDailyBlockHtml}
      ${topHtml}
    </div>
  `;

  if (typeof onSelectCategory === "function") {
    container.querySelectorAll("[data-bullet-cat-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = Number(btn.dataset.bulletCatId);
        if (cid) onSelectCategory(cid);
      });
    });
  }
}

/**
 * 4a. Pola Hari (Senin sampai Minggu berbasis belanja normal + rentang umum)
 */
export function renderWeekdayMedianChart(container, weekdayPattern, weekdaySummary) {
  if (!container) return;
  const rows = Array.isArray(weekdayPattern) ? weekdayPattern : [];
  if (rows.length === 0 || rows.every((r) => Number(r.median_spent || 0) <= 0 && Number(r.q3_spent || 0) <= 0)) {
    container.innerHTML = emptyChartHtml(
      "Belum cukup data pola hari",
      weekdaySummary || "Pola belanja tiap hari akan tampil setelah minimal 4 hari tercatat."
    );
    return;
  }

  const maxVal = Math.max(
    50_000,
    ...rows.map((r) => Math.max(Number(r.median_spent || 0), Number(r.q3_spent || 0)))
  );
  const niceMax = niceUpperBound(maxVal * 1.15);

  const W = 460;
  const H = 232;
  const pad = { top: 28, right: 14, bottom: 30, left: 48 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
  const slotW = plotW / rows.length;
  const barW = Math.min(34, slotW * 0.54);

  const gridLines = [0, 0.5, 1]
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="${isPrivacyMode() ? "8.5" : "10.5"}">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  const bars = rows
    .map((r, idx) => {
      const cx = pad.left + idx * slotW + slotW / 2;
      const med = Number(r.median_spent || 0);
      const q1 = Number(r.q1_spent || 0);
      const q3 = Number(r.q3_spent || 0);
      const yTop = yScale(med);
      const h = Math.max(med > 0 ? 2 : 0, pad.top + plotH - yTop);
      const fill = r.is_highest ? "var(--chart-terracotta)" : "var(--chart-daily)";
      const whisker =
        q3 > q1
          ? `
            <line x1="${cx.toFixed(1)}" y1="${yScale(q3).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yScale(q1).toFixed(1)}" stroke="var(--text-secondary)" stroke-width="1.6" />
            <line x1="${(cx - 5).toFixed(1)}" y1="${yScale(q3).toFixed(1)}" x2="${(cx + 5).toFixed(1)}" y2="${yScale(q3).toFixed(1)}" stroke="var(--text-secondary)" stroke-width="1.6" />
            <line x1="${(cx - 5).toFixed(1)}" y1="${yScale(q1).toFixed(1)}" x2="${(cx + 5).toFixed(1)}" y2="${yScale(q1).toFixed(1)}" stroke="var(--text-secondary)" stroke-width="1.6" />
          `
          : "";
      const valLabelY = Math.max(12, Math.min(yTop, yScale(q3)) - 6);
      const shortDay = String(r.weekday_label || "").slice(0, 3);
      return `
        <g class="wd-group" data-idx="${idx}" style="cursor:pointer;">
          <rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="5" fill="${fill}" fill-opacity="0.88" />
          ${whisker}
          <text x="${cx.toFixed(1)}" y="${valLabelY.toFixed(1)}" text-anchor="middle" fill="${r.is_highest ? "var(--accent-terracotta-text)" : "var(--text-secondary)"}" font-size="10" font-weight="700">${escapeHtml(formatCompactAxis(med))}</text>
          <text x="${cx.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="${r.is_highest ? "var(--text-primary)" : "var(--chart-axis)"}" font-size="11" font-weight="${r.is_highest ? "800" : "600"}">${escapeHtml(shortDay)}</text>
        </g>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Pola Hari Senin sampai Minggu">
        ${gridLines}
        ${bars}
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily)"></i>Belanja normal</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-terracotta)"></i>Paling tinggi</span>
      <span class="legend-item"><i class="legend-swatch is-whisker"></i>Rentang umum</span>
    </div>
    ${weekdaySummary ? `<p class="chart-note">${escapeHtml(weekdaySummary)}</p>` : ""}
  `;

  const wrap = container.querySelector(".chart-wrap");
  const tip = container.querySelector(".chart-tooltip");
  const showTip = (el, clientX) => {
    const r = rows[Number(el.dataset.idx)];
    if (!r) return;
    const rect = wrap.getBoundingClientRect();
    const xPx = Math.max(82, Math.min(rect.width - 82, clientX - rect.left));
    tip.innerHTML = `
      <div class="tip-title">${escapeHtml(r.weekday_label)} (${Number(r.sample_count || 0)} hari)</div>
      <div>Belanja normal: <b class="num">${escapeHtml(r.median_spent_formatted || "Rp0")}</b></div>
      <div>Rentang umum: <b class="num">${escapeHtml(compactRpLabel(r.q1_spent))} - ${escapeHtml(compactRpLabel(r.q3_spent))}</b></div>
    `;
    tip.hidden = false;
    tip.style.left = `${xPx}px`;
    tip.style.top = "8px";
    tip.style.transform = "translate(-50%, 0)";
  };
  wrap.querySelectorAll(".wd-group").forEach((g) => {
    g.addEventListener("mouseenter", (ev) => showTip(g, ev.clientX));
    g.addEventListener("click", (ev) => showTip(g, ev.clientX));
    g.addEventListener("touchstart", (ev) => { if (ev.touches[0]) showTip(g, ev.touches[0].clientX); }, { passive: true });
  });
  wrap.addEventListener("mouseleave", () => {
    tip.hidden = true;
  });
}

/**
 * 4b. Tren Antar Periode (stacked bar Harian + Non-Harian + garis Pemasukan + label Tersimpan X%)
 */
export function renderPeriodTrendsChart(container, periodTrends, savedSummary) {
  if (!container) return;
  const rows = Array.isArray(periodTrends) ? periodTrends : [];
  if (rows.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada tren antar periode",
      "Perbandingan beberapa periode terakhir akan tampil setelah ada catatan."
    );
    return;
  }

  const maxVal = Math.max(
    100_000,
    ...rows.map((r) => Math.max(Number(r.total_spent || 0), Number(r.income_total || 0)))
  );
  const niceMax = niceUpperBound(maxVal * 1.18);

  const W = 460;
  const H = 232;
  const pad = { top: 34, right: 16, bottom: 34, left: 50 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
  const slotW = plotW / rows.length;
  const barW = Math.min(48, slotW * 0.52);
  const xCenter = (idx) => pad.left + idx * slotW + slotW / 2;

  const gridLines = [0, 0.5, 1]
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="${isPrivacyMode() ? "8.5" : "10.5"}">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  const bars = rows
    .map((r, idx) => {
      const cx = xCenter(idx);
      const daily = Number(r.daily_spent || 0);
      const nonDaily = Number(r.non_daily_spent || 0);
      const total = daily + nonDaily;
      const baseY = pad.top + plotH;
      const yDaily = yScale(daily);
      const hDaily = Math.max(daily > 0 ? 2 : 0, baseY - yDaily);
      const yTop = yScale(total);
      const hNonDaily = Math.max(nonDaily > 0 ? 2 : 0, yDaily - yTop);
      const topMark = Math.min(yTop, yScale(Number(r.income_total || 0)));
      const savedShort = r.saved_label === "Lewat pemasukan"
        ? "Lewat"
        : r.saved_pct !== null && r.saved_pct !== undefined
          ? `${Math.round(Number(r.saved_pct))}% sisa`
          : "";
      const savedColor =
        r.saved_label === "Lewat pemasukan"
          ? "var(--tone-red-text)"
          : r.income_total > 0
            ? "var(--tone-green-text)"
            : "var(--chart-axis)";
      return `
        <g class="pt-group" data-idx="${idx}" style="cursor:pointer;">
          <rect x="${(cx - barW / 2).toFixed(1)}" y="${yDaily.toFixed(1)}" width="${barW.toFixed(1)}" height="${hDaily.toFixed(1)}" rx="4" fill="var(--chart-daily)" />
          <rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${hNonDaily.toFixed(1)}" rx="4" fill="var(--chart-terracotta)" />
          ${savedShort ? `<text x="${cx.toFixed(1)}" y="${Math.max(13, topMark - 10).toFixed(1)}" text-anchor="middle" fill="${savedColor}" font-size="10" font-weight="700">${escapeHtml(savedShort)}</text>` : ""}
          <text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">${escapeHtml(String(r.period_label || "").slice(0, 12))}</text>
        </g>
      `;
    })
    .join("");

  const hasIncome = rows.some((r) => Number(r.income_total || 0) > 0);
  const incPts = rows.map((r, idx) => `${xCenter(idx).toFixed(1)},${yScale(r.income_total || 0).toFixed(1)}`);
  const incLine =
    hasIncome && rows.length >= 2
      ? `<polyline points="${incPts.join(" ")}" fill="none" stroke="var(--chart-income)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />`
      : "";
  const incDots = hasIncome
    ? rows
        .map(
          (r, idx) =>
            `<circle cx="${xCenter(idx).toFixed(1)}" cy="${yScale(r.income_total || 0).toFixed(1)}" r="4.2" fill="var(--chart-income)" stroke="var(--bg-surface)" stroke-width="1.8" />`
        )
        .join("")
    : "";

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Tren Antar Periode">
        ${gridLines}
        ${bars}
        ${incLine}
        ${incDots}
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily)"></i>Harian</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-terracotta)"></i>Non-Harian</span>
      ${hasIncome ? '<span class="legend-item"><i class="legend-swatch is-dot" style="background:var(--chart-income)"></i>Pemasukan</span>' : ""}
    </div>
    ${savedSummary ? `<p class="chart-note">${escapeHtml(savedSummary)}</p>` : ""}
  `;

  const wrap = container.querySelector(".chart-wrap");
  const tip = container.querySelector(".chart-tooltip");
  const showTip = (el, clientX) => {
    const r = rows[Number(el.dataset.idx)];
    if (!r) return;
    const rect = wrap.getBoundingClientRect();
    const xPx = Math.max(88, Math.min(rect.width - 88, clientX - rect.left));
    tip.innerHTML = `
      <div class="tip-title">${escapeHtml(r.period_label)}</div>
      <div>Pemasukan: <b class="num">${escapeHtml(r.income_total_formatted || "Rp0")}</b></div>
      <div>Harian: <b class="num">${escapeHtml(r.daily_spent_formatted || "Rp0")}</b></div>
      <div>Non-Harian: <b class="num">${escapeHtml(r.non_daily_spent_formatted || "Rp0")}</b></div>
      <div>Status: <b>${escapeHtml(r.saved_label || "")}</b></div>
    `;
    tip.hidden = false;
    tip.style.left = `${xPx}px`;
    tip.style.top = "8px";
    tip.style.transform = "translate(-50%, 0)";
  };
  wrap.querySelectorAll(".pt-group").forEach((g) => {
    g.addEventListener("mouseenter", (ev) => showTip(g, ev.clientX));
    g.addEventListener("click", (ev) => showTip(g, ev.clientX));
    g.addEventListener("touchstart", (ev) => { if (ev.touches[0]) showTip(g, ev.touches[0].clientX); }, { passive: true });
  });
  wrap.addEventListener("mouseleave", () => {
    tip.hidden = true;
  });
}

/* ================= Visual Halaman Kekayaan (Dipertahankan Tanpa Donut/Pie) ================= */

export function renderNetWorthTrendChart(container, snapshots) {
  if (!container) return;
  if (!snapshots || snapshots.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada riwayat snapshot Kekayaan Bersih",
      "Klik 'Simpan Snapshot Bulan Ini' untuk mulai merekam pertumbuhan kekayaan bersihmu tiap bulan."
    );
    return;
  }

  const measured = container.clientWidth || 740;
  const W = Math.max(300, Math.min(740, Math.round(measured)));
  const compact = W < 520;
  const H = compact ? 250 : 270;
  const pad = { top: 22, right: compact ? 10 : 18, bottom: 34, left: compact ? 46 : 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const n = snapshots.length;
  const labelStep = Math.max(1, Math.ceil(36 / (plotW / n)));

  const allVals = snapshots.flatMap((s) => [
    Number(s.total_assets || 0),
    Number(s.total_liabilities || 0),
    Number(s.net_worth || 0),
  ]);
  const minRaw = Math.min(0, ...allVals);
  const maxRaw = Math.max(1_000_000, ...allVals);
  const span = Math.max(1_000_000, maxRaw - minRaw);
  const niceMin = minRaw < 0 ? Math.floor(minRaw / 500_000) * 500_000 : 0;
  const niceMax = Math.ceil((maxRaw + span * 0.08) / 500_000) * 500_000;
  const range = Math.max(1, niceMax - niceMin);

  const yScale = (val) => pad.top + plotH - ((val - niceMin) / range) * plotH;
  const slotW = plotW / n;
  const xCenter = (idx) => pad.left + slotW * idx + slotW / 2;
  const barW = Math.max(5, Math.min(26, slotW * 0.3));
  const zeroY = yScale(0);

  const gridLines = [0, 0.33, 0.66, 1]
    .map((t) => {
      const val = Math.round(niceMin + range * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 6}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="${isPrivacyMode() ? "8.5" : "11"}">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  const barRect = (cx, offset, val, color, cls) => {
    const v = Number(val || 0);
    const top = Math.min(yScale(v), zeroY);
    const h = Math.max(1, Math.abs(zeroY - yScale(v)));
    return `<rect class="${cls}" x="${(cx + offset).toFixed(1)}" y="${top.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="${color}" />`;
  };

  const bars = snapshots
    .map((s, idx) => {
      const cx = xCenter(idx);
      return `
        ${barRect(cx, -barW - 1, s.total_assets, "var(--chart-daily)", "nw-bar nw-bar-asset")}
        ${barRect(cx, 1, s.total_liabilities, "var(--chart-spike)", "nw-bar nw-bar-liab")}
        ${idx % labelStep === 0 || idx === n - 1 ? `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="11">${escapeHtml(s.short_label || `${String(s.month).padStart(2, "0")}/${String(s.year).slice(-2)}`)}</text>` : ""}
      `;
    })
    .join("");

  const pts = snapshots.map((s, idx) => `${xCenter(idx).toFixed(1)},${yScale(Number(s.net_worth || 0)).toFixed(1)}`);
  const line =
    n >= 2
      ? `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--chart-income)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />`
      : "";
  const dots = snapshots
    .map(
      (s, idx) =>
        `<circle class="nw-dot" data-idx="${idx}" cx="${xCenter(idx).toFixed(1)}" cy="${yScale(Number(s.net_worth || 0)).toFixed(1)}" r="4.5" fill="var(--chart-income)" stroke="var(--bg-surface)" stroke-width="2" />`
    )
    .join("");

  container.innerHTML = `
    <div class="chart-legend" style="margin-top:0;margin-bottom:8px;">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily)"></i>Total Aset</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-spike)"></i>Total Utang</span>
      <span class="legend-item"><i class="legend-swatch is-line" style="background:var(--chart-income)"></i>Kekayaan Bersih</span>
    </div>
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Aset, Utang, dan Kekayaan Bersih Bulanan">
        ${gridLines}
        ${bars}
        ${line}
        ${dots}
        <line class="nw-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="nw-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:pointer;" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <p class="chart-note">Sentuh atau arahkan kursor ke grafik untuk lihat detail tiap bulan.</p>
  `;

  const wrap = container.querySelector(".chart-wrap");
  const svg = container.querySelector("svg");
  const crosshair = container.querySelector(".nw-crosshair");
  const hit = container.querySelector(".nw-hit-area");
  const tip = container.querySelector(".chart-tooltip");

  const showAt = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    let bestIdx = Math.floor((relX - pad.left) / slotW);
    bestIdx = Math.max(0, Math.min(n - 1, bestIdx));
    const s = snapshots[bestIdx];
    const cx = xCenter(bestIdx);
    crosshair.setAttribute("x1", cx);
    crosshair.setAttribute("x2", cx);
    crosshair.setAttribute("visibility", "visible");

    tip.style.top = "4px";
    tip.style.transform = "translate(-50%, 0)";
    tip.innerHTML = `
      <div class="tip-title">${escapeHtml(s.label)}</div>
      <div>Total Aset: <b class="num">${escapeHtml(s.total_assets_formatted)}</b></div>
      <div>Total Utang: <b class="num">${escapeHtml(s.total_liabilities_formatted)}</b></div>
      <div>Kekayaan Bersih: <b class="num">${escapeHtml(s.net_worth_formatted)}</b></div>
      <div>Pertumbuhan: <b class="num">${escapeHtml(s.mom_growth_formatted)}</b> (${escapeHtml(s.mom_delta_formatted)})</div>
    `;
    tip.hidden = false;
    const tipW = tip.offsetWidth;
    const cxPx = (cx / W) * rect.width;
    const half = tipW / 2 + 4;
    tip.style.left = `${Math.max(half, Math.min(rect.width - half, cxPx))}px`;
  };

  hit.addEventListener("mousemove", (ev) => showAt(ev.clientX));
  hit.addEventListener("click", (ev) => showAt(ev.clientX));
  hit.addEventListener("touchstart", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  hit.addEventListener("touchmove", (ev) => { if (ev.touches[0]) showAt(ev.touches[0].clientX); }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

export function renderAssetCompositionDonut(container, comp) {
  if (!container) return;
  const data = comp || {};
  const segs = (data.segments || []).filter((s) => Number(s.pct) > 0);
  const assetsPct = Math.max(0, Math.min(100, Number(data.assets_bar_pct || 0)));
  const liabPct = Math.max(0, Math.min(100, Number(data.liabilities_bar_pct || 0)));
  const tone = data.insight_tone || "neutral";

  const barSegments = segs.length
    ? segs
        .map(
          (s) =>
            `<span class="proportion-seg" style="width:${Math.max(2, Number(s.pct))}%;background:${s.color}" title="${escapeHtml(s.label)}: ${Number(s.pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%"></span>`
        )
        .join("")
    : `<span class="proportion-seg" style="width:100%;background:var(--bg-surface-hover)"></span>`;

  const legend = (data.segments || [])
    .map(
      (s) => `
      <div class="donut-legend-row">
        <span class="donut-legend-name"><span class="slider-swatch" style="background:${s.color}"></span><span>${escapeHtml(s.label)}</span></span>
        <span class="num" style="font-weight:700;white-space:nowrap;">${Number(s.pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% <span class="text-muted" style="font-weight:500;">(${escapeHtml(formatCompactAxis(s.amount))})</span></span>
      </div>`
    )
    .join("");

  container.innerHTML = `
    <div class="asset-comp">
      <div class="asset-comp-bar-wrap">
        <div class="asset-comp-total">
          <span class="text-muted" style="font-size:0.78rem;font-weight:600;">Total Aset</span>
          <strong class="num" style="font-size:1.1rem;">${escapeHtml(data.total_assets_formatted || compactRpLabel(data.total_assets || 0))}</strong>
        </div>
        <div class="proportion-bar" role="img" aria-label="Batang proporsi komposisi aset">${barSegments}</div>
        <div class="donut-legend">${legend}</div>
      </div>
      <div class="asset-vs-debt">
        <div class="avd-row">
          <span class="avd-label">Total Aset</span>
          <div class="avd-track"><div class="avd-fill is-asset" style="width:${assetsPct}%"></div></div>
          <span class="avd-value num">${escapeHtml(data.total_assets_formatted || "Rp0")}</span>
        </div>
        <div class="avd-row">
          <span class="avd-label">Total Utang</span>
          <div class="avd-track"><div class="avd-fill is-debt" style="width:${liabPct}%"></div></div>
          <span class="avd-value num">${escapeHtml(data.total_liabilities_formatted || "Rp0")}</span>
        </div>
        <div class="avd-meta">Rasio utang terhadap aset: <b class="num">${escapeHtml(data.debt_to_asset_formatted || "0,0%")}</b></div>
      </div>
      ${data.insight ? `<div class="insight-callout is-${escapeHtml(tone)}">${escapeHtml(data.insight)}</div>` : ""}
    </div>
  `;
}

export function renderCashFlowDiagram(container, cf) {
  if (!container) return;
  const data = cf || {};
  const inflow = Number(data.total_inflow || 0);
  const debt = Number(data.debt_obligations || 0);
  const future = Number(data.future_savings || 0);
  const living = Number(data.living_expenses || 0);
  const net = Number(data.net_surplus || 0);

  if (inflow <= 0 && debt + future + living <= 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada data arus kas",
      data.summary_note || "Catat pemasukan atau atur asumsi bulanan agar diagram aliran uang muncul."
    );
    return;
  }

  const segs = (data.flow_segments || []).filter((s) => Number(s.bar_pct) > 0);
  const stacked = segs
    .map(
      (s) =>
        `<div class="flow-seg" style="width:${Number(s.bar_pct)}%;background:${s.color}" title="${escapeHtml(s.label)} ${escapeHtml(s.amount_formatted)}">${Number(s.bar_pct) >= 9 ? `<span>${Number(s.pct_of_inflow).toLocaleString("id-ID", { maximumFractionDigits: 0 })}%</span>` : ""}</div>`
    )
    .join("");
  const legend = (data.flow_segments || [])
    .map(
      (s) => `
      <div class="flow-legend-row">
        <span class="flow-legend-name"><span class="slider-swatch" style="background:${s.color}"></span>${escapeHtml(s.label)}</span>
        <span class="num flow-legend-val">${escapeHtml(s.amount_formatted)} <span class="text-muted">(${Number(s.pct_of_inflow).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span></span>
      </div>`
    )
    .join("");

  const wfMeasured = container.clientWidth || 560;
  const W = Math.max(300, Math.min(560, Math.round(wfMeasured)));
  const H = W < 420 ? 240 : 230;
  const pad = { top: 26, right: 6, bottom: 44, left: 6 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const steps = [
    { label: "Kas Masuk", start: 0, end: inflow, color: "var(--chart-daily)", value: inflow },
    { label: "Cicilan", start: inflow, end: inflow - debt, color: "var(--chart-spike)", value: -debt },
    { label: "Masa Depan", start: inflow - debt, end: inflow - debt - future, color: "var(--anchor-dark)", value: -future },
    { label: "Biaya Hidup", start: inflow - debt - future, end: inflow - debt - future - living, color: "var(--chart-terracotta)", value: -living },
    { label: net >= 0 ? "Surplus" : "Defisit", start: 0, end: net, color: net >= 0 ? "var(--chart-daily)" : "var(--chart-spike)", value: net },
  ];
  const allY = steps.flatMap((s) => [s.start, s.end]);
  const minY = Math.min(0, ...allY);
  const maxY = Math.max(1, ...allY);
  const yScale = (v) => pad.top + plotH - ((v - minY) / Math.max(1, maxY - minY)) * plotH;
  const slot = plotW / steps.length;
  const bw = Math.min(54, slot * 0.62);
  const wf = steps
    .map((s, i) => {
      const x = pad.left + slot * i + (slot - bw) / 2;
      const top = Math.min(yScale(s.start), yScale(s.end));
      const h = Math.max(2, Math.abs(yScale(s.start) - yScale(s.end)));
      const labelY = top - 6;
      const connector =
        i < steps.length - 2
          ? `<line x1="${(x + bw).toFixed(1)}" y1="${yScale(s.end).toFixed(1)}" x2="${(x + slot).toFixed(1)}" y2="${yScale(s.end).toFixed(1)}" stroke="var(--chart-axis)" stroke-dasharray="2 3" />`
          : "";
      const cx = (x + bw / 2).toFixed(1);
      const parts = W < 440 && s.label.includes(" ") ? s.label.split(" ") : [s.label];
      const lblSvg =
        parts.length === 2
          ? `<text x="${cx}" y="${H - 24}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5"><tspan x="${cx}" dy="0">${escapeHtml(parts[0])}</tspan><tspan x="${cx}" dy="12">${escapeHtml(parts[1])}</tspan></text>`
          : `<text x="${cx}" y="${H - 18}" text-anchor="middle" fill="var(--chart-axis)" font-size="${W < 440 ? "10.5" : "11"}">${escapeHtml(s.label)}</text>`;
      return `
        <rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="4" fill="${s.color}" />
        <text x="${cx}" y="${Math.max(12, labelY).toFixed(1)}" text-anchor="middle" fill="var(--text-primary)" font-size="11.5" font-weight="700">${escapeHtml(formatCompactAxis(s.value))}</text>
        ${lblSvg}
        ${connector}
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="cashflow-diagram">
      <div class="flow-stack" role="img" aria-label="Aliran uang masuk ke cicilan, masa depan, biaya hidup, dan surplus">${stacked}</div>
      <div class="flow-legend">${legend}</div>
      <div class="chart-wrap" style="margin-top:14px;">
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Aliran Arus Kas Bulanan">
          <line x1="${pad.left}" y1="${yScale(0).toFixed(1)}" x2="${W - pad.right}" y2="${yScale(0).toFixed(1)}" stroke="var(--chart-grid)" />
          ${wf}
        </svg>
      </div>
    </div>
  `;
}

export function renderCheckupScoreGauge(container, score, status, label) {
  if (!container) return;
  const clamped = Math.max(0, Math.min(100, Number(score) || 0));
  const R = 78;
  const semiC = Math.PI * R;
  const filled = (clamped / 100) * semiC;
  const color =
    status === "healthy"
      ? "var(--tone-green-bar)"
      : status === "warning"
        ? "var(--tone-yellow-bar)"
        : "var(--tone-red-bar)";

  container.innerHTML = `
    <div style="display:flex;flex-direction:column;align-items:center;">
      <svg viewBox="0 0 200 124" style="width:210px;max-width:100%;height:auto;" role="img" aria-label="Skor Cek Kesehatan Keuangan ${clamped} dari 100">
        <path d="M 22 104 A ${R} ${R} 0 0 1 178 104" fill="none" stroke="var(--bg-surface-hover)" stroke-width="18" stroke-linecap="round" />
        <path d="M 22 104 A ${R} ${R} 0 0 1 178 104" fill="none" stroke="${color}" stroke-width="18" stroke-linecap="round" stroke-dasharray="${filled.toFixed(2)} ${semiC.toFixed(2)}" />
        <text x="100" y="88" text-anchor="middle" fill="var(--text-primary)" font-size="32" font-weight="800">${clamped}</text>
        <text x="100" y="108" text-anchor="middle" fill="var(--text-muted)" font-size="11.5" font-weight="700">${escapeHtml(label)} (dari 100)</text>
      </svg>
    </div>
  `;
}
