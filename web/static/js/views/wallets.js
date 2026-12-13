/* Menu 4: Dompet, Saldo Rekening, Pos Terkunci, Buku Utang & Piutang, dan Riwayat Split Bill */

import { api } from "../api.js";
import { openAccountEditor } from "../components/editors.js";
import {
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  getLocalTodayIso,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

function copyTextFallback(text) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  return ok;
}

export async function renderWalletsView(container, app) {
  const { state } = app;
  const [data, pocketsRes, reimbRes, splitRes] = await Promise.all([
    api.getWallets({
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
    }),
    api.listLockedPockets(),
    api.listReimbursements(),
    api.listSplitBills(),
  ]);

  const ledger = data.ledger_summary;
  const pockets = pocketsRes.items || [];
  const reimbItems = reimbRes.items || [];
  const reimbSum = reimbRes.summary || {};
  const splitBills = splitRes.items || [];

  const subTab = state.walletSubTab || "accounts";
  state.walletSubTab = subTab;
  const walletFilter = state.walletFilter || "all";
  state.walletFilter = walletFilter;

  const activeAccounts = data.accounts.filter((a) => a.is_active);
  const incomeSources = state.meta?.income_sources || ["Gaji Bulanan", "Lainnya"];
  const pocketTypes = state.meta?.locked_pocket_types || [
    { value: "savings_buffer", label: "Tabungan / Buffer" },
    { value: "routine_obligation", label: "Kewajiban Rutin" },
    { value: "other", label: "Lainnya" },
  ];

  const openDebtCount = Number(reimbSum.open_count || 0);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Dompet & Rekening</h1>
        <p class="page-header-sub">Saldo m-Banking asli tetap utuh. Kelola Pos Terkunci, Buku Utang & Piutang, Split Bill, pemasukan, dan transfer.</p>
      </div>
      <div class="wallet-quick-actions">
        <button type="button" class="btn btn-subtle btn-sm" id="btn-w-open-split">Split Bill</button>
        <button type="button" class="btn btn-subtle btn-sm" id="btn-w-open-debt">+ Catat Utang/Piutang</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-add-account">+ Tambah Akun</button>
      </div>
    </div>

    <!-- 5 Kartu Ringkasan Interaktif (Ketuk untuk memfilter atau lompat ke Buku Utang/Piutang) -->
    <section class="wallet-kpi-grid" aria-label="Ringkasan saldo dompet">
      <button type="button" class="wallet-kpi-card ${subTab === "accounts" && walletFilter === "all" ? "is-selected" : ""}" data-wkpi="all">
        <span class="wallet-kpi-label">Total Saldo</span>
        <span class="wallet-kpi-val">${escapeHtml(ledger.total_net_worth_formatted)}</span>
        <span class="wallet-kpi-sub">${ledger.active_account_count} akun aktif sesuai catatan</span>
      </button>
      <button type="button" class="wallet-kpi-card ${subTab === "accounts" && walletFilter === "liquid" ? "is-selected" : ""}" data-wkpi="liquid">
        <span class="wallet-kpi-label">Dana Cair</span>
        <span class="wallet-kpi-val">${escapeHtml(ledger.liquid_balance_formatted)}</span>
        <span class="wallet-kpi-sub">Bebas pos terkunci: ${escapeHtml(ledger.free_liquid_balance_formatted || ledger.liquid_balance_formatted)}</span>
      </button>
      <button type="button" class="wallet-kpi-card ${subTab === "accounts" && walletFilter === "savings" ? "is-selected" : ""}" data-wkpi="savings">
        <span class="wallet-kpi-label">Tabungan</span>
        <span class="wallet-kpi-val">${escapeHtml(ledger.savings_balance_formatted)}</span>
        <span class="wallet-kpi-sub">Pos Buffer: ${escapeHtml(ledger.locked_savings_buffer_total_formatted || "Rp0")}</span>
      </button>
      <button type="button" class="wallet-kpi-card ${subTab === "accounts" && walletFilter === "reward" ? "is-selected" : ""}" data-wkpi="reward">
        <span class="wallet-kpi-label">Dompet Reward</span>
        <span class="wallet-kpi-val text-amber">${escapeHtml(ledger.reward_wallet_balance_formatted)}</span>
        <span class="wallet-kpi-sub">Dana hadiah terpisah dari harian</span>
      </button>
      <button type="button" class="wallet-kpi-card ${subTab === "debts" ? "is-selected" : ""}" data-wkpi="debts">
        <span class="wallet-kpi-label">Piutang & Utang Aktif</span>
        <span class="wallet-kpi-val ${(reimbSum.net_open_total || 0) < 0 ? "text-neg" : "text-pos"}">${escapeHtml(ledger.active_receivables_total_formatted || "Rp0")}</span>
        <span class="wallet-kpi-sub">Utang aktif: ${escapeHtml(ledger.active_payables_total_formatted || "Rp0")}</span>
      </button>
    </section>

    <section class="section-block wallet-buffer-callout">
      <div>
        <strong>Saldo Bank Tetap 100% Sesuai m-Banking:</strong>
        Pos Terkunci non-operasional (total <strong class="num">${escapeHtml(ledger.locked_pocket_total_formatted || "Rp0")}</strong>, termasuk Tabungan/Buffer <strong class="num">${escapeHtml(ledger.locked_savings_buffer_total_formatted || "Rp0")}</strong>) ditampilkan terpisah tanpa mengubah saldo rekening.
      </div>
      <div class="wallet-quick-actions">
        <button type="button" class="btn btn-subtle btn-xs" id="btn-w-qa-pockets">Atur Pos Terkunci</button>
        <button type="button" class="btn btn-subtle btn-xs" id="btn-w-qa-debts">Buku Utang/Piutang</button>
        <button type="button" class="btn btn-subtle btn-xs" id="btn-w-qa-splits">Riwayat Split Bill</button>
      </div>
    </section>

    <!-- Submenu Dompet -->
    <section class="section-block card">
      <div class="card-title-row" style="margin-bottom:14px;">
        <div class="tabs-bar" role="tablist" aria-label="Menu Dompet">
          <button type="button" class="tab-btn ${subTab === "accounts" ? "is-active" : ""}" data-wtab="accounts" id="tab-wallet-accounts">Dompet & Rekening (${data.accounts.length})</button>
          <button type="button" class="tab-btn ${subTab === "pockets" ? "is-active" : ""}" data-wtab="pockets" id="tab-wallet-pockets">Pos Terkunci (${pockets.length})</button>
          <button type="button" class="tab-btn ${subTab === "debts" ? "is-active" : ""}" data-wtab="debts" id="tab-wallet-debts">Buku Utang/Piutang${openDebtCount > 0 ? ` (${openDebtCount})` : ""}</button>
          <button type="button" class="tab-btn ${subTab === "split_bills" ? "is-active" : ""}" data-wtab="split_bills" id="tab-wallet-splits">Split Bill (${splitBills.length})</button>
          <button type="button" class="tab-btn ${subTab === "incomes" ? "is-active" : ""}" data-wtab="incomes" id="tab-wallet-incomes">Pemasukan</button>
          <button type="button" class="tab-btn ${subTab === "transfers" ? "is-active" : ""}" data-wtab="transfers" id="tab-wallet-transfers">Transfer</button>
          <button type="button" class="tab-btn ${subTab === "reconcile" ? "is-active" : ""}" data-wtab="reconcile" id="tab-wallet-reconcile">Cek Saldo</button>
        </div>
      </div>
      <div id="wallet-sub-slot"></div>
    </section>
  `;

  const openNewAcc = () => openAccountEditor(null, { state, onSaved: () => app.refreshAll() });
  container.querySelector("#btn-add-account")?.addEventListener("click", openNewAcc);
  container.querySelector("#btn-w-open-split")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "split_bill" });
  });
  container.querySelector("#btn-w-open-debt")?.addEventListener("click", () => {
    openDebtCreateDrawer({ state, accounts: activeAccounts, categories: state.meta?.categories || [], onSaved: () => app.refreshAll() });
  });
  container.querySelector("#btn-w-qa-pockets")?.addEventListener("click", () => {
    state.walletSubTab = "pockets";
    renderWalletsView(container, app);
  });
  container.querySelector("#btn-w-qa-debts")?.addEventListener("click", () => {
    state.walletSubTab = "debts";
    renderWalletsView(container, app);
  });
  container.querySelector("#btn-w-qa-splits")?.addEventListener("click", () => {
    state.walletSubTab = "split_bills";
    renderWalletsView(container, app);
  });

  container.querySelectorAll("[data-wkpi]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.wkpi;
      if (target === "debts") {
        state.walletSubTab = "debts";
      } else {
        state.walletSubTab = "accounts";
        state.walletFilter = target;
      }
      renderWalletsView(container, app);
    });
  });

  container.querySelectorAll("[data-wtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletSubTab = btn.dataset.wtab;
      renderWalletsView(container, app);
    });
  });

  const subSlot = container.querySelector("#wallet-sub-slot");
  if (subTab === "pockets") {
    renderPocketsSubTab(subSlot, pockets, activeAccounts, pocketTypes, app);
  } else if (subTab === "debts") {
    renderDebtsSubTab(subSlot, reimbItems, reimbSum, activeAccounts, state.meta?.categories || [], app);
  } else if (subTab === "split_bills") {
    renderSplitBillsSubTab(subSlot, splitBills, app);
  } else if (subTab === "incomes") {
    renderIncomesSubTab(subSlot, data, activeAccounts, incomeSources, app);
  } else if (subTab === "transfers") {
    renderTransfersSubTab(subSlot, data, activeAccounts, app);
  } else if (subTab === "reconcile") {
    renderReconcileSubTab(subSlot, data, activeAccounts, app);
  } else {
    renderAccountsSubTab(subSlot, data, pockets, walletFilter, container, app);
  }
}

function renderAccountsSubTab(slot, data, pockets, walletFilter, rootContainer, app) {
  const { state } = app;
  const matchesFilter = (acc) => {
    if (walletFilter === "liquid") return ["bank", "ewallet", "cash"].includes(acc.account_type);
    if (walletFilter === "savings") return acc.account_type === "savings";
    if (walletFilter === "reward") return acc.account_type === "reward_wallet";
    return true;
  };
  const filtered = data.accounts.filter(matchesFilter);
  const bufferByAccId = new Map();
  for (const p of pockets) {
    if (p.is_active && p.account_id) {
      bufferByAccId.set(p.account_id, (bufferByAccId.get(p.account_id) || 0) + Number(p.remaining_amount || 0));
    }
  }

  slot.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
      <div class="tabs-bar" role="group" aria-label="Filter jenis akun">
        <button type="button" class="tab-btn ${walletFilter === "all" ? "is-active" : ""}" data-af="all">Semua (${data.accounts.length})</button>
        <button type="button" class="tab-btn ${walletFilter === "liquid" ? "is-active" : ""}" data-af="liquid">Dana Cair</button>
        <button type="button" class="tab-btn ${walletFilter === "savings" ? "is-active" : ""}" data-af="savings">Tabungan</button>
        <button type="button" class="tab-btn ${walletFilter === "reward" ? "is-active" : ""}" data-af="reward">Reward</button>
      </div>
      <button type="button" class="btn btn-subtle btn-xs" id="btn-empty-add-acc">+ Tambah Akun</button>
    </div>
    ${
      filtered.length
        ? `<div class="grid-auto-wallets">
            ${filtered
              .map((acc) => {
                const lockedOnAcc = bufferByAccId.get(acc.id) || 0;
                return `
              <article class="wallet-card type-${escapeHtml(acc.account_type)} ${acc.is_active ? "" : "is-inactive"}" data-account-card="${acc.id}">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                  <div style="min-width:0;">
                    <h3 style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(acc.name)}</h3>
                    <span class="text-muted" style="font-size:0.75rem;">${escapeHtml(acc.account_type_label)}</span>
                  </div>
                  <span class="badge ${acc.is_active ? "badge-green" : "badge-neutral"}">${acc.is_active ? "Aktif" : "Nonaktif"}</span>
                </div>
                <div>
                  <div class="metric-label">Saldo Asli Rekening</div>
                  <div class="wallet-balance">${escapeHtml(acc.current_balance_formatted)}</div>
                  ${
                    lockedOnAcc > 0
                      ? `<div class="text-muted" style="font-size:0.74rem;margin-top:2px;">Ada Pos Terkunci: <strong class="num">${escapeHtml(formatRupiah(lockedOnAcc))}</strong></div>`
                      : ""
                  }
                  <div class="text-muted" style="font-size:0.74rem;margin-top:2px;">
                    Saldo awal ${escapeHtml(acc.initial_balance_formatted)}
                    ${acc.reference_count > 0 ? ` | ${acc.reference_count} catatan` : ""}
                  </div>
                </div>
                <div class="wallet-actions">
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
            <p>Ubah filter di atas atau tambahkan rekening / e-wallet baru.</p>
          </div>`
    }
  `;

  slot.querySelector("#btn-empty-add-acc")?.addEventListener("click", () => {
    openAccountEditor(null, { state, onSaved: () => app.refreshAll() });
  });

  slot.querySelectorAll("[data-af]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletFilter = btn.dataset.af;
      renderWalletsView(rootContainer, app);
    });
  });

  slot.querySelectorAll("[data-edit-acc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const acc = data.accounts.find((a) => a.id === Number(btn.dataset.editAcc));
      if (acc) openAccountEditor(acc, { state, onSaved: () => app.refreshAll() });
    });
  });

  slot.querySelectorAll("[data-del-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const acc = data.accounts.find((a) => a.id === Number(btn.dataset.delAcc));
      if (!acc) return;
      const ok = await confirmDialog({
        title: `Hapus akun "${acc.name}"?`,
        message:
          acc.reference_count > 0
            ? `Akun ini masih terhubung ke ${acc.reference_count} catatan. Nonaktifkan lewat Edit jika tidak ingin dipakai lagi.`
            : "Akun yang belum punya riwayat transaksi akan dihapus permanen.",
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

function openLockedPocketDrawer(pocket, { accounts, pocketTypes, onSaved }) {
  const isEdit = Boolean(pocket);
  openDrawer({
    title: isEdit ? `Edit Pos Terkunci: ${pocket.name}` : "Tambah Pos Terkunci",
    subtitle: "Pos non-operasional (Kos, Subscription, Gift, Tabungan/Buffer) terpisah dari jatah harian.",
    html: `
      <form id="drawer-pocket-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="pk-name">Nama Pos Terkunci</label>
            <input id="pk-name" name="name" type="text" class="input" value="${escapeHtml(pocket?.name || "")}" placeholder="Misal: Kos Bulanan, Dana Darurat, Kado Ulang Tahun" required />
          </div>
          <div class="field">
            <label for="pk-type">Tipe Pos</label>
            <select id="pk-type" name="pocket_type" class="select">
              ${pocketTypes
                .map(
                  (t) =>
                    `<option value="${escapeHtml(t.value)}" ${t.value === (pocket?.pocket_type || "savings_buffer") ? "selected" : ""}>${escapeHtml(t.label)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="pk-amount">Nominal Target / Terkunci (Rp)</label>
            <input id="pk-amount" name="allocated_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${pocket ? formatNominalInputValue(pocket.allocated_amount) : ""}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field field-full">
            <label for="pk-acc">Rekening Acuan (Opsional)</label>
            <select id="pk-acc" name="account_id" class="select">
              <option value="">(Tidak ditautkan ke rekening)</option>
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${a.id === pocket?.account_id ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
            <div class="form-hint">Tidak mengubah saldo m-Banking rekening acuan; hanya sebagai referensi lokasi dana.</div>
          </div>
          <div class="field field-full">
            <label for="pk-notes">Catatan (Opsional)</label>
            <input id="pk-notes" name="notes" type="text" class="input" value="${escapeHtml(pocket?.notes || "")}" placeholder="Contoh: Dibayar tiap tanggal 1" />
          </div>
          ${
            isEdit
              ? `<div class="field field-full">
                  <label class="checkbox-row">
                    <input type="checkbox" name="is_active" ${pocket.is_active ? "checked" : ""} />
                    <span>Pos Terkunci masih aktif</span>
                  </label>
                </div>`
              : ""
          }
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Simpan Pos Terkunci"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-pocket-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const amt = parseNominal(fd.get("allocated_amount"));
        if (amt === null || amt < 0) {
          showToast("Nominal Pos Terkunci tidak valid.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const payload = {
            name: String(fd.get("name") || "").trim(),
            pocket_type: String(fd.get("pocket_type") || "savings_buffer"),
            allocated_amount: amt,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            notes: String(fd.get("notes") || "").trim(),
            is_active: isEdit ? fd.get("is_active") === "on" : true,
          };
          const res = isEdit
            ? await api.updateLockedPocket(pocket.id, payload)
            : await api.createLockedPocket(payload);
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function renderPocketsSubTab(slot, pockets, activeAccounts, pocketTypes, app) {
  slot.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
      <div>
        <h3>Pos Terkunci Non-Operasional (${pockets.length})</h3>
        <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Transaksi yang mengambil dari Pos Terkunci memotong dompet dan sisa pos tanpa merusak jatah harian.</p>
      </div>
      <button type="button" class="btn btn-primary btn-sm" id="btn-add-pocket">+ Tambah Pos Terkunci</button>
    </div>
    ${
      pockets.length
        ? `<div class="pocket-grid">
            ${pockets
              .map(
                (p) => `
              <article class="pocket-card" data-pocket-card="${p.id}">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                  <div style="min-width:0;">
                    <div style="font-weight:800;font-size:0.94rem;">${escapeHtml(p.name)}</div>
                    <div class="text-muted" style="font-size:0.74rem;">${escapeHtml(p.pocket_type_label)}${p.account_name ? ` | ${escapeHtml(p.account_name)}` : ""}</div>
                  </div>
                  <span class="badge ${p.is_active ? "badge-teal" : "badge-neutral"}">${p.is_active ? "Aktif" : "Arsip"}</span>
                </div>
                <div class="compact-stat-box" style="padding:8px 10px;">
                  <div class="compact-stat-label">Sisa Dana Pos</div>
                  <div class="compact-stat-value">${escapeHtml(p.remaining_amount_formatted)}</div>
                  <div class="compact-stat-sub">Target ${escapeHtml(p.allocated_amount_formatted)} | Terpakai ${escapeHtml(p.spent_amount_formatted)}</div>
                </div>
                ${p.notes ? `<div class="text-muted" style="font-size:0.75rem;">${escapeHtml(p.notes)}</div>` : ""}
                <div class="row-actions">
                  <button type="button" class="btn btn-subtle btn-xs" data-edit-pocket="${p.id}">Edit</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-del-pocket="${p.id}">Hapus</button>
                </div>
              </article>
            `
              )
              .join("")}
          </div>`
        : `<div class="empty-state">
            <h3>Belum ada Pos Terkunci</h3>
            <p>Buat pos untuk Kos, Subscription, Gift, Tabungan, atau Buffer agar terpisah dari uang jajan harian.</p>
          </div>`
    }
  `;

  slot.querySelector("#btn-add-pocket")?.addEventListener("click", () => {
    openLockedPocketDrawer(null, { accounts: activeAccounts, pocketTypes, onSaved: () => app.refreshAll() });
  });
  slot.querySelectorAll("[data-edit-pocket]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = pockets.find((x) => x.id === Number(btn.dataset.editPocket));
      if (p) openLockedPocketDrawer(p, { accounts: activeAccounts, pocketTypes, onSaved: () => app.refreshAll() });
    });
  });
  slot.querySelectorAll("[data-del-pocket]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const p = pockets.find((x) => x.id === Number(btn.dataset.delPocket));
      if (!p) return;
      const ok = await confirmDialog({
        title: `Hapus Pos "${p.name}"?`,
        message: "Saldo bank asli tidak berubah. Transaksi lama tetap tersimpan.",
        okLabel: "Hapus Pos",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteLockedPocket(p.id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function openDebtCreateDrawer({ state, accounts, categories, onSaved }) {
  const todayIso = state.asOfDate || getLocalTodayIso();
  openDrawer({
    title: "Catat Utang / Piutang",
    subtitle: "Kelola pinjaman teman, reimburse kantor, atau kewajiban pribadi di satu buku.",
    html: `
      <form id="w-debt-create-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="wd-dir">Jenis Catatan</label>
            <select id="wd-dir" name="direction" class="select">
              <option value="receivable">Piutang (Orang Lain / Kantor Berutang ke Saya)</option>
              <option value="payable">Utang (Saya Berutang ke Orang Lain / Pihak Lain)</option>
            </select>
          </div>
          <div class="field">
            <label for="wd-cp">Nama Orang / Pihak</label>
            <input id="wd-cp" name="counterparty" type="text" class="input" placeholder="Misal: Andi atau Kantor" required />
          </div>
          <div class="field">
            <label for="wd-dcat">Kategori (Opsional)</label>
            <input id="wd-dcat" name="debt_category" type="text" class="input" placeholder="Pinjaman, Reimburse, Split Bill" />
          </div>
          <div class="field">
            <label for="wd-date">Tanggal Transaksi</label>
            <input id="wd-date" name="transaction_date" type="date" class="input" value="${escapeHtml(todayIso)}" required />
          </div>
          <div class="field">
            <label for="wd-due">Jatuh Tempo (Opsional)</label>
            <input id="wd-due" name="due_date" type="date" class="input" />
          </div>
          <div class="field">
            <label for="wd-total">Nominal Total (Rp)</label>
            <input id="wd-total" name="total_amount" type="text" class="input num" inputmode="decimal" data-nominal placeholder="Contoh: 250.000" required />
          </div>
          <div class="field">
            <label for="wd-personal">Porsi Pribadi (Rp, 0 = murni pinjaman)</label>
            <input id="wd-personal" name="personal_share" type="text" class="input num" inputmode="decimal" data-nominal value="0" />
          </div>
          <div class="field" id="wd-acc-wrap">
            <label for="wd-acc">Dompet Sumber (jika mengeluarkan kas)</label>
            <select id="wd-acc" name="account_id" class="select">
              <option value="">Tidak memotong saldo dompet</option>
              ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="wd-cat">Kategori Anggaran (jika ada porsi pribadi)</label>
            <select id="wd-cat" name="category_id" class="select">
              ${categories.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="wd-desc">Catatan</label>
            <input id="wd-desc" name="description" type="text" class="input" placeholder="Contoh: Pinjam tunai makan atau reimburse tiket" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Catatan</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const dirSel = bodyEl.querySelector("#wd-dir");
      const accWrap = bodyEl.querySelector("#wd-acc-wrap");
      dirSel?.addEventListener("change", () => {
        if (accWrap) accWrap.hidden = dirSel.value === "payable";
      });
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      bodyEl.querySelector("#w-debt-create-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const total = parseNominal(fd.get("total_amount")) ?? 0;
        const personal = parseNominal(fd.get("personal_share")) ?? 0;
        if (total <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const dir = String(fd.get("direction") || "receivable");
          const reimb = dir === "payable" && personal >= total ? total : Math.max(0, total - personal);
          const res = await api.createReimbursement({
            direction: dir,
            transaction_date: String(fd.get("transaction_date") || todayIso),
            due_date: String(fd.get("due_date") || "").trim() || null,
            counterparty: String(fd.get("counterparty") || "").trim(),
            debt_category: String(fd.get("debt_category") || "").trim(),
            description: String(fd.get("description") || "").trim(),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            total_amount: total,
            personal_share: personal,
            reimbursable_amount: reimb,
            split_count: 1,
            account_id: dir === "receivable" && fd.get("account_id") ? Number(fd.get("account_id")) : null,
          });
          showToast(res.message, { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved();
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

function renderDebtsSubTab(slot, items, summary, accounts, categories, app) {
  const { state } = app;
  const dirFilter = state.debtDirection || "all";
  const statusFilter = state.debtStatus || "open";

  const filtered = items.filter((r) => {
    if (dirFilter !== "all" && r.direction !== dirFilter) return false;
    if (statusFilter === "open") return r.status === "open" || r.status === "partial";
    if (statusFilter === "settled") return r.status === "settled";
    return true;
  });

  slot.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
      <div>
        <h3>Buku Utang & Piutang</h3>
        <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">
          Piutang aktif <strong class="num text-pos">${escapeHtml(summary.receivable_open_formatted || "Rp0")}</strong> |
          Utang aktif <strong class="num text-neg">${escapeHtml(summary.payable_open_formatted || "Rp0")}</strong>.
          Pelunasan memperbarui saldo dompet tanpa merusak pemasukan gaji maupun budget harian.
        </p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn btn-subtle btn-sm" id="btn-debt-split">Split Bill Baru</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-debt-add">+ Catat Utang/Piutang</button>
      </div>
    </div>

    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
      <div class="tabs-bar" role="group" aria-label="Filter arah utang piutang">
        <button type="button" class="tab-btn ${dirFilter === "all" ? "is-active" : ""}" data-ddir="all">Semua</button>
        <button type="button" class="tab-btn ${dirFilter === "receivable" ? "is-active" : ""}" data-ddir="receivable">Piutang (${summary.receivable_open_count || 0})</button>
        <button type="button" class="tab-btn ${dirFilter === "payable" ? "is-active" : ""}" data-ddir="payable">Utang (${summary.payable_open_count || 0})</button>
      </div>
      <div class="tabs-bar" role="group" aria-label="Filter status lunas">
        <button type="button" class="tab-btn ${statusFilter === "open" ? "is-active" : ""}" data-dst="open">Aktif (${summary.open_count || 0})</button>
        <button type="button" class="tab-btn ${statusFilter === "settled" ? "is-active" : ""}" data-dst="settled">Lunas (${summary.settled_count || 0})</button>
        <button type="button" class="tab-btn ${statusFilter === "all" ? "is-active" : ""}" data-dst="all">Riwayat (${summary.total_count || 0})</button>
      </div>
    </div>

    ${
      filtered.length
        ? `<div class="list-stack">
            ${filtered
              .map((r) => {
                const isRec = r.direction === "receivable";
                const isDone = r.status === "settled";
                const isPartial = r.status === "partial";
                const payments = Array.isArray(r.payments) ? r.payments : [];
                return `
                  <article class="talangan-row" data-debt-card="${r.id}">
                    <div class="talangan-row-top">
                      <div style="min-width:0;flex:1;">
                        <div class="list-row-title">
                          <span>${escapeHtml(r.counterparty)}</span>
                          <span class="badge ${isRec ? "badge-teal" : "badge-amber"}">${isRec ? "Piutang" : "Utang"}</span>
                          <span class="badge ${isDone ? "badge-green" : isPartial ? "badge-neutral" : "badge-yellow"}">${escapeHtml(r.status_label)}</span>
                          ${r.split_bill_id ? '<span class="badge badge-neutral">Split Bill</span>' : ""}
                        </div>
                        <div class="list-row-sub" style="margin-top:4px;">
                          ${escapeHtml(r.date_label)}${r.description ? ` | ${escapeHtml(r.description)}` : ""}
                          ${r.debt_category ? ` | ${escapeHtml(r.debt_category)}` : ""}
                          ${r.due_date_label ? ` | Jatuh tempo: ${escapeHtml(r.due_date_label)}` : ""}
                        </div>
                        <div class="list-row-sub">
                          Nominal awal: <strong class="num">${escapeHtml(r.reimbursable_amount_formatted)}</strong> |
                          Sudah dibayar: <strong class="num">${escapeHtml(r.paid_amount_formatted || "Rp0")}</strong>
                          ${r.account_name && r.account_name !== "Tanpa Akun" ? ` | Sumber: ${escapeHtml(r.account_name)}` : ""}
                        </div>
                        ${
                          payments.length
                            ? `<div class="debt-payment-history">
                                <strong>Riwayat Pelunasan:</strong>
                                ${payments
                                  .map(
                                    (p) =>
                                      `<div>${escapeHtml(p.date_label)} | <strong class="num">${escapeHtml(p.amount_formatted)}</strong> (${escapeHtml(p.account_name || "-")})${p.notes ? ` - ${escapeHtml(p.notes)}` : ""}</div>`
                                  )
                                  .join("")}
                              </div>`
                            : ""
                        }
                      </div>
                      <div style="text-align:right;flex-shrink:0;">
                        <div class="metric-label">${isDone ? "Lunas" : isRec ? "Sisa Piutang" : "Sisa Utang"}</div>
                        <div class="tx-amount ${isRec ? "text-pos" : "text-neg"}">${escapeHtml(isDone ? r.reimbursable_amount_formatted : (r.remaining_amount_formatted || r.reimbursable_amount_formatted))}</div>
                      </div>
                    </div>
                    <div class="talangan-row-bottom">
                      ${
                        !isDone
                          ? accounts.length > 0
                            ? `<div class="settle-inline">
                                <button type="button" class="btn btn-primary btn-xs" data-debt-pay="${r.id}">
                                  ${isRec ? "Terima Pelunasan" : "Bayar Utang"}
                                </button>
                              </div>`
                            : `<span class="text-muted" style="font-size:0.76rem;">Tambah rekening dulu untuk melunasi.</span>`
                          : `<button type="button" class="btn btn-subtle btn-xs" data-debt-unsettle="${r.id}">Batalkan Lunas</button>`
                      }
                      <button type="button" class="btn btn-danger-soft btn-xs" data-debt-del="${r.id}">Hapus</button>
                    </div>
                  </article>
                `;
              })
              .join("")}
          </div>`
        : `<div class="empty-state">
            <h3>Tidak ada catatan di filter ini</h3>
            <p>Ubah filter atau catat utang/piutang baru secara manual maupun lewat Split Bill.</p>
          </div>`
    }
  `;

  slot.querySelector("#btn-debt-add")?.addEventListener("click", () => {
    openDebtCreateDrawer({ state, accounts, categories, onSaved: () => app.refreshAll() });
  });
  slot.querySelector("#btn-debt-split")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "split_bill" });
  });

  slot.querySelectorAll("[data-ddir]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.debtDirection = btn.dataset.ddir;
      renderDebtsSubTab(slot, items, summary, accounts, categories, app);
    });
  });
  slot.querySelectorAll("[data-dst]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.debtStatus = btn.dataset.dst;
      renderDebtsSubTab(slot, items, summary, accounts, categories, app);
    });
  });

  slot.querySelectorAll("[data-debt-pay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.debtPay);
      const item = items.find((x) => x.id === id);
      if (!item) return;
      const isRec = item.direction === "receivable";
      const remNum = item.remaining_amount ?? item.reimbursable_amount;
      openDrawer({
        title: isRec ? `Terima Pelunasan: ${item.counterparty}` : `Bayar Utang: ${item.counterparty}`,
        subtitle: `Sisa tagihan: ${item.remaining_amount_formatted || item.reimbursable_amount_formatted}. Bisa lunas penuh atau cicilan sebagian.`,
        html: `
          <form id="w-debt-pay-form">
            <div class="form-grid">
              <div class="field field-full">
                <label for="wdp-acc">${isRec ? "Masuk ke Dompet / Rekening" : "Bayar dari Dompet / Rekening"}</label>
                <select id="wdp-acc" name="account_id" class="select" required>
                  ${accounts
                    .map(
                      (a) =>
                        `<option value="${a.id}" ${a.id === item.account_id ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label for="wdp-amt">Nominal Bayar (Rp)</label>
                <input id="wdp-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${formatNominalInputValue(remNum)}" required />
              </div>
              <div class="field">
                <label for="wdp-date">Tanggal</label>
                <input id="wdp-date" name="payment_date" type="date" class="input" value="${escapeHtml(state.asOfDate || getLocalTodayIso())}" required />
              </div>
              <div class="field field-full">
                <label for="wdp-notes">Catatan (Opsional)</label>
                <input id="wdp-notes" name="notes" type="text" class="input" placeholder="Contoh: Transfer BCA tahap 1 atau Lunas" />
              </div>
            </div>
            <div class="form-actions">
              <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
              <button type="submit" class="btn btn-primary">${isRec ? "Simpan Penerimaan" : "Simpan Pembayaran"}</button>
            </div>
          </form>
        `,
        onMount(bodyEl) {
          bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
          bodyEl.querySelector("#w-debt-pay-form")?.addEventListener("submit", async (ev) => {
            ev.preventDefault();
            const fd = new FormData(ev.currentTarget);
            const submitBtn = ev.currentTarget.querySelector('button[type="submit"]');
            const payAmt = parseNominal(fd.get("amount"));
            if (!payAmt || payAmt <= 0) {
              showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
              return;
            }
            submitBtn.disabled = true;
            try {
              const res = await api.addReimbursementPayment(id, {
                account_id: Number(fd.get("account_id")),
                amount: payAmt,
                payment_date: String(fd.get("payment_date") || ""),
                notes: String(fd.get("notes") || "").trim(),
              });
              showToast(res.message, { type: "success" });
              closeDrawer();
              await app.refreshAll();
            } catch (err) {
              showToast(err.message, { type: "error" });
            } finally {
              submitBtn.disabled = false;
            }
          });
        },
      });
    });
  });

  slot.querySelectorAll("[data-debt-unsettle]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const res = await api.unsettleReimbursement(Number(btn.dataset.debtUnsettle));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  slot.querySelectorAll("[data-debt-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Hapus catatan utang/piutang ini?",
        message: "Saldo dompet dan porsi budget akan disesuaikan otomatis.",
        okLabel: "Hapus",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteReimbursement(Number(btn.dataset.debtDel));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderSplitBillsSubTab(slot, splitBills, app) {
  slot.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
      <div>
        <h3>Riwayat Split Bill Ala GoPay (${splitBills.length})</h3>
        <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">Setiap Split Bill mencatat porsi pribadi ke budget dan membuat piutang/utang otomatis per orang.</p>
      </div>
      <button type="button" class="btn btn-primary btn-sm" id="btn-sb-new">+ Buat Split Bill</button>
    </div>
    ${
      splitBills.length
        ? `<div class="list-stack">
            ${splitBills
              .map(
                (sb) => `
              <article class="talangan-row" data-sb-card="${sb.id}">
                <div class="talangan-row-top">
                  <div style="min-width:0;flex:1;">
                    <div class="list-row-title">
                      <span>${escapeHtml(sb.merchant)}</span>
                      <span class="badge ${sb.payer_type === "self" ? "badge-teal" : "badge-amber"}">Dibayar: ${escapeHtml(sb.payer_name)}</span>
                    </div>
                    <div class="list-row-sub" style="margin-top:4px;">
                      ${escapeHtml(sb.date_label)} | ${escapeHtml(sb.category_name)} | ${sb.items?.length || 0} item
                    </div>
                    <div class="sb-participants-bar" style="margin-top:6px;">
                      ${(sb.shares || [])
                        .map(
                          (s) =>
                            `<span class="sb-person-chip">${escapeHtml(s.participant)}: <strong class="num">${escapeHtml(formatRupiah(s.total))}</strong></span>`
                        )
                        .join("")}
                    </div>
                  </div>
                  <div style="text-align:right;flex-shrink:0;">
                    <div class="metric-label">Total Struk</div>
                    <div class="tx-amount">${escapeHtml(sb.grand_total_formatted)}</div>
                    <div class="text-muted" style="font-size:0.73rem;">Porsi Saya: <strong class="num">${escapeHtml(sb.personal_share_formatted)}</strong></div>
                  </div>
                </div>
                <div class="talangan-row-bottom">
                  <button type="button" class="btn btn-subtle btn-xs" data-sb-copy="${sb.id}">Salin Ringkasan Tagihan</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-sb-del="${sb.id}">Hapus</button>
                </div>
              </article>
            `
              )
              .join("")}
          </div>`
        : `<div class="empty-state">
            <h3>Belum ada riwayat Split Bill</h3>
            <p>Ketuk <b>+ Buat Split Bill</b> untuk scan struk dan membagi tagihan per item bersama teman.</p>
          </div>`
    }
  `;

  slot.querySelector("#btn-sb-new")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "split_bill" });
  });

  slot.querySelectorAll("[data-sb-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sb = splitBills.find((x) => x.id === Number(btn.dataset.sbCopy));
      const text = sb?.share_text || "";
      if (!text) return;
      let copied = false;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
          copied = true;
        }
      } catch (_err) {
        copied = false;
      }
      if (!copied) {
        try {
          copied = copyTextFallback(text);
        } catch (_err2) {
          copied = false;
        }
      }
      showToast(copied ? "Ringkasan tagihan disalin ke clipboard." : "Gagal menyalin.", {
        type: copied ? "success" : "error",
      });
    });
  });

  slot.querySelectorAll("[data-sb-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Hapus riwayat Split Bill ini?",
        message: "Transaksi dan catatan Utang/Piutang yang tertaut juga akan ikut dihapus.",
        okLabel: "Hapus Split Bill",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteSplitBill(Number(btn.dataset.sbDel));
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderIncomesSubTab(slot, data, activeAccounts, incomeSources, app) {
  const { state } = app;
  const noAcc = activeAccounts.length === 0;

  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Catat Pemasukan</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Pemasukan menambah saldo akun pilihan tanpa mengubah target budget bulananmu.
        </p>
        ${
          noAcc
            ? '<div class="callout">Buat minimal satu akun aktif dulu untuk mencatat pemasukan.</div>'
            : data.period_closed
              ? '<div class="callout">Bulan ini sudah ditutup. Buka periode dulu bila ingin menambah pemasukan.</div>'
              : `
          <form id="wallet-income-form">
            <div class="form-grid">
              <div class="field">
                <label for="inc-date">Tanggal</label>
                <input id="inc-date" name="entry_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="inc-amount">Nominal (Rp)</label>
                <input id="inc-amount" name="amount" type="text" class="input num" placeholder="Contoh: 8.500.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="inc-acc">Masuk ke Akun</label>
                <select id="inc-acc" name="account_id" class="select">
                  ${activeAccounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="inc-source">Sumber Pemasukan</label>
                <select id="inc-source" name="source" class="select">
                  ${incomeSources.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("")}
                </select>
              </div>
              <div class="field field-full">
                <label for="inc-notes">Catatan (Opsional)</label>
                <input id="inc-notes" name="notes" type="text" class="input" placeholder="Contoh: Gaji bulan ini" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Simpan Pemasukan</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <div class="card-title-row">
          <h3>Pemasukan ${escapeHtml(data.month_label)}</h3>
          <strong class="num text-pos">${escapeHtml(data.incomes_total_formatted)}</strong>
        </div>
        ${
          data.incomes.length
            ? `<div class="list-stack">
                ${data.incomes
                  .map(
                    (inc) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(inc.source)}</div>
                      <div class="list-row-sub">${escapeHtml(inc.date_label)} | ${escapeHtml(inc.account_name)} ${inc.notes ? `| ${escapeHtml(inc.notes)}` : ""}</div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount text-pos">+${escapeHtml(inc.amount_formatted)}</span>
                      ${
                        data.period_closed
                          ? ""
                          : `<button type="button" class="btn btn-danger-soft btn-xs" data-del-inc="${inc.id}">Hapus</button>`
                      }
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada pemasukan tercatat di bulan ini.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelector("#wallet-income-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createIncome({
        account_id: Number(fd.get("account_id")),
        entry_date: String(fd.get("entry_date") || ""),
        amount: String(fd.get("amount") || ""),
        source: String(fd.get("source") || "Lainnya"),
        notes: String(fd.get("notes") || ""),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  slot.querySelectorAll("[data-del-inc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const incId = Number(btn.dataset.delInc);
      try {
        const res = await api.deleteIncome(incId);
        showToast(res.message, {
          type: "success",
          actionLabel: "Urungkan",
          onAction: async () => {
            await api.restoreIncome(incId);
            await app.refreshAll();
            showToast("Catatan pemasukan dipulihkan.", { type: "success" });
          },
        });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderTransfersSubTab(slot, data, activeAccounts, app) {
  const { state } = app;
  const needTwo = activeAccounts.length < 2;

  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Catat Transfer Antar Akun</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Pokok transfer hanya memindahkan saldo antar akun. Bila ada biaya admin, hanya biaya admin yang masuk hitungan budget.
        </p>
        ${
          needTwo
            ? '<div class="callout">Tambahkan minimal 2 akun aktif dulu untuk melakukan transfer antar akun.</div>'
            : `
          <form id="wallet-transfer-form">
            <div class="form-grid">
              <div class="field">
                <label for="tr-from">Dari Akun</label>
                <select id="tr-from" name="from_account_id" class="select">
                  ${activeAccounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="tr-to">Ke Akun</label>
                <select id="tr-to" name="to_account_id" class="select">
                  ${activeAccounts.map((a, idx) => `<option value="${a.id}" ${idx === 1 ? "selected" : ""}>${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="tr-date">Tanggal</label>
                <input id="tr-date" name="transfer_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="tr-amount">Nominal Transfer (Rp)</label>
                <input id="tr-amount" name="amount" type="text" class="input num" placeholder="Contoh: 250.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="tr-fee">Biaya Admin (Rp)</label>
                <input id="tr-fee" name="fee_amount" type="text" class="input num" value="" placeholder="Contoh: 2.500 (opsional)" inputmode="decimal" data-nominal />
              </div>
              <div class="field">
                <label for="tr-notes">Catatan</label>
                <input id="tr-notes" name="notes" type="text" class="input" placeholder="Contoh: Top up GoPay" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Catat Transfer</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <h3 style="margin-bottom:10px;">Riwayat Transfer</h3>
        ${
          data.transfers.length
            ? `<div class="list-stack">
                ${data.transfers
                  .map(
                    (tr) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(tr.from_account_name)} -> ${escapeHtml(tr.to_account_name)}</div>
                      <div class="list-row-sub">
                        ${escapeHtml(tr.date_label)}
                        ${tr.fee_amount > 0 ? ` | Admin ${escapeHtml(tr.fee_amount_formatted)}` : ""}
                        ${tr.notes ? ` | ${escapeHtml(tr.notes)}` : ""}
                      </div>
                    </div>
                    <span class="tx-amount">${escapeHtml(tr.amount_formatted)}</span>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada riwayat transfer.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelector("#wallet-transfer-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createTransfer({
        from_account_id: Number(fd.get("from_account_id")),
        to_account_id: Number(fd.get("to_account_id")),
        transfer_date: String(fd.get("transfer_date") || ""),
        amount: String(fd.get("amount") || ""),
        fee_amount: String(fd.get("fee_amount") || "0"),
        notes: String(fd.get("notes") || ""),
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

function renderReconcileSubTab(slot, data, activeAccounts, app) {
  const { state } = app;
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
                        `<option value="${a.id}">${escapeHtml(a.name)} (Catatan: ${escapeHtml(a.current_balance_formatted)})</option>`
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
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(rec.account_name)}</div>
                      <div class="list-row-sub">
                        ${escapeHtml(rec.date_label)} | Catatan ${escapeHtml(rec.system_balance_formatted)} -> Asli ${escapeHtml(rec.actual_balance_formatted)}
                        ${rec.notes ? ` | ${escapeHtml(rec.notes)}` : ""}
                      </div>
                    </div>
                    <span class="tx-amount ${rec.discrepancy_amount < 0 ? "text-neg" : rec.discrepancy_amount > 0 ? "text-pos" : ""}">
                      ${escapeHtml(rec.discrepancy_formatted)}
                    </span>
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
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}
