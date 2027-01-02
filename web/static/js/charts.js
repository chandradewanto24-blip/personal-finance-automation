/* Grafik SVG responsif tanpa CDN untuk Ringkasan, Analitik, dan Kekayaan */

import { PRIVACY_MASK, escapeHtml, formatCompactAxis, formatRupiah, isPrivacyMode } from "./utils.js";

function svgPrivacyText(attrs, rawText, maskText = PRIVACY_MASK) {
  const shown = isPrivacyMode() ? maskText : rawText;
  return `<text ${attrs} data-privacy-raw="${escapeHtml(rawText)}" data-privacy-mask="${escapeHtml(maskText)}">${escapeHtml(shown)}</text>`;
}

function tipMoney(rawFormatted) {
  const shown = isPrivacyMode() ? PRIVACY_MASK : rawFormatted;
  return `<b class="num" data-privacy-raw="${escapeHtml(rawFormatted)}" data-privacy-mask="${escapeHtml(PRIVACY_MASK)}">${escapeHtml(shown)}</b>`;
}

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

const CHART_RESIZE_MAP = new WeakMap();

function bindChartResize(container, drawFn) {
  if (!container || typeof ResizeObserver === "undefined") return;
  const existing = CHART_RESIZE_MAP.get(container);
  if (existing) {
    existing.drawFn = drawFn;
    existing.lastW = Math.round(container.clientWidth || 0);
    return;
  }
  const entry = {
    drawFn,
    lastW: Math.round(container.clientWidth || 0),
    timer: null,
    observer: null,
  };
  const observer = new ResizeObserver(() => {
    if (!container.isConnected) {
      if (entry.timer) clearTimeout(entry.timer);
      observer.disconnect();
      CHART_RESIZE_MAP.delete(container);
      return;
    }
    if (entry.timer) clearTimeout(entry.timer);
    entry.timer = setTimeout(() => {
      if (!container.isConnected) {
        observer.disconnect();
        CHART_RESIZE_MAP.delete(container);
        return;
      }
      const nextW = Math.round(container.clientWidth || 0);
      if (nextW > 0 && Math.abs(nextW - entry.lastW) >= 12) {
        entry.lastW = nextW;
        if (typeof entry.drawFn === "function") {
          entry.drawFn();
        }
      }
    }, 150);
  });
  entry.observer = observer;
  CHART_RESIZE_MAP.set(container, entry);
  observer.observe(container);
}

function splitPeriodLabelLines(rawLabel) {
  const clean = String(rawLabel || "").trim();
  if (!clean) return ["", ""];
  if (clean.includes(" - ")) {
    const parts = clean.split(" - ");
    const left = parts[0].trim();
    const rightRaw = parts.slice(1).join(" - ").trim();
    const rightShort = rightRaw.replace(/\s+\d{4}$/, "");
    return [left, rightShort || rightRaw];
  }
  const words = clean.split(/\s+/);
  if (words.length >= 2) {
    return [words[0], words.slice(1).join(" ")];
  }
  return [clean, ""];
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

  const draw = () => {
    const measured = container.clientWidth || 680;
    const W = Math.max(320, Math.min(1040, Math.round(measured)));
    const isNarrow = compact || W < 520;
    const H = isNarrow ? 216 : 244;
    const pad = isNarrow
      ? { top: 24, right: 16, bottom: 30, left: 64 }
      : { top: 26, right: 64, bottom: 34, left: 64 };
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

    const ticks = isNarrow ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1];
    const gridLines = ticks
      .map((t) => {
        const val = Math.round(niceMax * t);
        const y = yScale(val);
        return `
          <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${(W - pad.right).toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
          ${svgPrivacyText(
            `x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="12"`,
            formatCompactAxis(val),
            "•••"
          )}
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
      actualLine = `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--chart-daily)" stroke-width="${isNarrow ? "2.4" : "2.8"}" stroke-linecap="round" stroke-linejoin="round" />`;
      todayDot = `<circle cx="${lastX}" cy="${lastY}" r="${isNarrow ? "4" : "4.6"}" fill="var(--chart-daily)" stroke="var(--bg-surface)" stroke-width="2" />`;
      if (!isNarrow) {
        todayLabel = svgPrivacyText(
          `x="${lastX}" y="${Math.max(14, Number(lastY) - 10).toFixed(1)}" text-anchor="middle" fill="var(--text-primary)" font-size="12" font-weight="700"`,
          formatCompactAxis(last.d.cumulative_daily),
          "•••"
        );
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
      if (!isNarrow) {
        projEndMarker += svgPrivacyText(
          `x="${(ex + 6).toFixed(1)}" y="${(ey + 4).toFixed(1)}" fill="${projColor}" font-size="12" font-weight="700"`,
          formatCompactAxis(projEndVal),
          "•••"
        );
      }
    }

    const labelIndices = new Set([0, n - 1]);
    if (n >= 7) {
      const mid = Math.floor((n - 1) / 2);
      labelIndices.add(mid);
      if (!isNarrow && n >= 16) {
        labelIndices.add(Math.floor((n - 1) / 4));
        labelIndices.add(Math.floor(((n - 1) * 3) / 4));
      }
    }
    const xLabels = Array.from(labelIndices)
      .sort((a, b) => a - b)
      .map((idx) => {
        const anchor = idx === 0 ? "start" : idx === n - 1 ? "end" : "middle";
        return `<text x="${xAt(idx).toFixed(1)}" y="${H - 8}" text-anchor="${anchor}" fill="var(--chart-axis)" font-size="12">${escapeHtml(rows[idx].day_label || "")}</text>`;
      })
      .join("");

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
        ${actualVal !== null && actualVal !== undefined ? `<div>Total terpakai: ${tipMoney(formatRupiah(actualVal))}</div>` : `<div>Status: <b>Belum berjalan</b></div>`}
        ${hasIdeal ? `<div>Target ideal: ${tipMoney(formatRupiah(d.ideal_cumulative || 0))}</div>` : ""}
        ${!d.is_future ? `<div>Belanja hari ini: ${tipMoney(formatRupiah(d.daily_spent || 0))}</div>` : ""}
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
  };

  draw();
  bindChartResize(container, draw);
}

