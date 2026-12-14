/* Kartu Kas 3 Lapis (Total Saldo = Sisa Budget Operasional + Sisa Pos Terkunci + Dana Bebas Murni) */

import { escapeHtml } from "../utils.js";

export function renderCashThreeLayersCard(
  container,
  cashLayers,
  {
    title = "Kas 3 Lapis",
    subtitle = "Pembagian menyeluruh total saldo dompet secara konsisten di semua menu.",
    onLockFund = null,
    onNavigateBudget = null,
    onNavigatePockets = null,
    compact = false,
  } = {}
) {
  if (!container) return;
  const cl = cashLayers || {
    total_saldo_kas: 0,
    total_saldo_kas_formatted: "Rp0",
    sisa_budget_operasional: 0,
    sisa_budget_operasional_formatted: "Rp0",
    sisa_pos_terkunci: 0,
    sisa_pos_terkunci_formatted: "Rp0",
    dana_bebas_murni: 0,
    dana_bebas_murni_formatted: "Rp0",
    is_cash_deficit: false,
    deficit_amount_formatted: "Rp0",
    period_exists: false,
  };

  container.innerHTML = `
    <section class="section-block card cash-layers-card ${cl.is_cash_deficit ? "has-cash-deficit" : ""} ${compact ? "is-compact" : ""}" aria-label="Ringkasan Kas 3 Lapis">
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
        <div class="cash-layers-formula num" aria-label="Rumus Kas 3 Lapis">
          Total Kas <strong class="num">${escapeHtml(cl.total_saldo_kas_formatted)}</strong>
        </div>
      </div>

      ${
        cl.is_cash_deficit
          ? `<div class="callout callout-danger" style="margin-bottom:12px;">
              <strong>Peringatan Defisit Kas:</strong> Sisa alokasi budget operasional ditambah pos terkunci melebihi total saldo dompet sebesar <strong class="num">${escapeHtml(cl.deficit_amount_formatted)}</strong>. Kurangi target budget atau lepas sebagian Pos Terkunci agar kas aman.
            </div>`
          : ""
      }

      <div class="cash-layers-grid">
        <div class="cash-layer-box">
          <div class="cash-layer-kicker">Total Saldo Kas</div>
          <div class="cash-layer-val num">${escapeHtml(cl.total_saldo_kas_formatted)}</div>
          <div class="cash-layer-sub">Seluruh saldo rekening & dompet aktif</div>
        </div>

        <div class="cash-layer-box ${onNavigateBudget ? "is-clickable" : ""}" ${onNavigateBudget ? 'role="button" tabindex="0" data-cl-action="budget"' : ""}>
          <div class="cash-layer-kicker">1. Sisa Budget Operasional</div>
          <div class="cash-layer-val num">${escapeHtml(cl.sisa_budget_operasional_formatted)}</div>
          <div class="cash-layer-sub">${cl.period_exists ? "Cadangan belanja harian bulan ini" : "Target bulan ini belum diatur"}</div>
        </div>

        <div class="cash-layer-box ${onNavigatePockets ? "is-clickable" : ""}" ${onNavigatePockets ? 'role="button" tabindex="0" data-cl-action="pockets"' : ""}>
          <div class="cash-layer-kicker">2. Sisa Pos Terkunci</div>
          <div class="cash-layer-val num">${escapeHtml(cl.sisa_pos_terkunci_formatted)}</div>
          <div class="cash-layer-sub">Kewajiban, tabungan & dana tertahan</div>
        </div>

        <div class="cash-layer-box is-highlight ${cl.is_cash_deficit ? "is-deficit" : ""}">
          <div class="cash-layer-top-row">
            <div>
              <div class="cash-layer-kicker">3. Dana Bebas Murni</div>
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
  }
}
