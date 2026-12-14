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
      if (d.status_code === "cutoff") fill = "var(--border-strong)";
      else if (d.status_code === "over") fill = "var(--tone-red-bar)";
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

      const barOpacity = d.status_code === "cutoff" ? "0.35" : d.is_elapsed ? "0.9" : "0.28";

      return `
        <rect x="${x}" y="${y}" width="${barW}" height="${h}" rx="3" fill="${fill}" opacity="${barOpacity}" />
        ${rewardDot}
        ${xLabel}
      `;
    })
    .join("");

  // Garis jatah harian (hanya bila periode diatur, lewati tanggal sebelum cutoff)
  let limitLine = "";
  if (periodExists) {
    const pts = dailyRows
      .filter((d) => d.status_code !== "cutoff")
      .map((d) => {
        const origIdx = dailyRows.indexOf(d);
        const cx = pad.left + origIdx * stepX + stepX / 2;
        const limitVal = d.is_elapsed ? d.effective_available_today : d.daily_base_budget;
        return `${cx},${yScale(limitVal)}`;
      })
      .join(" ");
    if (pts) {
      limitLine = `<polyline points="${pts}" fill="none" stroke="var(--chart-line)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />`;
    }
  }

  const hasCutoff = dailyRows.some((d) => d.status_code === "cutoff");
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
      <span class="legend-item"><i class="legend-swatch" style="background:var(--chart-bar-primary)"></i>Aman</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-yellow-bar)"></i>Hampir batas</span>
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-red-bar)"></i>Lewat jatah</span>
      ${hasCutoff ? '<span class="legend-item"><i class="legend-swatch" style="background:var(--border-strong);opacity:0.5"></i>Di-cutoff</span>' : ""}
      ${periodExists ? '<span class="legend-item"><i class="legend-swatch" style="background:var(--chart-line)"></i>Jatah hari itu</span>' : ""}
      <span class="legend-item"><i class="legend-swatch" style="background:var(--tone-amber-bar);border-radius:50%"></i>Reward</span>
    </div>
  `;

  // Interaksi Crosshair Hover & Sentuh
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
    const isCutoff = d.status_code === "cutoff";
    tip.innerHTML = `
      <div style="font-weight:800;margin-bottom:2px;">${escapeHtml(d.date_label)}</div>
      ${isCutoff ? `<div>Status: <b>Sebelum Mulai / Di-cutoff</b></div>` : ""}
      <div>Terpakai: <b class="num">${formatRupiah(d.actual_today)}</b></div>
      ${periodExists && !isCutoff ? `<div>Jatah: <b class="num">${formatRupiah(d.is_elapsed ? d.effective_available_today : d.daily_base_budget)}</b></div>` : ""}
      ${periodExists && d.is_elapsed && !isCutoff ? `<div>Sisa besok: <b class="num">${formatSignedRupiah(d.closing_rollover)}</b></div>` : ""}
      ${d.reward_spending_today > 0 ? `<div>Reward: <b class="num">${formatRupiah(d.reward_spending_today)}</b></div>` : ""}
    `;
    tip.hidden = false;
  };

  hit.addEventListener("mousemove", (ev) => updatePointer(ev.clientX));
  hit.addEventListener("touchstart", (ev) => {
    if (ev.touches[0]) updatePointer(ev.touches[0].clientX);
  }, { passive: true });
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
  const showWeekTip = (g, clientX) => {
    const idx = Number(g.dataset.idx);
    const w = weeklyRows[idx];
    if (!w) return;
    const rect = wrap.getBoundingClientRect();
    const xPct = Math.max(20, Math.min(80, ((clientX - rect.left) / rect.width) * 100));
    tip.style.left = `${xPct}%`;
    tip.style.top = "36%";
    tip.innerHTML = `
      <div style="font-weight:800;">${escapeHtml(w.label)} (${escapeHtml(w.date_range)})</div>
      ${periodExists ? `<div>Rencana: <b class="num">${escapeHtml(w.planned_base_formatted)}</b></div>` : ""}
      <div>Terpakai: <b class="num">${escapeHtml(w.actual_expenses_formatted)}</b></div>
      ${periodExists ? `<div>Konsistensi: <b class="num">${escapeHtml(w.adherence_formatted)}</b></div>` : ""}
    `;
    tip.hidden = false;
  };
  wrap.querySelectorAll(".wk-group").forEach((g) => {
    g.style.cursor = "pointer";
    g.addEventListener("mouseenter", (ev) => showWeekTip(g, ev.clientX));
    g.addEventListener("touchstart", (ev) => {
      if (ev.touches[0]) showWeekTip(g, ev.touches[0].clientX);
    }, { passive: true });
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
 * 5. Grafik Multi-Lapis Progress Bulanan: batang Total Aset + Total Utang, garis Net Worth.
 *    Tooltip muncul saat hover, klik, atau sentuh di HP.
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
        <text x="${pad.left - 6}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="11">${escapeHtml(formatCompactAxis(val))}</text>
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
        ${barRect(cx, -barW - 1, s.total_assets, "var(--brand-accent)", "nw-bar nw-bar-asset")}
        ${barRect(cx, 1, s.total_liabilities, "var(--tone-red-bar)", "nw-bar nw-bar-liab")}
        ${idx % labelStep === 0 || idx === n - 1 ? `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="11">${escapeHtml(s.short_label || `${String(s.month).padStart(2, "0")}/${String(s.year).slice(-2)}`)}</text>` : ""}
      `;
    })
    .join("");

  const pts = snapshots.map((s, idx) => `${xCenter(idx).toFixed(1)},${yScale(Number(s.net_worth || 0)).toFixed(1)}`);
  const line = n >= 2 ? `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--tone-green-bar)" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" />` : "";
  const dots = snapshots
    .map((s, idx) => `<circle class="nw-dot" data-idx="${idx}" cx="${xCenter(idx).toFixed(1)}" cy="${yScale(Number(s.net_worth || 0)).toFixed(1)}" r="4.6" fill="var(--tone-green-bar)" stroke="var(--bg-surface)" stroke-width="2" />`)
    .join("");

  container.innerHTML = `
    <div class="chart-legend">
      <span class="chart-legend-item"><i style="background:var(--brand-accent)"></i>Total Aset</span>
      <span class="chart-legend-item"><i style="background:var(--tone-red-bar)"></i>Total Utang</span>
      <span class="chart-legend-item"><i class="is-line" style="background:var(--tone-green-bar)"></i>Net Worth</span>
    </div>
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Grafik Aset, Utang, dan Net Worth Bulanan">
        ${gridLines}
        ${bars}
        ${line}
        ${dots}
        <line class="nw-crosshair" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" visibility="hidden" />
        <rect class="nw-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:pointer;" />
      </svg>
      <div class="chart-tooltip" hidden></div>
    </div>
    <p class="chart-hint">Sentuh atau arahkan kursor ke grafik untuk lihat detail tiap bulan.</p>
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
      <div style="font-weight:800;margin-bottom:2px;">${escapeHtml(s.label)}</div>
      <div>Total Aset: <b>${escapeHtml(s.total_assets_formatted)}</b></div>
      <div>Total Utang: <b>${escapeHtml(s.total_liabilities_formatted)}</b></div>
      <div>Net Worth: <b>${escapeHtml(s.net_worth_formatted)}</b></div>
      <div>Pertumbuhan: <b>${escapeHtml(s.mom_growth_formatted)}</b> (${escapeHtml(s.mom_delta_formatted)})</div>
    `;
    tip.hidden = false;
    const tipW = tip.offsetWidth;
    const cxPx = (cx / W) * rect.width;
    const half = tipW / 2 + 4;
    tip.style.left = `${Math.max(half, Math.min(rect.width - half, cxPx))}px`;
  };

  hit.addEventListener("mousemove", (ev) => showAt(ev.clientX));
  hit.addEventListener("click", (ev) => showAt(ev.clientX));
  hit.addEventListener("touchstart", (ev) => {
    if (ev.touches[0]) showAt(ev.touches[0].clientX);
  }, { passive: true });
  hit.addEventListener("touchmove", (ev) => {
    if (ev.touches[0]) showAt(ev.touches[0].clientX);
  }, { passive: true });
  wrap.addEventListener("mouseleave", () => {
    crosshair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
  // Tampilkan bulan terbaru secara default agar langsung ada gambaran
  if (!compact) {
    requestAnimationFrame(() => {
      const rect = svg.getBoundingClientRect();
      if (rect.width > 0) showAt(rect.left + (xCenter(n - 1) / W) * rect.width);
    });
  }
}

/**
 * 5b. Komposisi Aset (Donat) + Total Aset vs Total Utang + 1 kalimat insight aset produktif
 */
export function renderAssetCompositionDonut(container, comp) {
  if (!container) return;
  const data = comp || {};
  const segs = (data.segments || []).filter((s) => Number(s.pct) > 0);
  const R = 62;
  const C = 2 * Math.PI * R;
  let offset = 0;
  const arcs = segs
    .map((s) => {
      const dash = (Number(s.pct) / 100) * C;
      const arc = `<circle cx="90" cy="90" r="${R}" fill="none" stroke="${s.color}" stroke-width="22" stroke-dasharray="${dash.toFixed(2)} ${(C - dash).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 90 90)" />`;
      offset += dash;
      return arc;
    })
    .join("");

  const legend = (data.segments || [])
    .map(
      (s) => `
      <div class="donut-legend-row">
        <span class="donut-legend-name"><span class="slider-swatch" style="background:${s.color}"></span><span>${escapeHtml(s.label)}</span></span>
        <span class="num" style="font-weight:700;white-space:nowrap;">${Number(s.pct).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% <span class="text-muted" style="font-weight:500;">(${escapeHtml(formatCompactAxis(s.amount))})</span></span>
      </div>`
    )
    .join("");

  const assetsPct = Math.max(0, Math.min(100, Number(data.assets_bar_pct || 0)));
  const liabPct = Math.max(0, Math.min(100, Number(data.liabilities_bar_pct || 0)));
  const tone = data.insight_tone || "neutral";

  container.innerHTML = `
    <div class="asset-comp">
      <div class="asset-comp-top">
        <div class="donut-svg-wrap asset-donut">
          <svg viewBox="0 0 180 180" class="chart-svg" role="img" aria-label="Donat Komposisi Aset">
            <circle cx="90" cy="90" r="${R}" fill="none" stroke="var(--bg-surface-hover)" stroke-width="22" />
            ${arcs}
            <text x="90" y="86" text-anchor="middle" fill="var(--text-primary)" font-size="16" font-weight="800">${escapeHtml(formatCompactAxis(data.total_assets || 0))}</text>
            <text x="90" y="104" text-anchor="middle" fill="var(--text-muted)" font-size="10.5" font-weight="600">Total Aset</text>
          </svg>
        </div>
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
        <div class="avd-meta">Rasio utang terhadap aset: <b>${escapeHtml(data.debt_to_asset_formatted || "0,0%")}</b></div>
      </div>
      <div class="insight-callout is-${escapeHtml(tone)}">${escapeHtml(data.insight || "")}</div>
    </div>
  `;
}

/**
 * 5c. Diagram Aliran Uang: Stacked Flow Bar + Waterfall (Kas Masuk, Kewajiban, Masa Depan, Biaya Hidup, Sisa)
 */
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

  // Waterfall
  const wfMeasured = container.clientWidth || 560;
  const W = Math.max(300, Math.min(560, Math.round(wfMeasured)));
  const H = W < 420 ? 240 : 230;
  const pad = { top: 26, right: 6, bottom: 44, left: 6 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const steps = [
    { label: "Kas Masuk", start: 0, end: inflow, color: "var(--tone-green-bar)", value: inflow },
    { label: "Cicilan", start: inflow, end: inflow - debt, color: "#DC2626", value: -debt },
    { label: "Masa Depan", start: inflow - debt, end: inflow - debt - future, color: "#2563EB", value: -future },
    { label: "Biaya Hidup", start: inflow - debt - future, end: inflow - debt - future - living, color: "#D97706", value: -living },
    { label: net >= 0 ? "Surplus" : "Defisit", start: 0, end: net, color: net >= 0 ? "#0F766E" : "#DC2626", value: net },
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
      const lblSvg = parts.length === 2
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
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Waterfall Arus Kas Bulanan">
          <line x1="${pad.left}" y1="${yScale(0).toFixed(1)}" x2="${W - pad.right}" y2="${yScale(0).toFixed(1)}" stroke="var(--chart-grid)" />
          ${wf}
        </svg>
      </div>
    </div>
  `;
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

const CAT_PALETTE = [
  "#0F766E",
  "#2563EB",
  "#D97706",
  "#7C3AED",
  "#DB2777",
  "#059669",
  "#DC2626",
  "#0891B2",
  "#4F46E5",
  "#EA580C",
];

function categoryColor(idx) {
  return CAT_PALETTE[idx % CAT_PALETTE.length];
}

function formatMomBadgeHtml(c) {
  if (!c.has_prev_data) {
    return c.total_spent > 0
      ? `<span class="badge badge-neutral">Baru bln ini</span>`
      : `<span class="badge badge-neutral">Blm ada bln lalu</span>`;
  }
  const pct = Number(c.mom_delta_pct || 0);
  const sign = pct > 0 ? "+" : "";
  if (c.mom_direction === "up") {
    return `<span class="badge badge-red num nowrap-val">Naik ${sign}${pct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span>`;
  }
  if (c.mom_direction === "down") {
    return `<span class="badge badge-green num nowrap-val">Turun ${sign}${pct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%</span>`;
  }
  return `<span class="badge badge-neutral num nowrap-val">Stabil 0%</span>`;
}

/**
 * 7. Grafik Donat + Ranking Horizontal Interaktif Kategori (Klik -> Buka Drawer Rincian Kategori)
 */
export function renderCategoryAnalyticsDistribution(
  container,
  categories,
  totalSpentFormatted,
  { onSelectCategory = null } = {}
) {
  if (!container) return;
  const rows = (categories || []).filter((c) => Number(c.total_spent || 0) > 0 || Number(c.allocated_amount || 0) > 0);
  const spentRows = rows.filter((c) => Number(c.total_spent || 0) > 0);

  if (rows.length === 0) {
    container.innerHTML = emptyChartHtml(
      "Belum ada transaksi kategori",
      "Catat pengeluaran bulan ini untuk melihat distribusi, ranking, dan insight per kategori."
    );
    return;
  }

  const totalSpent = spentRows.reduce((acc, r) => acc + Number(r.total_spent || 0), 0);
  const maxSpent = Math.max(1, ...rows.map((r) => Number(r.total_spent || 0)));

  const R = 72;
  const C = 2 * Math.PI * R;
  let offset = 0;

  const slices = spentRows.map((c, i) => {
    const pct = totalSpent > 0 ? (Number(c.total_spent) / totalSpent) * 100 : 0;
    const dash = (pct / 100) * C;
    const color = categoryColor(i);
    const seg = `<circle
      cx="100" cy="100" r="${R}" fill="none" stroke="${color}" stroke-width="26"
      stroke-dasharray="${dash.toFixed(2)} ${(C - dash).toFixed(2)}"
      stroke-dashoffset="${(-offset).toFixed(2)}"
      transform="rotate(-90 100 100)"
      style="cursor:pointer;"
      data-cat-slice="${c.category_id ?? ""}"
      tabindex="${c.category_id ? "0" : "-1"}"
      role="button"
      aria-label="${escapeHtml(c.category_name)} ${escapeHtml(c.total_spent_formatted)} (${Number(c.share_percentage || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)"
    />`;
    offset += dash;
    return seg;
  });

  const rankingHtml = rows
    .map((c, i) => {
      const color = categoryColor(i);
      const barPct = maxSpent > 0 ? Math.min(100, (Number(c.total_spent || 0) / maxSpent) * 100) : 0;
      const cidAttr = c.category_id != null ? `data-cat-rank-id="${c.category_id}"` : "";
      const insightParts = [
        `${c.tx_count}x transaksi`,
        `Rata-rata ${c.avg_amount_formatted || "Rp0"}`,
        Number(c.max_amount || 0) > 0 ? `Terbesar ${c.max_amount_formatted}` : null,
      ].filter(Boolean);
      return `
        <button type="button" class="cat-ranking-row" ${cidAttr} ${c.category_id == null ? "disabled" : ""}>
          <div class="cat-ranking-top">
            <span class="cat-ranking-name">
              <span class="slider-swatch" style="background:${color};"></span>
              <span>${i + 1}. ${escapeHtml(c.category_name)}</span>
              ${formatMomBadgeHtml(c)}
            </span>
            <span class="num nowrap-val" style="font-weight:800;font-size:0.86rem;">
              ${escapeHtml(c.total_spent_formatted)}
              <span class="text-muted" style="font-weight:600;font-size:0.74rem;">(${Number(c.share_percentage || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
            </span>
          </div>
          <div class="progress-track" style="height:7px;">
            <div class="progress-fill" style="width:${barPct.toFixed(1)}%;background:${color};"></div>
          </div>
          <div class="cat-ranking-meta">
            <span>${escapeHtml(insightParts.join(" | "))}</span>
            <span class="text-muted">Ketuk untuk rincian -></span>
          </div>
        </button>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="cat-donut-ranking-wrap">
      <div class="donut-svg-wrap" style="margin:0 auto;">
        <svg viewBox="0 0 200 200" class="chart-svg" role="img" aria-label="Distribusi Belanja Kategori">
          <circle cx="100" cy="100" r="${R}" fill="none" stroke="var(--bg-surface-hover)" stroke-width="26" />
          ${slices.join("")}
          <text x="100" y="94" text-anchor="middle" fill="var(--text-primary)" font-size="14.5" font-weight="800">${escapeHtml(formatCompactAxis(totalSpent))}</text>
          <text x="100" y="113" text-anchor="middle" fill="var(--text-muted)" font-size="10.5" font-weight="600">Total ${escapeHtml(spentRows.length)} kategori</text>
        </svg>
      </div>
      <div class="cat-ranking-list">${rankingHtml}</div>
    </div>
  `;

  if (typeof onSelectCategory === "function") {
    container.querySelectorAll("[data-cat-rank-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = Number(btn.dataset.catRankId);
        if (cid) onSelectCategory(cid);
      });
    });
    container.querySelectorAll("[data-cat-slice]").forEach((el) => {
      const cid = Number(el.dataset.catSlice);
      if (!cid) return;
      el.addEventListener("click", () => onSelectCategory(cid));
      el.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          onSelectCategory(cid);
        }
      });
    });
  }
}

/**
 * 8. Grafik Tren Belanja per Kategori (Mingguan & Antar Bulan, dengan filter multi-kategori)
 */
export function renderCategoryTrendChart(
  container,
  {
    weeklyTrends = [],
    monthlyTrends = [],
    categories = [],
    mode = "monthly",
    selectedCategoryIds = [],
    onModeChange = null,
    onToggleCategory = null,
  } = {}
) {
  if (!container) return;
  const activeMode = mode === "weekly" ? "weekly" : "monthly";
  const seriesSource = activeMode === "weekly" ? weeklyTrends : monthlyTrends;
  const topCats = (categories || []).filter((c) => c.category_id != null).slice(0, 8);
  const selectedSet = new Set((selectedCategoryIds || []).map(Number));

  const chipsHtml = topCats
    .map((c, idx) => {
      const isSelected = selectedSet.has(Number(c.category_id));
      const color = categoryColor(idx);
      return `
        <button
          type="button"
          class="cat-filter-chip"
          data-trend-cat-id="${c.category_id}"
          aria-pressed="${isSelected ? "true" : "false"}"
        >
          <span class="slider-swatch" style="background:${color};"></span>
          <span>${escapeHtml(c.category_name)}</span>
        </button>
      `;
    })
    .join("");

  const activeSeriesCats =
    selectedSet.size > 0
      ? topCats.filter((c) => selectedSet.has(Number(c.category_id)))
      : [];

  const points = seriesSource.map((bucket) => {
    const byCat = bucket.by_category || {};
    let totalForBucket = 0;
    if (activeSeriesCats.length > 0) {
      for (const c of activeSeriesCats) {
        totalForBucket += Number(byCat[String(c.category_id)] || 0);
      }
    } else {
      totalForBucket = Number(bucket.total || 0);
    }
    return {
      label: bucket.label,
      total: totalForBucket,
      totalFormatted: formatRupiah(totalForBucket),
      perCat: activeSeriesCats.map((c) => ({
        id: c.category_id,
        name: c.category_name,
        val: Number(byCat[String(c.category_id)] || 0),
      })),
    };
  });

  const W = 740;
  const H = 230;
  const pad = { top: 22, right: 18, bottom: 34, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  let maxVal = 100_000;
  if (activeSeriesCats.length > 0) {
    for (const p of points) {
      for (const pc of p.perCat) {
        if (pc.val > maxVal) maxVal = pc.val;
      }
    }
  } else {
    for (const p of points) {
      if (p.total > maxVal) maxVal = p.total;
    }
  }
  const niceMax = Math.ceil(maxVal / 50_000) * 50_000 || 100_000;
  const yScale = (v) => pad.top + plotH - (Math.max(0, v) / niceMax) * plotH;

  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const gridSvg = ticks
    .map((t) => {
      const val = Math.round(niceMax * t);
      const y = yScale(val);
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="var(--chart-grid)" stroke-dasharray="${t === 0 ? "0" : "3 3"}" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="var(--chart-axis)" font-size="10.5">${formatCompactAxis(val)}</text>
      `;
    })
    .join("");

  const stepX = points.length > 0 ? plotW / points.length : plotW;
  let dataSvg = "";

  if (activeSeriesCats.length > 0 && points.length > 0) {
    // Multi-line SVG per kategori terpilih
    dataSvg = activeSeriesCats
      .map((c) => {
        const colorIdx = topCats.findIndex((tc) => Number(tc.category_id) === Number(c.category_id));
        const color = categoryColor(colorIdx >= 0 ? colorIdx : 0);
        const coords = points.map((p, i) => {
          const cx = pad.left + i * stepX + stepX / 2;
          const pc = p.perCat.find((item) => Number(item.id) === Number(c.category_id));
          const cy = yScale(pc ? pc.val : 0);
          return { cx, cy, val: pc ? pc.val : 0 };
        });
        const pathD = coords.map((pt, idx) => `${idx === 0 ? "M" : "L"} ${pt.cx.toFixed(1)} ${pt.cy.toFixed(1)}`).join(" ");
        const dots = coords
          .map(
            (pt) => `<circle cx="${pt.cx.toFixed(1)}" cy="${pt.cy.toFixed(1)}" r="4.2" fill="${color}" stroke="var(--bg-surface)" stroke-width="1.5"><title>${escapeHtml(c.category_name)}: ${escapeHtml(formatRupiah(pt.val))}</title></circle>`
          )
          .join("");
        return `<path d="${pathD}" fill="none" stroke="${color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />${dots}`;
      })
      .join("");
  } else {
    // Batang total belanja
    const barW = Math.min(46, Math.max(18, stepX * 0.5));
    dataSvg = points
      .map((p, i) => {
        const cx = pad.left + i * stepX + stepX / 2;
        const x = cx - barW / 2;
        const y = yScale(p.total);
        const h = Math.max(2, pad.top + plotH - y);
        return `
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="5" fill="var(--chart-bar-primary)">
            <title>${escapeHtml(p.label)}: ${escapeHtml(p.totalFormatted)}</title>
          </rect>
          <text x="${cx.toFixed(1)}" y="${Math.max(12, y - 5).toFixed(1)}" text-anchor="middle" fill="var(--text-primary)" font-size="10.5" font-weight="700">${escapeHtml(formatCompactAxis(p.total))}</text>
        `;
      })
      .join("");
  }

  const xLabelsSvg = points
    .map((p, i) => {
      const cx = pad.left + i * stepX + stepX / 2;
      return `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="var(--chart-axis)" font-size="10.5">${escapeHtml(p.label)}</text>`;
    })
    .join("");

  container.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
      <div class="tabs-bar" role="tablist" aria-label="Rentang Tren Kategori">
        <button type="button" class="tab-btn ${activeMode === "weekly" ? "is-active" : ""}" data-trend-mode="weekly">Mingguan</button>
        <button type="button" class="tab-btn ${activeMode === "monthly" ? "is-active" : ""}" data-trend-mode="monthly">Antar Bulan</button>
      </div>
      <button type="button" class="btn btn-subtle btn-xs" data-trend-clear-filter ${selectedSet.size === 0 ? "disabled" : ""}>Semua Kategori (${topCats.length})</button>
    </div>

    ${topCats.length ? `<div class="cat-filter-chips" role="group" aria-label="Filter kategori tren">${chipsHtml}</div>` : ""}

    <div class="chart-wrap">
      <svg viewBox="0 0 ${W} ${H}" class="chart-svg" role="img" aria-label="Grafik Tren Pengeluaran Kategori">
        ${gridSvg}
        ${dataSvg}
        ${xLabelsSvg}
      </svg>
    </div>
  `;

  container.querySelectorAll("[data-trend-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (typeof onModeChange === "function") onModeChange(btn.dataset.trendMode);
    });
  });

  container.querySelector("[data-trend-clear-filter]")?.addEventListener("click", () => {
    if (typeof onToggleCategory === "function") onToggleCategory(null);
  });

  container.querySelectorAll("[data-trend-cat-id]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const cid = Number(chip.dataset.trendCatId);
      if (typeof onToggleCategory === "function" && cid) onToggleCategory(cid);
    });
  });
}
