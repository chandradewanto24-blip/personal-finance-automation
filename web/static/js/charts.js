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
const CAT_COLORS = ["#0B2A4A", "#0F766E", "#0284C7", "#D97706", "#16A34A", "#64748B", "#DC2626", "#0D9488"];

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
