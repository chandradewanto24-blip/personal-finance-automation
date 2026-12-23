/* Menu 4: Dompet Bersih (2 Sub-tab: Rekening | Cek Saldo, Kas 3 Lapis, & Drawer Mutasi m-Banking) */

import { api } from "../api.js";
import {
  openAccountMutationsDrawer,
  openIncomeDrawer,
  openTransferDrawer,
} from "../components/accountMutationsDrawer.js";
import { renderCashThreeLayersCard } from "../components/cashLayersCard.js";
import { openAccountEditor } from "../components/editors.js";
import { openLockedPocketModal } from "../components/lockedPocketsPanel.js";
import {
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  getLocalTodayIso,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

export async function renderWalletsView(container, app) {
  const { state } = app;
  const data = await api.getWallets({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ledger = data.ledger_summary;
  const cashLayers = data.cash_three_layers || {};
  const subTab = state.walletSubTab === "reconcile" ? "reconcile" : "accounts";
  state.walletSubTab = subTab;
  const walletFilter = state.walletFilter || "all";
  state.walletFilter = walletFilter;

  const activeAccounts = (data.accounts || []).filter((a) => a.is_active);
  const incomeSources = state.meta?.income_sources || ["Gaji Bulanan", "Bonus", "Cashback", "Lainnya"];
  const pocketTypes = state.meta?.locked_pocket_types || [
    { value: "savings_buffer", label: "Tabungan / Buffer" },
    { value: "routine_obligation", label: "Kewajiban Rutin" },
    { value: "other", label: "Lainnya" },
  ];

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Dompet & Rekening</h1>
        <p class="page-header-sub">Saldo m-Banking tetap utuh. Ketuk kartu rekening mana saja untuk melihat Mutasi lengkap.</p>
      </div>
      <div class="wallet-quick-actions">
        <button type="button" class="btn btn-subtle btn-sm" id="btn-w-open-income">Catat Pemasukan</button>
        <button type="button" class="btn btn-subtle btn-sm" id="btn-w-open-transfer">Transfer</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-add-account">+ Tambah Akun</button>
      </div>
    </div>

    <!-- Kas 3 Lapis (Single Source of Truth Backend) -->
    <div id="wallets-cash-layers-slot"></div>

    <!-- Submenu Dompet Bersih (2 Tab: Rekening | Cek Saldo) -->
    <section class="section-block card">
      <div class="card-title-row" style="margin-bottom:14px;">
        <div class="tabs-bar" role="tablist" aria-label="Menu Dompet">
          <button type="button" class="tab-btn ${subTab === "accounts" ? "is-active" : ""}" data-wtab="accounts" id="tab-wallet-accounts">Rekening (${(data.accounts || []).length})</button>
          <button type="button" class="tab-btn ${subTab === "reconcile" ? "is-active" : ""}" data-wtab="reconcile" id="tab-wallet-reconcile">Cek Saldo</button>
        </div>
      </div>
      <div id="wallet-sub-slot"></div>
    </section>
  `;

  renderCashThreeLayersCard(container.querySelector("#wallets-cash-layers-slot"), cashLayers, {
    title: "Kas 3 Lapis",
    subtitle: "Total Saldo Dompet = Sisa Budget Operasional + Sisa Pos Terkunci + Dana Bebas Murni.",
    onLockFund: () =>
      openLockedPocketModal({
        pocket: null,
        cashLayers,
        accounts: activeAccounts,
        pocketTypes,
        state,
        onSaved: () => app.refreshAll(),
      }),
    onNavigateBudget: () => app.navigate("budget", { budgetSubTab: "planner" }),
    onNavigatePockets: () => app.navigate("budget", { budgetSubTab: "pockets" }),
  });

  container.querySelector("#btn-add-account")?.addEventListener("click", () => {
    openAccountEditor(null, { state, onSaved: () => app.refreshAll() });
  });
  container.querySelector("#btn-w-open-income")?.addEventListener("click", () => {
    openIncomeDrawer({
      accounts: activeAccounts,
      incomeSources,
      state,
      onSaved: () => app.refreshAll(),
    });
  });
  container.querySelector("#btn-w-open-transfer")?.addEventListener("click", () => {
    openTransferDrawer({
      accounts: activeAccounts,
      state,
      onSaved: () => app.refreshAll(),
    });
  });

  container.querySelectorAll("[data-wtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletSubTab = btn.dataset.wtab;
      renderWalletsView(container, app);
    });
  });

  const subSlot = container.querySelector("#wallet-sub-slot");
  if (subTab === "reconcile") {
    renderReconcileSubTab(subSlot, data, activeAccounts, app);
  } else {
    renderAccountsSubTab(subSlot, data, walletFilter, container, app);
  }
}

function renderAccountsSubTab(slot, data, walletFilter, rootContainer, app) {
  const { state } = app;
  const matchesFilter = (acc) => {
    if (walletFilter === "liquid") return ["bank", "ewallet", "cash"].includes(acc.account_type);
    if (walletFilter === "savings") return acc.account_type === "savings";
    if (walletFilter === "reward") return acc.account_type === "reward_wallet";
    return true;
  };
  const filtered = (data.accounts || []).filter(matchesFilter);
  const automationLogs = Array.isArray(data.automation_logs) ? data.automation_logs : [];
  const incomes = Array.isArray(data.incomes) ? data.incomes : [];
  const incomeSources = state.meta?.income_sources || [
    "Gaji Bulanan",
    "Bonus & Tunjangan",
    "Freelance & Proyek",
    "Investasi & Dividen",
    "Pengembalian / Cashback",
    "Lainnya",
  ];
  const showAllIncomes = Boolean(state.showAllWalletIncomes);
  const visibleIncomes = showAllIncomes ? incomes : incomes.slice(0, 10);

  const openMutasiForAccount = (accId) => {
    openAccountMutationsDrawer({
      accountId: accId,
      app,
      onOpenReconcile: (targetAccId) => {
        state.reconcileAccountId = targetAccId;
        state.walletSubTab = "reconcile";
        renderWalletsView(rootContainer, app);
      },
      onOpenAutomation: (acc) => {
        openAccountAutomationDrawer(acc, { onSaved: () => app.refreshAll() });
      },
      onMutated: () => app.refreshAll(),
    });
  };

  slot.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="tabs-bar" role="group" aria-label="Filter jenis akun">
        <button type="button" class="tab-btn ${walletFilter === "all" ? "is-active" : ""}" data-af="all">Semua (${(data.accounts || []).length})</button>
        <button type="button" class="tab-btn ${walletFilter === "liquid" ? "is-active" : ""}" data-af="liquid">Dana Cair</button>
        <button type="button" class="tab-btn ${walletFilter === "savings" ? "is-active" : ""}" data-af="savings">Tabungan</button>
        <button type="button" class="tab-btn ${walletFilter === "reward" ? "is-active" : ""}" data-af="reward">Reward</button>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn btn-subtle btn-xs" id="btn-run-automation">Proses Bunga/Biaya Sekarang</button>
      </div>
    </div>
    ${
      filtered.length
        ? `<div class="grid-auto-wallets">
            ${filtered
              .map((acc) => {
                const lockedVal = Number(acc.locked_amount || 0);
                const linkedCount = Number(acc.linked_pocket_count || 0);
                const hasLockedSplit = lockedVal > 0 || linkedCount > 0;
                const intSum = acc.interest_summary || {};
                const hasInterest = Boolean(acc.interest_enabled && intSum.badge_text);
                const hasAdminFee = Boolean(acc.admin_fee_enabled && Number(acc.monthly_admin_fee || 0) > 0);
                return `
              <article class="wallet-card wallet-card-interactive type-${escapeHtml(acc.account_type)} ${acc.is_active ? "" : "is-inactive"}" data-account-card="${acc.id}" tabindex="0" role="button" aria-label="Lihat mutasi rekening ${escapeHtml(acc.name)}">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                  <div style="min-width:0;">
                    <h3 style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(acc.name)}</h3>
                    <span class="text-muted" style="font-size:0.75rem;">${escapeHtml(acc.account_type_label)}</span>
                  </div>
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span class="badge badge-teal wallet-mutasi-pill">Lihat Mutasi</span>
                    <span class="badge ${acc.is_active ? "badge-green" : "badge-neutral"}">${acc.is_active ? "Aktif" : "Nonaktif"}</span>
                  </div>
                </div>
                <div>
                  <div class="metric-label">Saldo Asli Rekening</div>
                  <div class="wallet-balance num">${escapeHtml(acc.current_balance_formatted)}</div>
                  ${
                    hasLockedSplit
                      ? `<div class="wallet-lock-split num">
                          <span>Terkunci ${escapeHtml(acc.locked_amount_formatted)}</span>
                          <span class="sep">|</span>
                          <span class="${acc.is_free_deficit ? "text-neg" : "text-pos"}">Bebas ${escapeHtml(acc.free_amount_formatted)}</span>
                        </div>`
                      : ""
                  }
                  <div class="text-muted" style="font-size:0.74rem;margin-top:4px;">
                    Saldo awal ${escapeHtml(acc.initial_balance_formatted)}
                    ${Number(acc.mutation_count ?? acc.reference_count ?? 0) > 0 ? ` | ${Number(acc.mutation_count ?? acc.reference_count ?? 0)} mutasi` : ""}
                  </div>
                  ${
                    hasInterest || hasAdminFee
                      ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">
                          ${
                            hasInterest
                              ? `<span class="wallet-rule-badge">${escapeHtml(intSum.badge_text)}${
                                  intSum.estimated_daily_net_formatted
                                    ? ` | Est. ${escapeHtml(intSum.estimated_daily_net_formatted)}/hr`
                                    : ""
                                }</span>`
                              : ""
                          }
                          ${
                            hasAdminFee
                              ? `<span class="wallet-rule-badge">Admin ${escapeHtml(acc.monthly_admin_fee_formatted)}/bln (Tgl ${acc.admin_fee_day})</span>`
                              : ""
                          }
                        </div>`
                      : ""
                  }
                </div>
                <div class="wallet-actions">
                  <button type="button" class="btn btn-subtle btn-xs" data-auto-acc="${acc.id}">Atur Bunga/Admin</button>
                  <button type="button" class="btn btn-subtle btn-xs" data-edit-acc="${acc.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-acc="${acc.id}">Hapus</button>
                </div>
              </article>
            `;
              })
              .join("")}
          </div>`
        : `<div class="empty-state">
            <h3>Belum ada akun di kategori ini</h3>
            <p>Ubah filter di atas atau ketuk <b>+ Tambah Akun</b> di pojok kanan atas.</p>
          </div>`
    }
    <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border-subtle);" id="wallet-incomes-section">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <div>
          <h3 style="margin-bottom:2px;">Pemasukan ${escapeHtml(data.month_label || "Bulan Ini")} (${incomes.length})</h3>
          <p class="text-muted" style="font-size:0.78rem;">Total masuk bulan ini: <strong class="num text-pos">${escapeHtml(data.incomes_total_formatted || "Rp0")}</strong>. Edit atau hapus langsung dari sini.</p>
        </div>
        ${
          data.period_closed
            ? ""
            : `<button type="button" class="btn btn-subtle btn-xs" id="btn-w-sub-add-income">+ Catat Pemasukan</button>`
        }
      </div>
      ${
        data.period_closed && incomes.length > 0
          ? '<div class="callout" style="margin-bottom:10px;">Periode bulan ini sudah ditutup. Buka kembali lewat Dashboard jika perlu mengubah pemasukan.</div>'
          : ""
      }
      ${
        incomes.length
          ? `<div class="list-stack" id="wallet-incomes-list">
              ${visibleIncomes
                .map(
                  (inc) => `
                <div class="list-row" style="padding:10px 12px;" data-wallet-inc="${inc.id}">
                  <div class="list-row-main">
                    <div class="list-row-title">
                      <span>${escapeHtml(inc.source)}</span>
                      <span class="badge badge-green">Pemasukan</span>
                    </div>
                    <div class="list-row-sub">
                      ${escapeHtml(inc.date_label)} | ${escapeHtml(inc.account_name)}${inc.notes ? ` | ${escapeHtml(inc.notes)}` : ""}
                    </div>
                  </div>
                  <div class="list-row-right">
                    <span class="tx-amount num text-pos">+${escapeHtml(inc.amount_formatted)}</span>
                    ${
                      data.period_closed
                        ? ""
                        : `<div class="row-actions">
                            <button type="button" class="btn btn-subtle btn-xs" data-edit-wallet-inc="${inc.id}" aria-label="Edit pemasukan ${escapeHtml(inc.source)}">Edit</button>
                            <button type="button" class="btn btn-danger-soft btn-xs" data-del-wallet-inc="${inc.id}" aria-label="Hapus pemasukan ${escapeHtml(inc.source)}">Hapus</button>
                          </div>`
                    }
                  </div>
                </div>
              `
                )
                .join("")}
            </div>
            ${
              incomes.length > 10
                ? `<div style="margin-top:10px;display:flex;justify-content:center;">
                    <button type="button" class="btn btn-subtle btn-xs" id="btn-w-toggle-incomes">
                      ${showAllIncomes ? "Ringkas daftar" : `Tampilkan semua (${incomes.length})`}
                    </button>
                  </div>`
                : ""
            }`
          : `<p class="text-muted" style="font-size:0.84rem;">Belum ada pemasukan tercatat di ${escapeHtml(data.month_label || "bulan ini")}.</p>`
      }
    </div>
    <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border-subtle);">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <div>
          <h3 style="margin-bottom:2px;">Riwayat Bunga & Biaya Otomatis</h3>
          <p class="text-muted" style="font-size:0.78rem;">Bunga menambah saldo rekening tanpa mengganggu budget harian. Entri yang dihapus ditandai skip agar tidak muncul lagi.</p>
        </div>
      </div>
      ${
        automationLogs.length
          ? `<div class="list-stack">
              ${automationLogs
                .slice(0, 12)
                .map(
                  (log) => `
                <div class="list-row" style="padding:10px 12px;gap:10px;flex-wrap:wrap;" data-auto-log="${log.id}">
                  <div class="list-row-main">
                    <div class="list-row-title" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span>${escapeHtml(log.account_name || "-")}</span>
                      <span class="badge ${log.rule_type === "interest" ? "badge-green" : "badge-neutral"}">${escapeHtml(log.rule_type_label)}</span>
                    </div>
                    <div class="list-row-sub">
                      ${escapeHtml(log.date_label)} | Basis ${escapeHtml(log.base_balance_formatted)}
                      ${log.tax_amount > 0 ? ` | Pajak ${escapeHtml(log.tax_amount_formatted)}` : ""}
                      ${log.notes ? ` | ${escapeHtml(log.notes)}` : ""}
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:8px;">
                    <span class="tx-amount ${log.net_amount >= 0 ? "text-pos" : "text-neg"}">${escapeHtml(log.net_amount_formatted)}</span>
                    <button type="button" class="btn btn-subtle btn-xs" data-edit-autolog="${log.id}">Edit</button>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-del-autolog="${log.id}">Hapus</button>
                  </div>
                </div>
              `
                )
                .join("")}
            </div>`
          : `<p class="text-muted" style="font-size:0.84rem;">Belum ada bunga atau biaya admin otomatis yang tercatat.</p>`
      }
    </div>
  `;

  slot.querySelectorAll("[data-af]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletFilter = btn.dataset.af;
      renderAccountsSubTab(slot, data, state.walletFilter, rootContainer, app);
    });
  });

  slot.querySelector("#btn-w-sub-add-income")?.addEventListener("click", () => {
    openIncomeDrawer({
      accounts: data.accounts || [],
      incomeSources,
      state,
      onSaved: () => app.refreshAll(),
    });
  });

  slot.querySelector("#btn-w-toggle-incomes")?.addEventListener("click", () => {
    state.showAllWalletIncomes = !showAllIncomes;
    renderAccountsSubTab(slot, data, state.walletFilter, rootContainer, app);
  });

  slot.querySelectorAll("[data-edit-wallet-inc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const incId = Number(btn.dataset.editWalletInc);
      const inc = incomes.find((i) => Number(i.id) === incId);
      if (inc) {
        openIncomeDrawer({
          accounts: data.accounts || [],
          incomeSources,
          income: inc,
          state,
          onSaved: () => app.refreshAll(),
        });
      }
    });
  });

  slot.querySelectorAll("[data-del-wallet-inc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const incId = Number(btn.dataset.delWalletInc);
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
            await app.refreshAll();
            showToast("Pemasukan dipulihkan kembali.", { type: "success" });
          },
        });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  // Kartu rekening interaktif -> Buka Drawer Mutasi Rekening
  slot.querySelectorAll(".wallet-card-interactive[data-account-card]").forEach((card) => {
    const accId = Number(card.dataset.accountCard);
    card.addEventListener("click", (ev) => {
      if (ev.target.closest("button")) return;
      openMutasiForAccount(accId);
    });
    card.addEventListener("keydown", (ev) => {
      if (ev.target.closest("button")) return;
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openMutasiForAccount(accId);
      }
    });
  });

  slot.querySelector("#btn-run-automation")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const res = await api.runAccountAutomation({ as_of_date: state.asOfDate });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
      btn.disabled = false;
    }
  });

  slot.querySelectorAll("[data-auto-acc]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const acc = (data.accounts || []).find((a) => a.id === Number(btn.dataset.autoAcc));
      if (acc) openAccountAutomationDrawer(acc, { onSaved: () => app.refreshAll() });
    });
  });

  slot.querySelectorAll("[data-edit-autolog]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const log = automationLogs.find((l) => l.id === Number(btn.dataset.editAutolog));
      if (log) openEditAutomationLogDrawer(log, { onSaved: () => app.refreshAll() });
    });
  });

  slot.querySelectorAll("[data-del-autolog]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delAutolog);
      const ok = await confirmDialog({
        title: "Hapus catatan bunga/admin otomatis ini?",
        message: "Saldo rekening dikembalikan otomatis dan tanggal tersebut ditandai skip agar tidak dibuat ulang.",
        okLabel: "Hapus & Skip",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteAutomationLog(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  slot.querySelectorAll("[data-edit-acc]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const acc = (data.accounts || []).find((a) => a.id === Number(btn.dataset.editAcc));
      if (acc) openAccountEditor(acc, { state, onSaved: () => app.refreshAll() });
    });
  });

  slot.querySelectorAll("[data-del-acc]").forEach((btn) => {
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const acc = (data.accounts || []).find((a) => a.id === Number(btn.dataset.delAcc));
      if (!acc) return;
      const ok = await confirmDialog({
        title: `Hapus akun "${acc.name}"?`,
        message: acc.can_delete
          ? "Akun ini belum dipakai di transaksi apa pun dan akan dihapus permanen."
          : `Akun ini masih memiliki ${acc.reference_count} catatan terkait. Nonaktifkan saja lewat tombol Edit bila tidak dipakai lagi.`,
        okLabel: "Hapus Akun",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteAccount(acc.id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function openAccountAutomationDrawer(acc, { onSaved }) {
  const todayIso = getLocalTodayIso();
  openDrawer({
    title: `Aturan Bunga & Admin: ${acc.name}`,
    html: `
      <div style="margin-bottom:14px;">
        <div class="metric-label" style="margin-bottom:6px;">Preset Cepat (Bisa Diedit Bebas)</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <button type="button" class="btn btn-subtle btn-xs" data-preset="digital_daily">Bank Digital Bunga Harian</button>
          <button type="button" class="btn btn-subtle btn-xs" data-preset="bank_admin">Bank Konvensional Admin Bulanan</button>
          <button type="button" class="btn btn-danger-soft btn-xs" data-preset="off">Matikan Semua</button>
        </div>
      </div>
      <form id="acc-auto-form">
        <div class="form-grid">
          <div class="field field-full">
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
              <input type="checkbox" name="interest_enabled" id="auto-int-enabled" ${acc.interest_enabled ? "checked" : ""} />
              <span>Aktifkan Bunga Rekening Otomatis</span>
            </label>
          </div>
          <div class="field">
            <label for="auto-rate">Suku Bunga (% p.a.)</label>
            <input id="auto-rate" name="interest_rate_pa" type="number" step="0.01" min="0" max="100" class="input num" value="${escapeHtml(String(acc.interest_rate_pa ?? 0))}" />
          </div>
          <div class="field">
            <label for="auto-freq">Frekuensi Pencairan</label>
            <select id="auto-freq" name="interest_frequency" class="select">
              <option value="daily" ${acc.interest_frequency === "daily" ? "selected" : ""}>Harian (Compounding)</option>
              <option value="monthly" ${acc.interest_frequency === "monthly" ? "selected" : ""}>Bulanan</option>
            </select>
          </div>
          <div class="field">
            <label for="auto-int-day">Tanggal Bunga Bulanan (1-31)</label>
            <input id="auto-int-day" name="interest_day" type="number" min="1" max="31" class="input num" value="${escapeHtml(String(acc.interest_day ?? 1))}" />
          </div>
          <div class="field">
            <label for="auto-day-count">Basis Hari Tahunan</label>
            <input id="auto-day-count" name="interest_day_count" type="number" min="360" max="366" class="input num" value="${escapeHtml(String(acc.interest_day_count ?? 365))}" />
          </div>
          <div class="field">
            <label for="auto-rounding">Pembulatan Bunga</label>
            <select id="auto-rounding" name="interest_rounding" class="select">
              <option value="floor_rupiah" ${acc.interest_rounding === "floor_rupiah" ? "selected" : ""}>Bulatkan ke bawah (Rp penuh)</option>
              <option value="two_decimals" ${acc.interest_rounding === "two_decimals" ? "selected" : ""}>Presisi 2 desimal (Rp0,01)</option>
            </select>
          </div>
          <div class="field">
            <label for="auto-start-date">Mulai Berlaku (WIB)</label>
            <input id="auto-start-date" name="interest_start_date" type="date" class="input" value="${escapeHtml(acc.interest_start_date || todayIso)}" />
          </div>
          <div class="field">
            <label for="auto-tax-mode">Aturan Pajak Bunga</label>
            <select id="auto-tax-mode" name="interest_tax_mode" class="select">
              <option value="auto_id_7_5m" ${acc.interest_tax_mode === "auto_id_7_5m" ? "selected" : ""}>Otomatis RI (20% jika saldo > Rp7,5jt)</option>
              <option value="custom_rate" ${acc.interest_tax_mode === "custom_rate" ? "selected" : ""}>Tarif Pajak Custom (%)</option>
              <option value="none" ${acc.interest_tax_mode === "none" ? "selected" : ""}>Bebas Pajak (0%)</option>
            </select>
          </div>
          <div class="field">
            <label for="auto-tax-rate">Tarif Pajak Custom (%)</label>
            <input id="auto-tax-rate" name="interest_tax_rate" type="number" step="0.01" min="0" max="100" class="input num" value="${escapeHtml(String(acc.interest_tax_rate ?? 0))}" />
          </div>
          <div class="field field-full" style="border-top:1px solid var(--border);padding-top:12px;margin-top:4px;">
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
              <input type="checkbox" name="admin_fee_enabled" id="auto-fee-enabled" ${acc.admin_fee_enabled ? "checked" : ""} />
              <span>Aktifkan Biaya Admin Bulanan Otomatis</span>
            </label>
          </div>
          <div class="field">
            <label for="auto-fee-amt">Biaya Admin Bulanan (Rp)</label>
            <input id="auto-fee-amt" name="monthly_admin_fee" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(acc.monthly_admin_fee || 0))}" />
          </div>
          <div class="field">
            <label for="auto-fee-day">Tanggal Potong Admin (1-31)</label>
            <input id="auto-fee-day" name="admin_fee_day" type="number" min="1" max="31" class="input num" value="${escapeHtml(String(acc.admin_fee_day ?? 1))}" />
          </div>
          <div class="field field-full">
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
              <input type="checkbox" name="admin_fee_affects_budget" id="auto-fee-budget" ${acc.admin_fee_affects_budget ? "checked" : ""} />
              <span>Kurangi sisa budget harian saat biaya admin dipotong (default nonaktif)</span>
            </label>
          </div>
        </div>
        <div class="form-actions" style="margin-top:14px;">
          <button type="submit" class="btn btn-primary btn-sm">Simpan Aturan Rekening</button>
          <button type="button" class="btn btn-subtle btn-sm" id="auto-cancel-btn">Batal</button>
        </div>
      </form>
    `,
    onMount: (panel) => {
      const form = panel.querySelector("#acc-auto-form");
      const applyPreset = (preset) => {
        if (preset === "digital_daily") {
          form.querySelector("#auto-int-enabled").checked = true;
          form.querySelector("#auto-rate").value = "3.5";
          form.querySelector("#auto-freq").value = "daily";
          form.querySelector("#auto-day-count").value = "365";
          form.querySelector("#auto-rounding").value = "floor_rupiah";
          form.querySelector("#auto-tax-mode").value = "auto_id_7_5m";
          form.querySelector("#auto-fee-enabled").checked = false;
          if (!form.querySelector("#auto-start-date").value) {
            form.querySelector("#auto-start-date").value = todayIso;
          }
        } else if (preset === "bank_admin") {
          form.querySelector("#auto-int-enabled").checked = false;
          form.querySelector("#auto-fee-enabled").checked = true;
          form.querySelector("#auto-fee-amt").value = "15.000";
          form.querySelector("#auto-fee-day").value = "1";
          form.querySelector("#auto-fee-budget").checked = false;
        } else if (preset === "off") {
          form.querySelector("#auto-int-enabled").checked = false;
          form.querySelector("#auto-fee-enabled").checked = false;
        }
      };

      panel.querySelectorAll("[data-preset]").forEach((btn) => {
        btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
      });
      panel.querySelector("#auto-cancel-btn")?.addEventListener("click", closeDrawer);

      form?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        const btn = form.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.updateAccountAutomation(acc.id, {
            interest_enabled: form.querySelector("#auto-int-enabled").checked,
            interest_rate_pa: Number(fd.get("interest_rate_pa") || 0),
            interest_frequency: String(fd.get("interest_frequency") || "daily"),
            interest_day: Number(fd.get("interest_day") || 1),
            interest_day_count: Number(fd.get("interest_day_count") || 365),
            interest_rounding: String(fd.get("interest_rounding") || "floor_rupiah"),
            interest_start_date: String(fd.get("interest_start_date") || "") || null,
            interest_tax_mode: String(fd.get("interest_tax_mode") || "auto_id_7_5m"),
            interest_tax_rate: Number(fd.get("interest_tax_rate") || 0),
            admin_fee_enabled: form.querySelector("#auto-fee-enabled").checked,
            monthly_admin_fee: parseNominal(fd.get("monthly_admin_fee") || "0"),
            admin_fee_day: Number(fd.get("admin_fee_day") || 1),
            admin_fee_affects_budget: form.querySelector("#auto-fee-budget").checked,
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (onSaved) await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    },
  });
}

function openEditAutomationLogDrawer(log, { onSaved }) {
  const initialGross = log.rule_type === "admin_fee" ? Math.abs(Number(log.gross_amount || 0)) : Number(log.gross_amount || 0);
  openDrawer({
    title: `Edit ${log.rule_type_label || "Entri Otomatis"}`,
    html: `
      <form id="edit-auto-log-form">
        <div class="form-grid">
          <div class="field field-full">
            <div class="text-muted" style="font-size:0.82rem;">
              ${escapeHtml(log.account_name || "-")} | Tanggal ${escapeHtml(log.date_label)}
            </div>
          </div>
          <div class="field">
            <label for="eal-amt">Nominal Kotor (Rp)</label>
            <input id="eal-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(initialGross))}" required />
          </div>
          <div class="field">
            <label for="eal-tax">Pajak (Rp)</label>
            <input id="eal-tax" name="tax_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(log.tax_amount || 0))}" />
          </div>
          <div class="field field-full">
            <label for="eal-notes">Catatan</label>
            <input id="eal-notes" name="notes" type="text" class="input" value="${escapeHtml(log.notes || "")}" />
          </div>
        </div>
        <div class="form-actions" style="margin-top:14px;">
          <button type="submit" class="btn btn-primary btn-sm">Simpan Perubahan</button>
          <button type="button" class="btn btn-subtle btn-sm" id="eal-cancel-btn">Batal</button>
        </div>
      </form>
    `,
    onMount: (panel) => {
      panel.querySelector("#eal-cancel-btn")?.addEventListener("click", closeDrawer);
      panel.querySelector("#edit-auto-log-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.updateAutomationLog(log.id, {
            amount: String(fd.get("amount") || "0"),
            tax_amount: String(fd.get("tax_amount") || "0"),
            notes: String(fd.get("notes") || ""),
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (onSaved) await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    },
  });
}

function renderReconcileSubTab(slot, data, activeAccounts, app) {
  const { state } = app;
  const preselectId = state.reconcileAccountId || activeAccounts[0]?.id || "";
  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Cocokkan Saldo Asli</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Masukkan saldo asli di aplikasi bank atau dompetmu agar selisih otomatis tercatat dan saldo kembali pas.
        </p>
        ${
          activeAccounts.length === 0
            ? '<div class="callout">Tambahkan minimal satu akun aktif dulu untuk mencocokkan saldo.</div>'
            : `
          <form id="wallet-recon-form">
            <div class="form-grid">
              <div class="field field-full">
                <label for="rec-acc">Pilih Akun</label>
                <select id="rec-acc" name="account_id" class="select">
                  ${activeAccounts
                    .map(
                      (a) =>
                        `<option value="${a.id}" ${Number(preselectId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (Catatan: ${escapeHtml(a.current_balance_formatted)})</option>`
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label for="rec-date">Tanggal</label>
                <input id="rec-date" name="reconciliation_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="rec-actual">Saldo Asli Sekarang (Rp)</label>
                <input id="rec-actual" name="actual_balance" type="text" class="input num" placeholder="Contoh: 1.250.000,50" inputmode="decimal" data-nominal data-allow-negative="true" required />
              </div>
              <div class="field field-full">
                <label for="rec-notes">Catatan (Opsional)</label>
                <input id="rec-notes" name="notes" type="text" class="input" placeholder="Contoh: Cek saldo akhir minggu" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Simpan Pencocokan</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <h3 style="margin-bottom:10px;">Riwayat Cocokkan Saldo</h3>
        ${
          data.reconciliations.length
            ? `<div class="list-stack">
                ${data.reconciliations
                  .map(
                    (rec) => `
                  <div class="list-row" style="padding:10px 12px;gap:10px;flex-wrap:wrap;" data-recon-row="${rec.id}">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(rec.account_name)}</div>
                      <div class="list-row-sub">
                        ${escapeHtml(rec.date_label)} | Catatan ${escapeHtml(rec.system_balance_formatted)} -> Asli ${escapeHtml(rec.actual_balance_formatted)}
                        ${rec.notes ? ` | ${escapeHtml(rec.notes)}` : ""}
                      </div>
                    </div>
                    <div style="display:flex;align-items:center;gap:8px;">
                      <span class="tx-amount ${rec.discrepancy_amount < 0 ? "text-neg" : rec.discrepancy_amount > 0 ? "text-pos" : ""}">
                        ${escapeHtml(rec.discrepancy_formatted)}
                      </span>
                      <button type="button" class="btn btn-danger-soft btn-xs" data-del-recon="${rec.id}">Hapus</button>
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada riwayat pencocokan saldo.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelectorAll("[data-del-recon]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.delRecon);
      const ok = await confirmDialog({
        title: "Hapus entri cocokkan saldo ini?",
        message: "Saldo rekening akan dihitung ulang secara bersih tanpa merusak transaksi asli.",
        okLabel: "Hapus & Hitung Ulang",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteReconciliation(id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  slot.querySelector("#wallet-recon-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createReconciliation({
        account_id: Number(fd.get("account_id")),
        reconciliation_date: String(fd.get("reconciliation_date") || ""),
        actual_balance: String(fd.get("actual_balance") || "0"),
        notes: String(fd.get("notes") || ""),
      });
      showToast(res.message, { type: "success" });
      state.reconcileAccountId = null;
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}
