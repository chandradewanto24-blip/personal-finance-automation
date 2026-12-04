/* Grafik SVG Interaktif Tanpa CDN dengan Crosshair Hover ala TradingView */

import { escapeHtml, formatCompactAxis, formatRupiah, formatSignedRupiah } from "./utils.js";

function emptyChartHtml(title, subtitle) {
  return `
    <div class="empty-state" style="padding: 26px 14px;">
      <h3>${escapeHtml(title)}</h3>
      <p style="margin-bottom:0;">${escapeHtml(subtitle)}</p>
    </div>
  `;
}

/**
 * 1. Grafik Tren Harian vs Jatah (Batang pengeluaran + Garis jatah harian + Crosshair hover)
 */
export function renderDailyTrendChart(container, dailyRows, periodExists) {
  if (!container) return;
  if (!dailyRows || dailyRows.length === 0) {
    container.innerHTML = emptyChartHtml("Belum ada data harian", "Catat pengeluaran pertama untuk melihat grafik tren harian.");
    return;
  }

  const hasAnyValue = dailyRows.some((d) => d.actual_today > 0 || d.effective_available_today > 0 || d.reward_spending_today > 0);
  if (!hasAnyValue) {
    container.innerHTML = emptyChartHtml(
      "Grafik harian siap dipakai",
      "Atur target budget bulan ini atau catat transaksi pertama agar tren belanja harian langsung muncul di sini."
    );
    return;
  }

  const W = 760;
  const H = 250;
  const pad = { top: 20, right: 18, bottom: 32, left: 54 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const maxVal = Math.max(
    100_000,
    ...dailyRows.map((d) =>
      Math.max(
        d.actual_today || 0,
        d.is_elapsed ? d.effective_available_today || 0 : d.daily_base_budget || 0
      )
    )
  );
  const niceMax = Math.ceil(maxVal / 50_000) * 50_000;
  const yScale = (val) => pad.top + plotH - (Math.max(0, val) / niceMax) * plotH;
  const stepX = plotW / dailyRows.length;
  const barW = Math.max(5, Math.min(16, stepX * 0.62));

  // Grid garis horizontal (4 tingkat)
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const gridLines = ticks
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="10.5">${formatCompactAxis(val)}</text>
      `;
    })
    .join("");

  // Batang pengeluaran harian
  const bars = dailyRows
    .map((d, i) => {
      const cx = pad.left + i * stepX + stepX / 2;
      const x = cx - barW / 2;
      const y = yScale(d.actual_today);
      const h = Math.max(0, pad.top + plotH - y);
      let fill = "var(--chart-bar-primary)";
      if (d.status_code === "over") fill = "var(--tone-red-bar)";
      else if (d.status_code === "tight") fill = "var(--tone-yellow-bar)";
      else if (!d.is_elapsed) fill = "var(--chart-bar-secondary)";

      const rewardDot =
        d.reward_spending_today > 0
          ? `<circle cx="${cx}" cy="${Math.max(pad.top + 4, y - 6)}" r="3.2" fill="var(--tone-amber-bar)" />`
          : "";

      const xLabel =
        i === 0 || i === dailyRows.length - 1 || d.day % 5 === 0
          ? `<text x="${cx}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">${d.day}</text>`
          : "";

      return `
        <rect x="${x}" y="${y}" width="${barW}" height="${h}" rx="3" fill="${fill}" opacity="${d.is_elapsed ? "0.9" : "0.28"}" />
        ${rewardDot}
        ${xLabel}
      `;
    })
    .join("");

  // Garis jatah harian (hanya bila periode diatur)
  let limitLine = "";
  if (periodExists) {
    const pts = dailyRows
      .map((d, i) => {
        const cx = pad.left + i * stepX + stepX / 2;
        const limitVal = d.is_elapsed ? d.effective_available_today : d.daily_base_budget;
        return `${cx},${yScale(limitVal)}`;
      })
      .join(" ");
    limitLine = `<polyline points="${pts}" fill="none" stroke="var(--chart-line)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />`;
  }

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Tren Belanja Harian">
        ${gridLines}
        ${bars}
        ${limitLine}
        <line class="tv-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="tv-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-bar-primary)"></i>Belanja aman</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-yellow-bar)"></i>Mepet batas</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-red-bar)"></i>Lewat jatah</span>
      ${periodExists ? '<span class="legend-item"><i class="legend-swatch" style="background:var(--chart-line)"></i>Jatah hari itu</span>' : ""}
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-amber-bar);border-radius:50%"></i>Ada Reward</span>
    </div>
  `;

  // Interaksi Crosshair Hover ala TradingView
  const wrap = container.querySelector(".chart-wrap");
  const svg = container.querySelector("svg");
  const crosshair = container.querySelector(".tv-crosshair");
  const hit = container.querySelector(".tv-hit-area");
  const tip = container.querySelector(".chart-tooltip");

  const updatePointer = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    const idx = Math.max(0, Math.min(dailyRows.length - 1, Math.floor((relX - pad.left) / stepX)));
    const d = dailyRows[idx];
    const cx = pad.left + idx * stepX + stepX / 2;

    crosshair.setAttribute("x1", cx);
    crosshair.setAttribute("x2", cx);
    crosshair.setAttribute("visibility", "visible");

    const pctLeft = (cx / W) * 100;
    const clampedPct = Math.max(18, Math.min(82, pctLeft));
    tip.style.left = `${clampedPct}%`;
    tip.style.top = `${Math.max(46, (yScale(d.actual_today) / H) * rect.height)}px`;
    tip.innerHTML = `
      <div style="font-weight:800;margin-bottom:2px;">${escapeHtml(d.date_label)}</div>
      <div>Terpakai: <b>${formatRupiah(d.actual_today)}</b></div>
      ${periodExists ? `<div>Jatah: <b>${formatRupiah(d.is_elapsed ? d.effective_available_today : d.daily_base_budget)}</b></div>` : ""}
      ${periodExists && d.is_elapsed ? `<div>Sisa besok: <b>${formatSignedRupiah(d.closing_rollover)}</b></div>` : ""}
      ${d.reward_spending_today > 0 ? `<div>Reward: <b>${formatRupiah(d.reward_spending_today)}</b></div>` : ""}
    `;
    tip.hidden = false;
  };

  hit.addEventListener("mousemove", (ev) => updatePointer(ev.clientX));
  hit.addEventListener("touchmove", (ev) => {
    if (ev.touches[0]) updatePointer(ev.touches[0].clientX);
  }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

/**
 * 2. Grafik Mingguan Senin sampai Minggu (Rencana vs Terpakai)
 */
export function renderWeeklyBarChart(container, weeklyRows, periodExists) {
  if (!container) return;
  const hasValues = weeklyRows && weeklyRows.some((w) => w.actual_expenses > 0 || w.planned_base_budget > 0);
  if (!hasValues) {
    container.innerHTML = emptyChartHtml("Belum ada ringkasan mingguan", "Data per minggu Senin sampai Minggu akan terisi otomatis.");
    return;
  }

  const W = 440;
  const H = 225;
  const pad = { top: 18, right: 14, bottom: 34, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const maxVal = Math.max(
    100_000,
    ...weeklyRows.map((w) => Math.max(w.actual_expenses || 0, w.planned_base_budget || 0))
  );
  const niceMax = Math.ceil(maxVal / 100_000) * 100_000;
  const yScale = (val) => pad.top + plotH - (Math.max(0, val) / niceMax) * plotH;
  const groupW = plotW / weeklyRows.length;
  const barW = Math.min(22, groupW * 0.34);

  const gridLines = [0, 0.5, 1]
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="10.5">${formatCompactAxis(val)}</text>
      `;
    })
    .join("");

  const groups = weeklyRows
    .map((w, i) => {
      const cx = pad.left + i * groupW + groupW / 2;
      const planVal = periodExists ? w.planned_base_budget : 0;
      const planY = yScale(planVal);
      const actY = yScale(w.actual_expenses);
      const actFill = w.status_tone === "red" ? "var(--tone-red-bar)" : "var(--chart-bar-primary)";

      return `
        <g class="wk-group" data-idx="${i}">
          <rect x="${cx - barW - 2}" y="${planY}" width="${barW}" height="${Math.max(0, pad.top + plotH - planY)}" rx="3" fill="var(--chart-bar-secondary)" opacity="0.45" />
          <rect x="${cx + 2}" y="${actY}" width="${barW}" height="${Math.max(0, pad.top + plotH - actY)}" rx="3" fill="${actFill}" />
          <text x="${cx}" y="${H - 12}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">M${w.week_number}</text>
        </g>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Mingguan Senin sampai Minggu">
        ${gridLines}
        ${groups}
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <div class="chart-legend">
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-bar-secondary);opacity:0.55"></i>Rencana</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-bar-primary)"></i>Terpakai</span>
    </div>
  `;

  const wrap = container.querySelector(".chart-wrap");
  const tip = container.querySelector(".chart-tooltip");
  wrap.querySelectorAll(".wk-group").forEach((g) => {
    g.style.cursor = "pointer";
    g.addEventListener("mouseenter", (ev) => {
      const idx = Number(g.dataset.idx);
      const w = weeklyRows[idx];
      const rect = wrap.getBoundingClientRect();
      const xPct = Math.max(20, Math.min(80, ((ev.clientX - rect.left) / rect.width) * 100));
      tip.style.left = `${xPct}%`;
      tip.style.top = "36%";
      tip.innerHTML = `
        <div style="font-weight:800;">${escapeHtml(w.label)} (${escapeHtml(w.date_range)})</div>
        ${periodExists ? `<div>Rencana: <b>${escapeHtml(w.planned_base_formatted)}</b></div>` : ""}
        <div>Terpakai: <b>${escapeHtml(w.actual_expenses_formatted)}</b></div>
        ${periodExists ? `<div>Konsistensi: <b>${escapeHtml(w.adherence_formatted)}</b></div>` : ""}
      `;
      tip.hidden = false;
    });
  });
  wrap.addEventListener("mouseleave", () => {
    tip.hidden = true;
  });
}

/**
 * 3. Grafik Pengeluaran per Kategori (Horizontal Bar yang super jelas angkanya)
 */
export const CAT_COLORS = ["#0B2A4A", "#0F766E", "#0284C7", "#D97706", "#16A34A", "#64748B", "#DC2626", "#0D9488"];

export function renderCategoryChart(container, categories) {
  if (!container) return;
  if (!categories || categories.length === 0) {
    container.innerHTML = emptyChartHtml("Belum ada pengeluaran kategori", "Catat pengeluaran dulu untuk melihat porsi tiap kategori.");
    return;
  }

  const maxAmount = Math.max(1, ...categories.map((c) => c.total_amount));
  const rowsHtml = categories
    .slice(0, 7)
    .map((c, idx) => {
      const widthPct = Math.max(3, Math.round((c.total_amount / maxAmount) * 100));
      const color = CAT_COLORS[idx % CAT_COLORS.length];
      return `
        <div style="display:flex;flex-direction:column;gap:4px;">
          <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;font-size:0.82rem;">
            <span style="font-weight:700;color:var(--text-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
              ${escapeHtml(c.category_name)}
              <span class="text-muted" style="font-weight:500;">(${c.transaction_count}x)</span>
            </span>
            <span class="num" style="font-weight:800;white-space:nowrap;">
              ${escapeHtml(c.total_amount_formatted)}
              <span class="text-muted" style="font-weight:600;font-size:0.74rem;">${escapeHtml(c.percentage_formatted)}</span>
            </span>
          </div>
          <div class="progress-track" style="height:8px;">
            <div class="progress-fill" style="width:${widthPct}%;background:${color};"></div>
          </div>
        </div>
      `;
    })
    .join("");

  container.innerHTML = `<div style="display:flex;flex-direction:column;gap:11px;">${rowsHtml}</div>`;
}

/**
 * 4. Grafik Donat Alokasi Budget Kategori (Live terhubung ke Slider)
 */
export function renderAllocationDonutChart(container, items, totalMonthly) {
  if (!container) return;
  const active = (items || []).filter((i) => Number(i.percentage) > 0);
  const totalPct = active.reduce((acc, i) => acc + Number(i.percentage || 0), 0);
  const unallocatedPct = Math.max(0, 100 - totalPct);

  const R = 74;
  const C = 2 * Math.PI * R;
  let offset = 0;

  const segments = active.map((item) => {
    const pct = Math.max(0, Number(item.percentage || 0));
    const frac = Math.min(1, pct / Math.max(100, totalPct));
    const dash = frac * C;
    const seg = `<circle cx="100" cy="100" r="${R}" fill="none" stroke="${item.color}" stroke-width="24" stroke-dasharray="${dash.toFixed(2)} ${(C - dash).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 100 100)" />`;
    offset += dash;
    return seg;
  });

  if (unallocatedPct > 0) {
    const dash = (unallocatedPct / 100) * C;
    segments.push(
      `<circle cx="100" cy="100" r="${R}" fill="none" stroke="var(--border-subtle)" stroke-width="24" stroke-dasharray="${dash.toFixed(2)} ${(C - dash).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 100 100)" />`
    );
  }

  const centerSub = totalPct > 100 ? `Lebih ${totalPct - 100}%` : `${totalPct}% teralokasi`;
  const centerColor = totalPct > 100 ? "var(--tone-red-text)" : "var(--text-primary)";

  const legendHtml = active.length
    ? active
        .map((item) => {
          const rp = Math.floor((Math.max(0, totalMonthly) * Number(item.percentage)) / 100);
          return `
            <div class="donut-legend-row">
              <span class="donut-legend-name">
                <span class="slider-swatch" style="background:${item.color}"></span>
                <span>${escapeHtml(item.category_name)}</span>
              </span>
              <span class="num" style="font-weight:700;white-space:nowrap;">
                ${item.percentage}% <span class="text-muted" style="font-weight:500;">(${formatCompactAxis(rp)})</span>
              </span>
            </div>
          `;
        })
        .join("")
    : `<p class="text-muted" style="font-size:0.78rem;text-align:center;">Geser slider kategori atau pilih preset cepat untuk mulai membagi porsi budget.</p>`;

  container.innerHTML = `
    <div class="donut-card">
      <div class="donut-svg-wrap">
        <svg viewBox="0 0 200 200" class="chart-svg" role="img" aria-label="Grafik Donat Alokasi Budget">
          <circle cx="100" cy="100" r="${R}" fill="none" stroke="var(--bg-surface-hover)" stroke-width="24" />
          ${segments.join("")}
          <text x="100" y="94" text-anchor="middle" fill="${centerColor}" font-size="16" font-weight="800">${escapeHtml(formatCompactAxis(totalMonthly))}</text>
          <text x="100" y="114" text-anchor="middle" fill="var(--text-muted)" font-size="11" font-weight="600">${escapeHtml(centerSub)}</text>
        </svg>
      </div>
      <div class="donut-legend">${legendHtml}</div>
    </div>
  `;
}

/**
 * 5. Grafik Tren Pertumbuhan Net Worth Bulanan (SVG Area + Line + Crosshair Hover)
 */
export function renderNetWorthTrendChart(container, snapshots) {
  if (!container) return;
  if (!snapshots || snapshots.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada riwayat snapshot Net Worth",
      "Klik 'Simpan Snapshot Bulan Ini' untuk mulai merekam pertumbuhan kekayaan bersihmu tiap bulan."
    );
    return;
  }

  const W = 740;
  const H = 250;
  const pad = { top: 22, right: 24, bottom: 34, left: 62 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vals = snapshots.map((s) => Number(s.net_worth || 0));
  const minRaw = Math.min(0, ...vals);
  const maxRaw = Math.max(1_000_000, ...vals);
  const span = Math.max(1_000_000, maxRaw - minRaw);
  const niceMin = Math.floor(minRaw / 500_000) * 500_000;
  const niceMax = Math.ceil((maxRaw + span * 0.08) / 500_000) * 500_000;
  const range = Math.max(1, niceMax - niceMin);

  const yScale = (val) => pad.top + plotH - ((val - niceMin) / range) * plotH;
  const xScale = (idx) =>
    snapshots.length === 1
      ? pad.left + plotW / 2
      : pad.left + (idx / (snapshots.length - 1)) * plotW;

  const ticks = [0, 0.33, 0.66, 1];
  const gridLines = ticks
    .map((t) => {
      const val = Math.round(niceMin + range * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="10.5">${escapeHtml(formatCompactAxis(val))}</text>
      `;
    })
    .join("");

  const pts = snapshots.map((s, idx) => `${xScale(idx).toFixed(1)},${yScale(s.net_worth).toFixed(1)}`);
  const baseY = yScale(Math.max(niceMin, 0));
  const areaPath =
    snapshots.length >= 2
      ? `M ${xScale(0).toFixed(1)},${baseY.toFixed(1)} L ${pts.join(" L ")} L ${xScale(snapshots.length - 1).toFixed(1)},${baseY.toFixed(1)} Z`
      : "";

  const dotsAndLabels = snapshots
    .map((s, idx) => {
      const cx = xScale(idx);
      const cy = yScale(s.net_worth);
      const shortLbl = `${String(s.month).padStart(2, "0")}/${String(s.year).slice(-2)}`;
      return `
        <circle cx="${cx}" cy="${cy}" r="4.5" fill="var(--brand-accent)" stroke="var(--bg-surface)" stroke-width="2" />
        <text x="${cx}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">${shortLbl}</text>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Tren Pertumbuhan Net Worth Bulanan">
        <defs>
          <linearGradient id="nw-area-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--brand-accent)" stop-opacity="0.26" />
            <stop offset="100%" stop-color="var(--brand-accent)" stop-opacity="0.02" />
          </linearGradient>
        </defs>
        ${gridLines}
        ${areaPath ? `<path d="${areaPath}" fill="url(#nw-area-grad)" />` : ""}
        ${snapshots.length >= 2 ? `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--brand-accent)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />` : ""}
        ${dotsAndLabels}
        <line class="nw-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="nw-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
  `;

  const wrap = container.querySelector(".chart-wrap");
  const svg = container.querySelector("svg");
  const crosshair = container.querySelector(".nw-crosshair");
  const hit = container.querySelector(".nw-hit-area");
  const tip = container.querySelector(".chart-tooltip");

  const updatePointer = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    let bestIdx = 0;
    let bestDist = Infinity;
    snapshots.forEach((_s, i) => {
      const dist = Math.abs(xScale(i) - relX);
      if (dist < bestDist) {
        bestDist = dist;
        bestIdx = i;
      }
    });
    const s = snapshots[bestIdx];
    const cx = xScale(bestIdx);
    crosshair.setAttribute("x1", cx);
    crosshair.setAttribute("x2", cx);
    crosshair.setAttribute("visibility", "visible");

    const pctLeft = Math.max(20, Math.min(80, (cx / W) * 100));
    tip.style.left = `${pctLeft}%`;
    tip.style.top = `${Math.max(48, (yScale(s.net_worth) / H) * rect.height)}px`;
    tip.innerHTML = `
      <div style="font-weight:800;margin-bottom:2px;">${escapeHtml(s.label)}</div>
      <div>Net Worth: <b>${escapeHtml(s.net_worth_formatted)}</b></div>
      <div>Aset: <b>${escapeHtml(s.total_assets_formatted)}</b> | Utang: <b>${escapeHtml(s.total_liabilities_formatted)}</b></div>
      <div>Pertumbuhan: <b>${escapeHtml(s.mom_growth_formatted)}</b> (${escapeHtml(s.mom_delta_formatted)})</div>
    `;
    tip.hidden = false;
  };

  hit.addEventListener("mousemove", (ev) => updatePointer(ev.clientX));
  hit.addEventListener("touchmove", (ev) => {
    if (ev.touches[0]) updatePointer(ev.touches[0].clientX);
  }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

/**
 * 6. Gauge Skor Financial Checkup (Semi-Circle SVG 0-100)
 */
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
      <svg viewBox="0 0 200 124" style="width:210px;max-width:100%;height:auto;" role="img" aria-label="Skor Financial Checkup ${clamped} dari 100">
        <path d="M 22 104 A ${R} ${R} 0 0 1 178 104" fill="none" stroke="var(--bg-surface-hover)" stroke-width="18" stroke-linecap="round" />
        <path d="M 22 104 A ${R} ${R} 0 0 1 178 104" fill="none" stroke="${color}" stroke-width="18" stroke-linecap="round" stroke-dasharray="${filled.toFixed(2)} ${semiC.toFixed(2)}" />
        <text x="100" y="88" text-anchor="middle" fill="var(--text-primary)" font-size="32" font-weight="800">${clamped}</text>
        <text x="100" y="108" text-anchor="middle" fill="var(--text-muted)" font-size="11.5" font-weight="700">${escapeHtml(label)} (dari 100)</text>
      </svg>
    </div>
  `;
}