/**
 * 2. Pola Belanja Harian (batang harian + garis kebiasaan + garis belanja normal + hari lonjakan + jalur atas Non-Harian)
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
  const hasSpikes = rows.some((d) => d.is_spike);
  const hasNonDaily = rows.some((d) => Number(d.non_daily_spent || 0) > 0);

  const draw = () => {
    const measured = container.clientWidth || 680;
    const W = Math.max(320, Math.min(1040, Math.round(measured)));
    const isNarrow = W < 520;
    const H = isNarrow ? 228 : 248;
    const pad = { top: 38, right: 18, bottom: 32, left: 64 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
    const slotW = plotW / rows.length;
    const barW = Math.max(6, Math.min(22, slotW * 0.6));
    const xCenter = (idx) => pad.left + slotW * idx + slotW / 2;

    const ticks = isNarrow ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1];
    const gridLines = ticks
      .map((t) => {
        const val = Math.round(niceMax * t);
        const y = yScale(val);
        return `
          <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
          ${svgPrivacyText(
            `x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="12"`,
            formatCompactAxis(val),
            "•••"
          )}
        `;
      })
      .join("");

    const labelStep = Math.max(1, Math.ceil(rows.length / (isNarrow ? 5 : 9)));
    const nonDailyLaneY = pad.top - 16;
    const bars = rows
      .map((d, idx) => {
        const cx = xCenter(idx);
        const amt = Number(d.daily_spent || 0);
        const y = yScale(amt);
        const h = Math.max(amt > 0 ? 2 : 0, pad.top + plotH - y);
        const barFill = d.is_spike ? "var(--tone-red-bg)" : "var(--chart-daily-soft)";
        const barStroke = d.is_spike ? "var(--chart-spike)" : "none";
        const spikeDot = d.is_spike
          ? `<circle cx="${cx.toFixed(1)}" cy="${Math.max(pad.top + 5, y).toFixed(1)}" r="4.5" fill="var(--chart-spike)" stroke="var(--bg-surface)" stroke-width="1.6" />`
          : "";
        const nonDailyMark =
          Number(d.non_daily_spent || 0) > 0
            ? `<rect x="${(cx - 3.5).toFixed(1)}" y="${nonDailyLaneY.toFixed(1)}" width="7" height="7" rx="2" fill="var(--chart-terracotta)" />`
            : "";
        const showLbl = idx === 0 || idx === rows.length - 1 || idx % labelStep === 0;
        const xLbl = showLbl
          ? `<text x="${cx.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="var(--chart-axis)" font-size="12">${escapeHtml(d.day_label || "")}</text>`
          : "";
        return `
          <rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="4" fill="${barFill}" stroke="${barStroke}" stroke-width="${d.is_spike ? "1.2" : "0"}" />
          ${spikeDot}
          ${nonDailyMark}
          ${xLbl}
        `;
      })
      .join("");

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

    const medianY = yScale(medianVal);
    let medianLine = "";
    if (medianVal > 0) {
      const rawNormalLabel = `Normal ${formatCompactAxis(medianVal)}`;
      const visibleLabel = isPrivacyMode() ? "Normal •••" : rawNormalLabel;
      const boxW = Math.max(76, Math.round(visibleLabel.length * 7.4 + 14));
      const boxH = 20;
      const minY = pad.top + 2;
      const maxY = pad.top + plotH - boxH - 2;
      const yAbove = Math.max(minY, Math.min(maxY, medianY - boxH - 4));
      const yBelow = Math.max(minY, Math.min(maxY, medianY + 4));
      const xLeft = pad.left + 6;
      const xRight = Math.max(xLeft, W - pad.right - boxW - 2);

      const measureClearance = (candX, candY) => {
        const spanMin = candX - barW / 2 - 4;
        const spanMax = candX + boxW + barW / 2 + 4;
        const boxBottom = candY + boxH;
        let minClear = 999;
        for (let i = 0; i < rows.length; i += 1) {
          const cx = xCenter(i);
          if (cx < spanMin || cx > spanMax) continue;
          const d = rows[i];
          const barTop = yScale(Number(d.daily_spent || 0));
          const trendRaw = d.ewma_smoothed ?? d.ma7_smoothed;
          const pointsY = [barTop];
          if (trendRaw !== null && trendRaw !== undefined) {
            pointsY.push(yScale(Number(trendRaw)));
          }
          for (const py of pointsY) {
            const overlapsY = py >= candY - 2 && py <= boxBottom + 2;
            const dist = overlapsY
              ? -Math.min(Math.abs(py - candY), Math.abs(boxBottom - py)) - 6
              : Math.min(Math.abs(candY - py), Math.abs(py - boxBottom));
            if (dist < minClear) minClear = dist;
          }
        }
        return minClear;
      };

      const candidates = [
        { side: "left", pos: "above", x: xLeft, y: yAbove, bonus: 12 },
        { side: "left", pos: "below", x: xLeft, y: yBelow, bonus: 8 },
        { side: "right", pos: "above", x: xRight, y: yAbove, bonus: 4 },
        { side: "right", pos: "below", x: xRight, y: yBelow, bonus: 0 },
      ];
      let chosen = candidates[0];
      let bestScore = -Infinity;
      for (const cand of candidates) {
        const score = measureClearance(cand.x, cand.y) + cand.bonus;
        if (score > bestScore) {
          bestScore = score;
          chosen = cand;
        }
      }

      const boxX = chosen.x;
      const boxY = chosen.y;
      const textY = boxY + 14;
      const isLeft = chosen.side === "left";
      const textX = isLeft ? boxX + 7 : boxX + boxW - 7;
      const textAnchor = isLeft ? "start" : "end";
      medianLine = `
        <line x1="${pad.left}" y1="${medianY.toFixed(1)}" x2="${W - pad.right}" y2="${medianY.toFixed(1)}" stroke="var(--chart-ideal)" stroke-width="1.6" stroke-dasharray="6 4" />
        <rect x="${boxX.toFixed(1)}" y="${boxY.toFixed(1)}" width="${boxW}" height="${boxH}" rx="4" fill="var(--bg-surface)" fill-opacity="0.92" stroke="var(--border-subtle)" stroke-width="0.8" />
        ${svgPrivacyText(
          `x="${textX.toFixed(1)}" y="${textY.toFixed(1)}" text-anchor="${textAnchor}" fill="var(--text-secondary)" font-size="12" font-weight="700"`,
          rawNormalLabel,
          "Normal •••"
        )}
      `;
    }

    container.innerHTML = `
      <div class="chart-wrap">
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Pola Belanja Harian">
          ${gridLines}
          ${bars}
          ${trendLine}
          ${medianLine}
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
        <div>Harian: ${tipMoney(formatRupiah(d.daily_spent || 0))}</div>
        <div>Arah kebiasaan: ${tipMoney(formatRupiah(habitVal))}</div>
        ${Number(d.non_daily_spent || 0) > 0 ? `<div>Non-Harian: ${tipMoney(formatRupiah(d.non_daily_spent))}</div>` : ""}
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
  };

  draw();
  bindChartResize(container, draw);
}

/**
 * 3. Pengeluaran per Kategori (2 blok bullet bar Harian & Non-Harian langsung tampil) + 5 Pengeluaran Terbesar
 */
