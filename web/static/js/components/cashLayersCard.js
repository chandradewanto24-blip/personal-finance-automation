/* Kartu Posisi Kas Nyata 3 Lapis (Stacked Bar 3 Warna, Pos Terkunci, Saldo Efektif, Cash Runway, Net Cashflow) */

import { escapeHtml } from "../utils.js";

function formatRunwayDays(days) {
  if (days === null || days === undefined) return "Aman (belum ada pengeluaran)";
  const num = Number(days);
  if (!Number.isFinite(num)) return "-";
  return `${num.toLocaleString("id-ID", { maximumFractionDigits: 1 })} hari`;
}

export function renderCashThreeLayersCard(
  container,
  cashLayers,
  {
    title = "Posisi Kas Nyata",
    subtitle = "Pembagian menyeluruh total saldo dompet secara konsisten di semua menu.",
    onLockFund = null,
    onNavigateBudget = null,
    onNavigatePockets = null,
    onNavigateDebts = null,
    compact = false,
  } = {}
) {
  if (!container) return;
  const cl = cashLayers || {
    total_saldo_kas: 0,
    total_saldo_kas_formatted: "Rp0",
    sisa_budget_operasional: 0,
    sisa_budget_operasional_formatted: "Rp0",
    sisa_budget_pct: 0,
    sisa_pos_terkunci: 0,
    sisa_pos_terkunci_formatted: "Rp0",
    sisa_pos_terkunci_pct: 0,
    dana_bebas_murni: 0,
    dana_bebas_murni_formatted: "Rp0",
    dana_bebas_pct: 0,
    is_cash_deficit: false,
    deficit_amount_formatted: "Rp0",
    period_exists: false,
    locked_pockets_summary: [],
    piutang_aktif: 0,
    piutang_aktif_formatted: "Rp0",
    utang_aktif: 0,
    utang_aktif_formatted: "Rp0",
    piutang_utang_bersih_formatted: "Rp0",
    saldo_efektif: 0,
    saldo_efektif_formatted: "Rp0",
    net_cashflow: null,
    cash_runway: null,
  };

  const budgetPct = Number(cl.sisa_budget_pct || 0);
  const lockedPct = Number(cl.sisa_pos_terkunci_pct || 0);
  const freePct = Number(cl.dana_bebas_pct || 0);
  const pockets = Array.isArray(cl.locked_pockets_summary) ? cl.locked_pockets_summary : [];
  const nc = cl.net_cashflow || null;
  const cr = cl.cash_runway || null;

  const ncBadgeCls =
    nc?.status === "surplus"
      ? "badge-green"
      : nc?.status === "defisit"
        ? "badge-red"
        : "badge-neutral";
  const ncLabel =
    nc?.status === "surplus"
      ? "Surplus Kas"
      : nc?.status === "defisit"
        ? "Defisit Kas"
        : "Impas";

  container.innerHTML = `
    <section class="section-block card cash-layers-card ${cl.is_cash_deficit ? "has-cash-deficit" : ""} ${compact ? "is-compact" : ""}" aria-label="Posisi Kas Nyata 3 Lapis">
      <div class="card-title-row" style="margin-bottom:10px;">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2>${escapeHtml(title)}</h2>
            ${
              cl.is_cash_deficit
                ? `<span class="badge badge-red">Defisit Kas ${escapeHtml(cl.deficit_amount_formatted)}</span>`
                : `<span class="badge badge-green">Kas Seimbang</span>`
            }
          </div>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">${escapeHtml(subtitle)}</p>
        </div>
        <div class="cash-layers-formula num" aria-label="Total Saldo Kas Nyata">
          Total Kas Nyata <strong class="num nowrap-val">${escapeHtml(cl.total_saldo_kas_formatted)}</strong>
        </div>
      </div>

      ${
        cl.is_cash_deficit
          ? `<div class="callout callout-danger" style="margin-bottom:12px;">
              <strong>Peringatan Defisit Kas:</strong> Sisa alokasi budget operasional ditambah pos terkunci melebihi total saldo dompet sebesar <strong class="num">${escapeHtml(cl.deficit_amount_formatted)}</strong>. Kurangi target budget atau lepas sebagian Pos Terkunci agar kas aman.
            </div>`
          : ""
      }

      <!-- Stacked Progress Bar 3 Warna -->
      <div class="cash-stack-wrap">
        <div class="cash-stack-header">
          <span>Komposisi Kas 3 Lapis</span>
          <span class="num nowrap-val">${escapeHtml(cl.total_saldo_kas_formatted)}</span>
        </div>
        <div class="cash-stack-track" role="img" aria-label="Proporsi Sisa Budget ${budgetPct}%, Pos Terkunci ${lockedPct}%, Dana Bebas ${freePct}%">
          <div class="cash-stack-seg is-budget" style="width:${Math.max(0, Math.min(100, budgetPct))}%;" title="Sisa Budget Operasional ${budgetPct}%"></div>
          <div class="cash-stack-seg is-locked" style="width:${Math.max(0, Math.min(100, lockedPct))}%;" title="Sisa Pos Terkunci ${lockedPct}%"></div>
          <div class="cash-stack-seg is-free" style="width:${Math.max(0, Math.min(100, freePct))}%;" title="Dana Bebas Murni ${freePct}%"></div>
        </div>
        <div class="cash-stack-legend">
          <div class="cash-stack-legend-item">
            <span class="cash-stack-dot is-budget" aria-hidden="true"></span>
            <span class="num">Budget: <b>${escapeHtml(cl.sisa_budget_operasional_formatted)}</b> (${budgetPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
          </div>
          <div class="cash-stack-legend-item">
            <span class="cash-stack-dot is-locked" aria-hidden="true"></span>
            <span class="num">Pos Terkunci: <b>${escapeHtml(cl.sisa_pos_terkunci_formatted)}</b> (${lockedPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
          </div>
          <div class="cash-stack-legend-item">
            <span class="cash-stack-dot is-free" aria-hidden="true"></span>
            <span class="num">Dana Bebas: <b>${escapeHtml(cl.dana_bebas_murni_formatted)}</b> (${freePct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</span>
          </div>
        </div>
      </div>

      <div class="cash-layers-grid">
        <div class="cash-layer-box">
          <div class="cash-layer-kicker">Total Saldo Kas</div>
          <div class="cash-layer-val num">${escapeHtml(cl.total_saldo_kas_formatted)}</div>
          <div class="cash-layer-sub">Seluruh saldo rekening & dompet aktif</div>
        </div>

        <div class="cash-layer-box ${onNavigateBudget ? "is-clickable" : ""}" ${onNavigateBudget ? 'role="button" tabindex="0" data-cl-action="budget"' : ""}>
          <div class="cash-layer-kicker">1. Sisa Budget Operasional (${budgetPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</div>
          <div class="cash-layer-val num">${escapeHtml(cl.sisa_budget_operasional_formatted)}</div>
          <div class="cash-layer-sub">${cl.period_exists ? "Cadangan belanja harian bulan ini" : "Target bulan ini belum diatur"}</div>
        </div>

        <div class="cash-layer-box ${onNavigatePockets ? "is-clickable" : ""}" ${onNavigatePockets ? 'role="button" tabindex="0" data-cl-action="pockets"' : ""}>
          <div class="cash-layer-kicker">2. Sisa Pos Terkunci (${lockedPct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</div>
          <div class="cash-layer-val num">${escapeHtml(cl.sisa_pos_terkunci_formatted)}</div>
          <div class="cash-layer-sub">${pockets.length} pos aktif | Kewajiban & dana tertahan</div>
        </div>

        <div class="cash-layer-box is-highlight ${cl.is_cash_deficit ? "is-deficit" : ""}">
          <div class="cash-layer-top-row">
            <div>
              <div class="cash-layer-kicker">3. Dana Bebas Murni (${freePct.toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)</div>
              <div class="cash-layer-val num ${cl.is_cash_deficit ? "text-neg" : "text-pos"}">${escapeHtml(cl.dana_bebas_murni_formatted)}</div>
            </div>
            ${
              onLockFund
                ? `<button type="button" class="btn btn-primary btn-xs cash-layer-cta" data-open-lock-fund>+ Kunci Dana</button>`
                : ""
            }
          </div>
          <div class="cash-layer-sub">${
            cl.is_cash_deficit
              ? "Komitmen alokasi melebihi kas likuid saat ini"
              : "Dana bebas penuh siap dikunci ke Pos atau ditabung"
          }</div>
        </div>
      </div>

      ${
        pockets.length
          ? `<div class="cash-locked-pockets-mini">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <span style="font-size:0.76rem;font-weight:700;color:var(--text-secondary);">Progress Pos Terkunci Aktif (${pockets.length})</span>
                ${
                  onNavigatePockets
                    ? `<button type="button" class="btn btn-ghost btn-xs" data-cl-action="pockets-link">Kelola Pos -></button>`
                    : ""
                }
              </div>
              <div class="cash-locked-mini-grid">
                ${pockets
                  .slice(0, 4)
                  .map(
                    (p) => `
                  <div class="cash-locked-mini-chip">
                    <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                      <strong style="font-size:0.78rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(p.name)}</strong>
                      <span class="num" style="font-size:0.74rem;font-weight:800;white-space:nowrap;">${escapeHtml(p.remaining_amount_formatted)}</span>
                    </div>
                    <div class="progress-track" style="height:5px;">
                      <div class="progress-fill" style="width:${Math.max(0, Math.min(100, Number(p.pct_remaining || 0)))}%;background:var(--brand-accent);"></div>
                    </div>
                    <div class="text-muted num" style="font-size:0.68rem;">Sisa ${Number(p.pct_remaining || 0).toLocaleString("id-ID", { maximumFractionDigits: 0 })}% dari ${escapeHtml(p.target_amount_formatted)}</div>
                  </div>
                `
                  )
                  .join("")}
              </div>
            </div>`
          : ""
      }

      <!-- Saldo Efektif (+Piutang / -Utang) -->
      <div class="cash-efektif-bar" id="dash-saldo-efektif-row">
        <div>
          <span style="font-size:0.74rem;font-weight:700;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.03em;">Saldo Efektif (+Piutang / -Utang)</span>
          <div class="text-muted" style="font-size:0.76rem;margin-top:2px;">
            Kas <span class="num nowrap-val">${escapeHtml(cl.total_saldo_kas_formatted)}</span>
            + Piutang <span class="num nowrap-val">${escapeHtml(cl.piutang_aktif_formatted || "Rp0")}</span>
            - Utang <span class="num nowrap-val">${escapeHtml(cl.utang_aktif_formatted || "Rp0")}</span>
            (Bersih <span class="num nowrap-val">${escapeHtml(cl.piutang_utang_bersih_formatted || "Rp0")}</span>)
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:10px;">
          <strong class="num nowrap-val ${Number(cl.saldo_efektif || 0) < 0 ? "text-neg" : "text-pos"}" style="font-size:1.05rem;">${escapeHtml(cl.saldo_efektif_formatted || cl.total_saldo_kas_formatted)}</strong>
          ${
            onNavigateDebts
              ? `<button type="button" class="btn btn-subtle btn-xs" data-cl-action="debts">Rincian -></button>`
              : ""
          }
        </div>
      </div>

      ${
        cr || nc
          ? `<div class="cash-insights-grid">
              ${
                cr
                  ? `<div class="cash-insight-box" id="dash-cash-runway-box">
                      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
                        <span class="compact-stat-label">Ketahanan Kas (Cash Runway)</span>
                        <span class="badge badge-teal num nowrap-val">${escapeHtml(cr.liquid_cash_formatted || cl.total_saldo_kas_formatted)} cair</span>
                      </div>
                      <div style="display:flex;gap:14px;flex-wrap:wrap;margin-top:4px;">
                        <div>
                          <div class="text-muted" style="font-size:0.7rem;">Kecepatan belanja sekarang (${escapeHtml(cr.burn_rate_daily_formatted || "Rp0")}/hr)</div>
                          <strong class="num nowrap-val" style="font-size:0.9rem;">${escapeHtml(formatRunwayDays(cr.days_on_burn_rate))}</strong>
                        </div>
                        <div>
                          <div class="text-muted" style="font-size:0.7rem;">Sesuai budget dasar (${escapeHtml(cr.base_daily_budget_formatted || "Rp0")}/hr)</div>
                          <strong class="num nowrap-val" style="font-size:0.9rem;">${escapeHtml(formatRunwayDays(cr.days_on_base_budget))}</strong>
                        </div>
                      </div>
                    </div>`
                  : ""
              }
              ${
                nc
                  ? `<div class="cash-insight-box" id="dash-net-cashflow-box">
                      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
                        <span class="compact-stat-label">Arus Kas Bersih Bulan Ini (Net Cashflow)</span>
                        <span class="badge ${ncBadgeCls}">${escapeHtml(ncLabel)}</span>
                      </div>
                      <div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:4px;">
                        <div class="text-muted" style="font-size:0.75rem;">
                          Masuk <strong class="num text-pos nowrap-val">${escapeHtml(nc.total_masuk_formatted || "Rp0")}</strong>
                          vs Keluar Riil <strong class="num text-neg nowrap-val">${escapeHtml(nc.total_keluar_riil_formatted || "Rp0")}</strong>
                        </div>
                        <strong class="num nowrap-val ${nc.status === "defisit" ? "text-neg" : "text-pos"}" style="font-size:0.94rem;">${escapeHtml(nc.net_amount_formatted || "Rp0")}</strong>
                      </div>
                    </div>`
                  : ""
              }
            </div>`
          : ""
      }
    </section>
  `;

  if (onLockFund) {
    container.querySelector("[data-open-lock-fund]")?.addEventListener("click", (ev) => {
      ev.stopPropagation();
      onLockFund(cl);
    });
  }
  if (onNavigateBudget) {
    const el = container.querySelector('[data-cl-action="budget"]');
    el?.addEventListener("click", onNavigateBudget);
    el?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        onNavigateBudget();
      }
    });
  }
  if (onNavigatePockets) {
    const el = container.querySelector('[data-cl-action="pockets"]');
    el?.addEventListener("click", onNavigatePockets);
    el?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        onNavigatePockets();
      }
    });
    container.querySelector('[data-cl-action="pockets-link"]')?.addEventListener("click", onNavigatePockets);
  }
  if (onNavigateDebts) {
    container.querySelector('[data-cl-action="debts"]')?.addEventListener("click", onNavigateDebts);
  }
}