export function renderCategoryBulletSection(
  container,
  categoryMap,
  topTransactions,
  {
    onSelectCategory = null,
    showTopTransactions = true,
    scopeFilter = "all",
    elapsedDays = 0,
    showSummaryNote = false,
  } = {}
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

  const maxDailyFlex = Math.max(
    1,
    ...dailyCats.filter((c) => Number(c.allocated || 0) <= 0).map((c) => Number(c.spent || 0))
  );
  const maxNonDailyFlex = Math.max(
    1,
    ...nonDailyCats.filter((c) => Number(c.allocated || 0) <= 0).map((c) => Number(c.spent || 0))
  );
  const canShowMomBadge = Number(elapsedDays) >= 7;

  const renderCategoryRow = (c, { isNonDaily = false, maxFlex = 1 } = {}) => {
    const spent = Number(c.spent || 0);
    const alloc = Number(c.allocated || 0);
    const txCount = Number(c.tx_count || 0);
    const rawPct = alloc > 0 ? (spent / alloc) * 100 : 0;
    const fillW =
      alloc > 0
        ? Math.min(100, Math.max(0, rawPct))
        : spent > 0
          ? Math.min(100, (spent / maxFlex) * 100)
          : 0;
    const isOver = alloc > 0 && spent > alloc;
    const isTight = alloc > 0 && !isOver && rawPct >= 85;
    const fillTone = isOver ? "is-over" : isTight ? "is-tight" : isNonDaily ? "is-nondaily" : "is-daily";

    let statusHtml = "";
    if (alloc > 0) {
      const pctLabel = `${Math.round(rawPct)}%`;
      const diff = Math.abs(alloc - spent);
      const diffText = isOver
        ? `<span class="text-neg">Lewat ${escapeHtml(compactRpLabel(diff))}</span>`
        : `Sisa ${escapeHtml(compactRpLabel(diff))}`;
      statusHtml = `<span class="num">${pctLabel} &middot; ${diffText}</span>`;
    } else {
      statusHtml = `<span>Tanpa batas</span>`;
    }

    const showMom =
      !isNonDaily &&
      canShowMomBadge &&
      txCount > 0 &&
      c.mom_delta_pct !== null &&
      c.mom_delta_pct !== undefined;
    const momVal = Number(c.mom_delta_pct || 0);
    const momHtml = showMom
      ? `<span class="badge ${momVal > 0 ? "badge-red" : momVal < 0 ? "badge-green" : "badge-neutral"} num" title="Perbandingan memakai rata-rata belanja per hari terhadap periode lalu agar adil">${momVal > 0 ? "+" : ""}${Math.round(momVal)}% laju vs lalu</span>`
      : "";

    const isBtn = Boolean(c.category_id && typeof onSelectCategory === "function");
    const tag = isBtn ? "button" : "div";
    const attrs = isBtn
      ? `type="button" class="bullet-row is-clickable" data-bullet-cat-id="${c.category_id}"`
      : `class="bullet-row"`;

    return `
      <${tag} ${attrs}>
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
          <div class="bullet-fill ${fillTone}" style="width:${fillW.toFixed(1)}%"></div>
        </div>
        <div class="bullet-meta-row">
          ${statusHtml}
          ${momHtml}
        </div>
      </${tag}>
    `;
  };

  const renderDailyRows = () =>
    dailyCats.length
      ? dailyCats.map((c) => renderCategoryRow(c, { isNonDaily: false, maxFlex: maxDailyFlex })).join("")
      : `<p class="text-muted" style="font-size:var(--fs-subhead);margin:0;">Belum ada kategori Harian.</p>`;

  const renderNonDailyRows = () =>
    nonDailyCats.length
      ? nonDailyCats.map((c) => renderCategoryRow(c, { isNonDaily: true, maxFlex: maxNonDailyFlex })).join("")
      : `<p class="text-muted" style="font-size:var(--fs-subhead);margin:0;">Belum ada pengeluaran Non-Harian.</p>`;

  const topHtml =
    showTopTransactions && topList.length > 0
      ? `
        <div class="bullet-subblock">
          <div class="bullet-group-head">
            <h3>5 Pengeluaran Terbesar</h3>
            <span class="text-muted" style="font-size:var(--fs-caption);">Gabungan Harian dan Non-Harian</span>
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
                  <div class="top-tx-sub">${escapeHtml(tx.date_label)} &middot; ${escapeHtml(tx.category_name)} &middot; ${escapeHtml(tx.account_name)}</div>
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
          <span class="num text-muted" style="font-size:var(--fs-subhead);font-weight:600;">${escapeHtml(cmap.daily_spent_formatted || "Rp0")}</span>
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
          <span class="num text-muted" style="font-size:var(--fs-subhead);font-weight:600;">${escapeHtml(cmap.non_daily_spent_formatted || "Rp0")}</span>
        </div>
        <div class="bullet-list">${renderNonDailyRows()}</div>
      </div>
    `
    : "";

  const summaryNoteHtml =
    showSummaryNote && scopeFilter === "all" && cmap.top_concentration_summary
      ? `<p class="chart-note" style="margin-top:0;margin-bottom:12px;">${escapeHtml(cmap.top_concentration_summary)}</p>`
      : "";

  container.innerHTML = `
    ${summaryNoteHtml}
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
export function renderWeekdayMedianChart(
  container,
  weekdayPattern,
  weekdaySummary,
  { fullWidth = false } = {}
) {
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

  const draw = () => {
    const measured = container.clientWidth || (fullWidth ? 680 : 460);
    const W = Math.max(320, Math.min(fullWidth ? 1040 : 560, Math.round(measured)));
    const H = 236;
    const pad = { top: 30, right: 14, bottom: 32, left: 60 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
    const slotW = plotW / rows.length;
    const barW = Math.min(40, slotW * 0.54);

    const gridLines = [0, 0.5, 1]
      .map((t) => {
        const val = Math.round(niceMax * t);
        const y = yScale(val);
        return `
          <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
          ${svgPrivacyText(
            `x="${pad.left - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="12"`,
            formatCompactAxis(val),
            "•••"
          )}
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
        const valLabelY = Math.max(14, Math.min(yTop, yScale(q3)) - 7);
        const shortDay = String(r.weekday_label || "").slice(0, 3);
        return `
          <g class="wd-group" data-idx="${idx}" style="cursor:pointer;">
            <rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="5" fill="${fill}" fill-opacity="0.88" />
            ${whisker}
            ${svgPrivacyText(
              `x="${cx.toFixed(1)}" y="${valLabelY.toFixed(1)}" text-anchor="middle" fill="${r.is_highest ? "var(--accent-terracotta-text)" : "var(--text-secondary)"}" font-size="12" font-weight="700"`,
              formatCompactAxis(med),
              "••"
            )}
            <text x="${cx.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="${r.is_highest ? "var(--text-primary)" : "var(--chart-axis)"}" font-size="12" font-weight="${r.is_highest ? "700" : "500"}">${escapeHtml(shortDay)}</text>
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
      const rangeRaw = `${compactRpLabel(r.q1_spent)} - ${compactRpLabel(r.q3_spent)}`;
      tip.innerHTML = `
        <div class="tip-title">${escapeHtml(r.weekday_label)} (${Number(r.sample_count || 0)} hari)</div>
        <div>Belanja normal: ${tipMoney(r.median_spent_formatted || "Rp0")}</div>
        <div>Rentang umum: ${tipMoney(rangeRaw)}</div>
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
  };

  draw();
  bindChartResize(container, draw);
}

/**
 * 4b. Tren Antar Periode (stacked bar Harian + Non-Harian + garis Pemasukan + label Tersimpan X%)
 */
export function renderPeriodTrendsChart(
  container,
  periodTrends,
  savedSummary,
  { fullWidth = false } = {}
) {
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

  const draw = () => {
    const measured = container.clientWidth || (fullWidth ? 680 : 460);
    const W = Math.max(320, Math.min(fullWidth ? 1040 : 560, Math.round(measured)));
    const H = 244;
    const pad = { top: 36, right: 16, bottom: 44, left: 60 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const yScale = (val) => pad.top + plotH - (Math.max(0, Number(val || 0)) / niceMax) * plotH;
    const slotW = plotW / rows.length;
    const barW = Math.max(12, Math.min(48, slotW * 0.52));
    const xCenter = (idx) => pad.left + idx * slotW + slotW / 2;

    const maxLabels = Math.max(3, Math.floor(plotW / 68));
    const labelStep = rows.length > maxLabels ? Math.ceil(rows.length / maxLabels) : 1;

    const gridLines = [0, 0.5, 1]
      .map((t) => {
        const val = Math.round(niceMax * t);
        const y = yScale(val);
        return `
          <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
          ${svgPrivacyText(
            `x="${pad.left - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--chart-axis)" font-size="12"`,
            formatCompactAxis(val),
            "•••"
          )}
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
        const showLabel = idx === 0 || idx === rows.length - 1 || idx % labelStep === 0;
        const [line1, line2] = splitPeriodLabelLines(r.period_label);
        const xLabelHtml = showLabel
          ? `<text x="${cx.toFixed(1)}" y="${H - 22}" text-anchor="middle" fill="var(--chart-axis)" font-size="12"><tspan x="${cx.toFixed(1)}" dy="0">${escapeHtml(line1)}</tspan>${line2 ? `<tspan x="${cx.toFixed(1)}" dy="14">${escapeHtml(line2)}</tspan>` : ""}</text>`
          : "";
        const showSavedTxt = savedShort && (rows.length <= 6 || idx === 0 || idx === rows.length - 1 || idx % labelStep === 0);
        return `
          <g class="pt-group" data-idx="${idx}" style="cursor:pointer;">
            <rect x="${(cx - barW / 2).toFixed(1)}" y="${yDaily.toFixed(1)}" width="${barW.toFixed(1)}" height="${hDaily.toFixed(1)}" rx="4" fill="var(--chart-daily)" />
            <rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${hNonDaily.toFixed(1)}" rx="4" fill="var(--chart-terracotta)" />
            ${showSavedTxt ? `<text x="${cx.toFixed(1)}" y="${Math.max(15, topMark - 10).toFixed(1)}" text-anchor="middle" fill="${savedColor}" font-size="12" font-weight="700">${escapeHtml(savedShort)}</text>` : ""}
            ${xLabelHtml}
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
        <div>Pemasukan: ${tipMoney(r.income_total_formatted || "Rp0")}</div>
        <div>Harian: ${tipMoney(r.daily_spent_formatted || "Rp0")}</div>
        <div>Non-Harian: ${tipMoney(r.non_daily_spent_formatted || "Rp0")}</div>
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
  };

  draw();
  bindChartResize(container, draw);
}

/**
 * 5. Batang Aliran Uang Ringkas (Masuk -> Harian -> Non-Harian -> Tersimpan / Lewat)
 */
export function renderMoneyFlowBar(container, flow) {
  if (!container) return;
  const f = flow || {};
  const hasIncome = Boolean(f.has_income);
  const isDeficit = Boolean(f.is_deficit);
  const dailyBarPct = Math.max(0, Number(f.daily_bar_pct || 0));
  const nonDailyBarPct = Math.max(0, Number(f.non_daily_bar_pct || 0));
  const savedBarPct = Math.max(0, Number(f.saved_bar_pct || 0));

  const formatMoney = (raw) => {
    const shown = isPrivacyMode() ? PRIVACY_MASK : raw;
    return `<span class="money-flow-val num" data-privacy-raw="${escapeHtml(raw)}" data-privacy-mask="${escapeHtml(PRIVACY_MASK)}">${escapeHtml(shown)}</span>`;
  };

  const segments = [];
  if (dailyBarPct > 0) {
    segments.push(`<div class="money-flow-seg is-daily" style="width:${dailyBarPct.toFixed(1)}%" title="Harian"></div>`);
  }
  if (nonDailyBarPct > 0) {
    segments.push(`<div class="money-flow-seg is-nondaily" style="width:${nonDailyBarPct.toFixed(1)}%" title="Non-Harian"></div>`);
  }
  if (hasIncome && !isDeficit && savedBarPct > 0) {
    segments.push(`<div class="money-flow-seg is-saved" style="width:${savedBarPct.toFixed(1)}%" title="Tersimpan"></div>`);
  }
  if (isDeficit) {
    const deficitBarPct = Math.max(0, Number(f.deficit_bar_pct || 0));
    if (deficitBarPct > 0) {
      segments.push(`<div class="money-flow-seg is-deficit" style="width:${deficitBarPct.toFixed(1)}%" title="Lewat pemasukan"></div>`);
    }
  }

  const lastMetricLabel = isDeficit ? "Selisih kurang" : "Tersimpan";
  const lastMetricDot = isDeficit ? "is-deficit" : "is-saved";
  const lastMetricRaw = isDeficit
    ? (f.deficit_amount_formatted || formatRupiah(f.deficit_amount || 0))
    : hasIncome
      ? (f.saved_amount_formatted || formatRupiah(f.saved_amount || 0))
      : "Rp0";
  const lastMetricPct = isDeficit
    ? "Lewat pemasukan"
    : hasIncome && f.saved_pct !== null && f.saved_pct !== undefined
      ? `${Math.round(Number(f.saved_pct))}% dari masuk`
      : "Belum ada masuk";

  container.innerHTML = `
    <div class="money-flow-wrap">
      <div class="money-flow-bar" role="img" aria-label="Batang aliran uang dari pemasukan ke Harian, Non-Harian, dan Tersimpan">
        ${segments.join("")}
      </div>
      <div class="money-flow-metrics">
        <div class="money-flow-metric">
          <span class="money-flow-label"><i class="money-flow-dot is-income"></i>Masuk</span>
          ${formatMoney(f.income_total_formatted || "Rp0")}
          <span class="money-flow-pct num">${hasIncome ? "100%" : "Belum tercatat"}</span>
        </div>
        <div class="money-flow-metric">
          <span class="money-flow-label"><i class="money-flow-dot is-daily"></i>Harian</span>
          ${formatMoney(f.daily_spent_formatted || "Rp0")}
          <span class="money-flow-pct num">${Math.round(Number(f.daily_pct || 0))}%${hasIncome ? " dari masuk" : " dari keluar"}</span>
        </div>
        <div class="money-flow-metric">
          <span class="money-flow-label"><i class="money-flow-dot is-nondaily"></i>Non-Harian</span>
          ${formatMoney(f.non_daily_spent_formatted || "Rp0")}
          <span class="money-flow-pct num">${Math.round(Number(f.non_daily_pct || 0))}%${hasIncome ? " dari masuk" : " dari keluar"}</span>
        </div>
        <div class="money-flow-metric">
          <span class="money-flow-label"><i class="money-flow-dot ${lastMetricDot}"></i>${escapeHtml(lastMetricLabel)}</span>
          ${formatMoney(lastMetricRaw)}
          <span class="money-flow-pct num">${escapeHtml(lastMetricPct)}</span>
        </div>
      </div>
      ${f.summary_label ? `<p class="money-flow-note ${isDeficit ? "is-deficit" : ""}">${escapeHtml(f.summary_label)}</p>` : ""}
    </div>
  `;
}

/**
 * 6. Strip Disiplin Harian + 3 Ringkasan Perilaku
 */
export function renderDailyDisciplineStrip(container, discipline, behavior = {}) {
  if (!container) return;
  const disc = discipline || {};
  const days = Array.isArray(disc.days) ? disc.days : [];
  const safeDays = Number(disc.safe_days || 0);
  const zeroDays = Number(disc.zero_spend_days || 0);
  const overDays = Number(disc.over_days || 0);
  const elapsedDays = Number(disc.elapsed_days || 0);
  const compliantDays = safeDays + zeroDays;
  const scopeSplit = behavior.scope_split || {};
  const topMover = behavior.top_mover || null;

  const topMoverTitle = topMover
    ? topMover.category_name
    : elapsedDays < 7
      ? "Belum cukup hari"
      : "Stabil";
  const topMoverSub = topMover
    ? `${topMover.mom_delta_pct > 0 ? "+" : ""}${Math.round(Number(topMover.mom_delta_pct))}% laju vs lalu`
    : elapsedDays < 7
      ? "Aktif mulai hari ke-7"
      : "Tidak ada lonjakan laju";

  const statusTextMap = {
    zero: "Hari Rp0",
    safe: "Aman",
    over: "Lewat batas",
    future: "Belum lewat",
  };

  const tilesHtml = days
    .map((d, idx) => {
      const st = statusTextMap[d.status] ? d.status : "future";
      const lbl = `${d.day_label || d.date}: ${statusTextMap[st]}`;
      return `<button type="button" class="discipline-tile is-${st}" data-disc-idx="${idx}" aria-label="${escapeHtml(lbl)}"></button>`;
    })
    .join("");

  container.innerHTML = `
    <div class="discipline-wrap">
      <div class="discipline-metrics">
        <div class="discipline-metric">
          <span class="discipline-metric-label">Hari Aman &amp; Rp0</span>
          <span class="discipline-metric-val num">${elapsedDays > 0 ? `${compliantDays} dari ${elapsedDays} hari` : "Belum dimulai"}</span>
          <span class="discipline-metric-sub num">${zeroDays} hari Rp0 &middot; ${safeDays} aman &middot; ${overDays} lewat</span>
        </div>
        <div class="discipline-metric">
          <span class="discipline-metric-label">Harian vs Non-Harian</span>
          <span class="discipline-metric-val num">${Math.round(Number(scopeSplit.daily_pct || 0))}% / ${Math.round(Number(scopeSplit.non_daily_pct || 0))}%</span>
          <span class="discipline-metric-sub">Pembagian belanja berjalan</span>
        </div>
        <div class="discipline-metric">
          <span class="discipline-metric-label">Paling Berubah vs Lalu</span>
          <span class="discipline-metric-val">${escapeHtml(topMoverTitle)}</span>
          <span class="discipline-metric-sub num">${escapeHtml(topMoverSub)}</span>
        </div>
      </div>
      ${
        days.length > 0
          ? `
        <div class="discipline-strip-wrap">
          <div class="discipline-strip-head">
            <span class="discipline-strip-title">Peta harian periode ini</span>
            <div class="chart-legend" style="margin-top:0;">
              <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-saved)"></i>Rp0</span>
              <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-daily-soft)"></i>Aman</span>
              <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-red-bar)"></i>Lewat</span>
              <span class="legend-item"><i class="legend-swatch" style="background:var(--bg-surface-soft);border:1px solid var(--border-subtle)"></i>Belum lewat</span>
            </div>
          </div>
          <div class="discipline-strip" role="group" aria-label="Status disiplin harian tiap tanggal">
            ${tilesHtml}
          </div>
          <div class="discipline-tooltip" id="discipline-live-tip">Ketuk atau arahkan kursor ke tanggal untuk melihat detail.</div>
        </div>
      `
          : ""
      }
    </div>
  `;

  const tipEl = container.querySelector("#discipline-live-tip");
  if (!tipEl) return;
  const showTile = (idx) => {
    const d = days[idx];
    if (!d) return;
    if (d.status === "future") {
      tipEl.textContent = `${d.day_label || d.date}: Belum lewat.`;
      return;
    }
    const rawAmt = d.daily_spent_formatted || formatRupiah(d.daily_spent || 0);
    const stText = statusTextMap[d.status] || "";
    tipEl.innerHTML = `${escapeHtml(d.day_label || d.date)}: <b>${escapeHtml(stText)}</b> (${tipMoney(rawAmt)})`;
  };
  container.querySelectorAll("[data-disc-idx]").forEach((btn) => {
    const idx = Number(btn.dataset.discIdx);
    btn.addEventListener("mouseenter", () => showTile(idx));
    btn.addEventListener("focus", () => showTile(idx));
    btn.addEventListener("click", () => showTile(idx));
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
  const pad = { top: 24, right: compact ? 10 : 18, bottom: 34, left: 64 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const n = snapshots.length;
  const labelStep = Math.max(1, Math.ceil(44 / (plotW / n)));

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
        ${svgPrivacyText(
          `x="${pad.left - 6}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="12"`,
          formatCompactAxis(val),
          "•••"
        )}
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
        ${idx % labelStep === 0 || idx === n - 1 ? `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="12">${escapeHtml(s.short_label || `${String(s.month).padStart(2, "0")}/${String(s.year).slice(-2)}`)}</text>` : ""}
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
      <div>Total Aset: ${tipMoney(s.total_assets_formatted)}</div>
      <div>Total Utang: ${tipMoney(s.total_liabilities_formatted)}</div>
      <div>Kekayaan Bersih: ${tipMoney(s.net_worth_formatted)}</div>
      <div>Pertumbuhan: <b class="num">${escapeHtml(s.mom_growth_formatted)}</b> (${tipMoney(s.mom_delta_formatted)})</div>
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
    .map((s) => {
      const amtRaw = compactRpLabel(s.amount);
      const amtShown = isPrivacyMode() ? PRIVACY_MASK : amtRaw;
      return `
      <div class="donut-legend-row">
        <span class="donut-legend-name"><span class="slider-swatch" style="background:${s.color}"></span><span>${escapeHtml(s.label)}</span></span>
        <span class="num" style="font-weight:700;white-space:nowrap;">${Number(s.pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% <span class="text-muted" style="font-weight:500;">(<span data-privacy-raw="${escapeHtml(amtRaw)}" data-privacy-mask="${escapeHtml(PRIVACY_MASK)}">${escapeHtml(amtShown)}</span>)</span></span>
      </div>`;
    })
    .join("");

  container.innerHTML = `
    <div class="asset-comp">
      <div class="asset-comp-bar-wrap">
        <div class="asset-comp-total">
          <span class="text-muted" style="font-size:var(--fs-subhead);font-weight:600;">Total Aset</span>
          <strong class="num" style="font-size:var(--fs-title);">${escapeHtml(data.total_assets_formatted || compactRpLabel(data.total_assets || 0))}</strong>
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
  const W = Math.max(320, Math.min(560, Math.round(wfMeasured)));
  const H = W < 440 ? 248 : 234;
  const pad = { top: 28, right: 8, bottom: 48, left: 8 };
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
      const labelY = top - 7;
      const connector =
        i < steps.length - 2
          ? `<line x1="${(x + bw).toFixed(1)}" y1="${yScale(s.end).toFixed(1)}" x2="${(x + slot).toFixed(1)}" y2="${yScale(s.end).toFixed(1)}" stroke="var(--chart-axis)" stroke-dasharray="2 3" />`
          : "";
      const cx = (x + bw / 2).toFixed(1);
      const parts = W < 440 && s.label.includes(" ") ? s.label.split(" ") : [s.label];
      const lblSvg =
        parts.length === 2
          ? `<text x="${cx}" y="${H - 26}" text-anchor="middle" fill="var(--chart-axis)" font-size="12"><tspan x="${cx}" dy="0">${escapeHtml(parts[0])}</tspan><tspan x="${cx}" dy="14">${escapeHtml(parts[1])}</tspan></text>`
          : `<text x="${cx}" y="${H - 18}" text-anchor="middle" fill="var(--chart-axis)" font-size="12">${escapeHtml(s.label)}</text>`;
      return `
        <rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="4" fill="${s.color}" />
        ${svgPrivacyText(
          `x="${cx}" y="${Math.max(14, labelY).toFixed(1)}" text-anchor="middle" fill="var(--text-primary)" font-size="12" font-weight="700"`,
          formatCompactAxis(s.value),
          "••"
        )}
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
        <text x="100" y="88" text-anchor="middle" fill="var(--text-primary)" font-size="28" font-weight="700">${clamped}</text>
        <text x="100" y="109" text-anchor="middle" fill="var(--text-muted)" font-size="12" font-weight="600">${escapeHtml(label)} (dari 100)</text>
      </svg>
    </div>
  `;
}
