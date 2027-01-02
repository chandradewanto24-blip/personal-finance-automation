/* Menu 3: Transaksi (3 Sub-tab Bersih: Riwayat | Utang & Piutang | Split Bill + Drawer Catat Manual & Impor CSV) */

import { api } from "../api.js";
import { openIncomeDrawer, openTransferDrawer } from "../components/accountMutationsDrawer.js";
import {
  bindInlineCategorySelects,
  renderInlineCategorySelectHtml,
} from "../components/categoryDrawer.js";
import {
  buildKnownPeopleDatalistOptions,
  renderDebtLedgerSection,
  resolveAliasHint,
} from "../components/debtLedger.js";
import { openTransactionEditor } from "../components/editors.js";
import { openSplitBillEditor } from "../components/quickAddModal.js";
import {
  applyPrivacyMask,
  closeDrawer,
  confirmDialog,
  debounce,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

function parseRpDigits(raw) {
  const n = parseNominal(raw);
  return n === null || Number.isNaN(n) ? 0 : n;
}

function equalShareValue(total, n) {
  return formatNominalInputValue(Math.round((total / n) * 100) / 100);
}

export async function renderTransactionsView(container, app) {
  const { state } = app;
  let subTab = state.txSubTab || "history";

  if (subTab === "recurring") {
    state.txSubTab = "history";
    await app.navigate("settings", { settingsSubTab: "recurring" });
    return;
  }

  let autoOpenDrawer = null;
  if (subTab === "manual") {
    autoOpenDrawer = "manual";
    subTab = "history";
    state.txSubTab = "history";
  } else if (subTab === "csv") {
    autoOpenDrawer = "csv";
    subTab = "history";
    state.txSubTab = "history";
  }
  if (!["history", "talangan", "split_bills"].includes(subTab)) {
    subTab = "history";
    state.txSubTab = "history";
  }

  const openReimbCount = Number(state.meta?.open_reimbursements_count || 0);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Transaksi</h1>
        <p class="page-header-sub">Semua arus uang dalam satu lini masa, Buku Utang & Piutang, serta Split Bill.</p>
      </div>
      <div class="tx-header-controls">
        <div class="tx-header-actions">
          <button type="button" class="btn btn-subtle btn-sm" id="btn-tx-open-csv">Impor CSV</button>
        </div>
        <div class="tabs-bar" role="tablist" aria-label="Submenu Transaksi">
          <button type="button" class="tab-btn ${subTab === "history" ? "is-active" : ""}" data-sub="history" id="tab-tx-history">Riwayat</button>
          <button type="button" class="tab-btn ${subTab === "talangan" ? "is-active" : ""}" data-sub="talangan" id="tab-tx-talangan">
            Utang & Piutang${openReimbCount > 0 ? ` (${openReimbCount})` : ""}
          </button>
          <button type="button" class="tab-btn ${subTab === "split_bills" ? "is-active" : ""}" data-sub="split_bills" id="tab-tx-split-bills">Split Bill</button>
        </div>
      </div>
    </div>

    <div id="tx-sub-body"></div>
  `;

  const reloadActiveTab = async () => {
    await app.refreshMeta();
    await renderTransactionsView(container, app);
  };

  container.querySelector("#btn-tx-open-csv")?.addEventListener("click", () => {
    openCsvImportDrawer(app, reloadActiveTab);
  });

  container.querySelectorAll(".tab-btn[data-sub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.txSubTab = btn.dataset.sub;
      renderTransactionsView(container, app);
    });
  });

  const subBody = container.querySelector("#tx-sub-body");
  if (subTab === "talangan") {
    await renderTalanganTab(subBody, app);
  } else if (subTab === "split_bills") {
    await renderSplitBillsTab(subBody, app);
  } else {
    await renderHistoryTab(subBody, app);
  }

  if (autoOpenDrawer === "manual") {
    openManualExpenseDrawer(app, reloadActiveTab);
  } else if (autoOpenDrawer === "csv") {
    openCsvImportDrawer(app, reloadActiveTab);
  }
  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}

async function renderHistoryTab(subBody, app) {
  const { state } = app;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];
  const rawFilters = state.txFilters || {};
  const rawKind = String(rawFilters.kind || "all");
  const normalizedKind =
    rawKind === "special" || rawKind === "reward"
      ? "non_daily"
      : rawKind === "budget" || rawKind === "daily"
        ? "expense"
        : ["all", "expense", "non_daily", "income", "transfer"].includes(rawKind)
          ? rawKind
          : "all";

  const filters = {
    search: rawFilters.search || "",
    category_id: rawFilters.category_id || "",
    account_id: rawFilters.account_id || "",
    kind: normalizedKind,
    include_deleted: Boolean(rawFilters.include_deleted),
    hide_auto_bank: rawFilters.hide_auto_bank !== false,
    date_from: rawFilters.date_from || "",
    date_to: rawFilters.date_to || "",
    scope: rawFilters.scope === "all" ? "all" : "period",
  };
  state.txFilters = filters;

  const SHORT_ID_MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
  const formatShortDateChip = (iso) => {
    const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return String(iso || "");
    const idx = Number(m[2]) - 1;
    return `${Number(m[3])} ${SHORT_ID_MONTHS[idx] || m[2]} ${m[1]}`;
  };

  const renderDateChipHtml = () => {
    if (!filters.date_from && !filters.date_to) return "";
    const label =
      filters.date_from && filters.date_to && filters.date_from === filters.date_to
        ? `Tanggal: ${formatShortDateChip(filters.date_from)}`
        : filters.date_from && filters.date_to
          ? `Tanggal: ${formatShortDateChip(filters.date_from)} s.d. ${formatShortDateChip(filters.date_to)}`
          : filters.date_from
            ? `Mulai: ${formatShortDateChip(filters.date_from)}`
            : `Sampai: ${formatShortDateChip(filters.date_to)}`;
    return `<span class="tx-date-filter-chip">${escapeHtml(label)}<button type="button" class="tx-date-filter-clear" id="btn-tx-clear-date" aria-label="Hapus filter tanggal">&times;</button></span>`;
  };

  const kindPills = [
    { id: "all", label: "Semua" },
    { id: "expense", label: "Keluar" },
    { id: "non_daily", label: "Non-Harian" },
    { id: "income", label: "Masuk" },
    { id: "transfer", label: "Transfer" },
  ];

  subBody.innerHTML = `
    <section class="section-block grid-4" id="tx-totals-cards"></section>

    <section class="section-block card">
      <div class="tx-scope-bar">
        <div class="tabs-bar" role="group" aria-label="Rentang riwayat transaksi">
          <button type="button" class="tab-btn ${filters.scope === "period" ? "is-active" : ""}" data-tx-scope="period" aria-pressed="${filters.scope === "period"}">Periode Ini</button>
          <button type="button" class="tab-btn ${filters.scope === "all" ? "is-active" : ""}" data-tx-scope="all" aria-pressed="${filters.scope === "all"}">Semua Periode</button>
        </div>
        <div id="tx-active-date-chip-slot">${renderDateChipHtml()}</div>
      </div>

      <div class="tx-filter-controls">
        <input type="search" id="tx-search-input" class="input" placeholder="Cari catatan, kategori, atau dompet..." value="${escapeHtml(filters.search)}" aria-label="Cari transaksi" />
        <select id="tx-cat-filter" class="select" aria-label="Filter kategori">
          <option value="">Semua Kategori</option>
          ${categories
            .map(
              (c) =>
                `<option value="${c.id}" ${String(c.id) === String(filters.category_id) ? "selected" : ""}>${escapeHtml(c.name)}</option>`
            )
            .join("")}
        </select>
        <select id="tx-acc-filter" class="select" aria-label="Filter dompet">
          <option value="">Semua Dompet</option>
          ${accounts
            .map(
              (a) =>
                `<option value="${a.id}" ${String(a.id) === String(filters.account_id) ? "selected" : ""}>${escapeHtml(a.name)}</option>`
            )
            .join("")}
        </select>
        <label class="checkbox-row" style="white-space:nowrap;">
          <input type="checkbox" id="tx-deleted-toggle" ${filters.include_deleted ? "checked" : ""} />
          <span>Yang dihapus</span>
        </label>
      </div>

      <div class="tx-kind-pills" role="group" aria-label="Filter jenis transaksi">
        ${kindPills
          .map(
            (p) =>
              `<button type="button" class="tx-kind-pill ${filters.kind === p.id ? "is-active" : ""}" data-tx-kind="${p.id}" aria-pressed="${filters.kind === p.id}">${escapeHtml(p.label)}</button>`
          )
          .join("")}
      </div>

      <div id="tx-list-slot"></div>
    </section>
  `;

  const syncDateChip = () => {
    const slot = subBody.querySelector("#tx-active-date-chip-slot");
    if (!slot) return;
    slot.innerHTML = renderDateChipHtml();
    slot.querySelector("#btn-tx-clear-date")?.addEventListener("click", () => {
      filters.date_from = "";
      filters.date_to = "";
      state.txFilters = { ...filters };
      syncDateChip();
      loadList();
    });
  };

  const loadList = async () => {
    const res = await api.listTransactions({
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
      category_id: filters.category_id || undefined,
      account_id: filters.account_id || undefined,
      kind: filters.kind,
      search: filters.search,
      include_deleted: filters.include_deleted ? "true" : "false",
      hide_auto_bank: filters.hide_auto_bank ? "true" : "false",
      date_from: filters.date_from || undefined,
      date_to: filters.date_to || undefined,
      scope: filters.scope,
    });

    const totalsEl = subBody.querySelector("#tx-totals-cards");
    const extraNotes = [];
    if (Number(res.totals.transfer_total || 0) > 0) {
      extraNotes.push(`Transfer ${escapeHtml(res.totals.transfer_total_formatted)}`);
    }
    if (Number(res.totals.income_total || 0) > 0) {
      extraNotes.push(`Masuk ${escapeHtml(res.totals.income_total_formatted)}`);
    }

    totalsEl.innerHTML = `
      <div class="metric-card">
        <div class="metric-label">Aktivitas Tercatat</div>
        <div class="kpi-value num">${res.totals.count}</div>
        ${extraNotes.length ? `<div class="text-muted" style="font-size:var(--fs-caption);margin-top:4px;">${extraNotes.join(" | ")}</div>` : ""}
      </div>
      <div class="metric-card">
        <div class="metric-label">Harian</div>
        <div class="kpi-value num">${escapeHtml(res.totals.daily_expense_formatted || res.totals.core_budget_expense_formatted)}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Non-Harian</div>
        <div class="kpi-value num text-terracotta">${escapeHtml(res.totals.non_daily_expense_formatted || res.totals.reward_expense_formatted)}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Total Keluar</div>
        <div class="kpi-value num">${escapeHtml(res.totals.total_cash_outflow_formatted)}</div>
      </div>
    `;

    const listEl = subBody.querySelector("#tx-list-slot");
    const hiddenAutoBankCount = Number(res.hidden_auto_bank_count || 0);
    const autoBankToggleHtml =
      filters.hide_auto_bank && hiddenAutoBankCount > 0
        ? `<div class="tx-autoback-wrap"><button type="button" class="btn btn-ghost btn-sm tx-autoback-toggle" id="btn-tx-toggle-auto-bank">Tampilkan ${hiddenAutoBankCount} bunga/biaya otomatis</button></div>`
        : !filters.hide_auto_bank
          ? `<div class="tx-autoback-wrap"><button type="button" class="btn btn-ghost btn-sm tx-autoback-toggle" id="btn-tx-toggle-auto-bank">Sembunyikan bunga/biaya otomatis</button></div>`
          : "";

    const bindAutoBankToggle = () => {
      listEl.querySelector("#btn-tx-toggle-auto-bank")?.addEventListener("click", () => {
        filters.hide_auto_bank = !filters.hide_auto_bank;
        loadList();
      });
    };

    if (!res.items.length) {
      listEl.innerHTML = `
        <div class="empty-state">
          <h3>Belum ada aktivitas yang cocok</h3>
          <p>Catat pengeluaran, pemasukan, atau transfer lewat + Catat atau ubah filter pencarian.</p>
        </div>
        ${autoBankToggleHtml}
      `;
      bindAutoBankToggle();
      if (isPrivacyMode()) {
        applyPrivacyMask(subBody);
      }
      return;
    }

    const renderEntryBadge = (item) => {
      if (item.entry_kind === "transfer") {
        return '<span class="badge badge-neutral">Transfer</span>';
      }
      if (item.entry_kind === "income") {
        return '<span class="badge badge-green">Pemasukan</span>';
      }
      if (item.entry_kind === "settlement") {
        const tone = item.direction === "receivable" ? "badge-green" : "badge-neutral";
        return `<span class="badge ${tone}">${escapeHtml(item.badge_label || "Pelunasan")}</span>`;
      }
      if (item.entry_kind === "wealth_flow") {
        const tone =
          item.badge_tone === "green"
            ? "badge-green"
            : item.badge_tone === "amber"
              ? "badge-amber"
              : "badge-teal";
        return `<span class="badge ${tone}">${escapeHtml(item.badge_label || "Kekayaan")}</span>`;
      }
      const isNonDaily = Boolean(
        item.is_non_daily ||
          ["special", "reward", "locked"].includes(item.entry_kind) ||
          item.category_budget_scope === "special" ||
          item.is_reward ||
          item.locked_pocket_id
      );
      if (isNonDaily) {
        return '<span class="badge badge-terracotta">Non-Harian</span>';
      }
      return "";
    };

    const activeCategories = state.meta?.categories || [];

    const renderCategoryChipOrDropdown = (item) => {
      if (item.entity_type !== "transaction" || item.is_deleted || res.period_closed || !item.editable) {
        return item.category_name &&
          item.entry_kind !== "transfer" &&
          item.entry_kind !== "income" &&
          item.entry_kind !== "wealth_flow"
          ? `<span class="badge badge-neutral">${escapeHtml(item.category_name)}</span>`
          : "";
      }
      return renderInlineCategorySelectHtml({
        txId: item.entity_id || item.id,
        categoryId: item.category_id,
        categoryName: item.category_name,
        categories: activeCategories,
        disabled: Boolean(res.period_closed),
        compact: true,
      });
    };

    const renderWalletChip = (item) => {
      if (item.entry_kind === "transfer") return "";
      if (!item.account_name) return "";
      return `<span class="badge badge-neutral">${escapeHtml(item.account_name)}</span>`;
    };

    const renderAmount = (item) => {
      const sign = item.direction_sign || "-";
      if (item.entry_kind === "transfer") {
        return `<span class="tx-amount num tx-amount-transfer">${escapeHtml(item.amount_formatted)}</span>`;
      }
      if (sign === "+") {
        return `<span class="tx-amount num text-pos">+${escapeHtml(item.amount_formatted)}</span>`;
      }
      return `<span class="tx-amount num">${escapeHtml(item.amount_formatted)}</span>`;
    };

    const renderActions = (item) => {
      if (res.period_closed) return "";
      const key = escapeHtml(item.timeline_key || `${item.entity_type}-${item.entity_id}`);
      const itemLabel = escapeHtml(item.description || item.category_name || item.badge_label || "catatan");
      if (item.is_deleted) {
        if (item.entity_type === "transaction" || item.entity_type === "income") {
          return `<button type="button" class="btn btn-subtle btn-xs" data-restore-item="${key}" aria-label="Pulihkan ${itemLabel}">Pulihkan</button>`;
        }
        return "";
      }
      const editBtn = item.editable
        ? `<button type="button" class="btn btn-subtle btn-xs" data-edit-item="${key}" aria-label="Edit ${itemLabel}">Edit</button>`
        : "";
      const delBtn = item.deletable
        ? `<button type="button" class="btn btn-danger-soft btn-xs" data-del-item="${key}" aria-label="Hapus ${itemLabel}">Hapus</button>`
        : "";
      return editBtn || delBtn ? `<div class="row-actions">${editBtn}${delBtn}</div>` : "";
    };

    // Kelompokkan otomatis per tanggal dengan subtotal keluar per hari
    const groups = [];
    const groupMap = new Map();
    for (const item of res.items) {
      const dKey = item.transaction_date || "tanpa-tanggal";
      let grp = groupMap.get(dKey);
      if (!grp) {
        grp = {
          dateKey: dKey,
          dateLabel: item.date_label || dKey,
          outflowSum: 0,
          items: [],
        };
        groupMap.set(dKey, grp);
        groups.push(grp);
      }
      grp.items.push(item);
      if (!item.is_deleted && item.entity_type === "transaction") {
        grp.outflowSum += Number(item.amount || 0);
      }
    }

    const groupedHtml = groups
      .map(
        (grp) => `
      <div class="tx-date-group">
        <div class="tx-date-group-head">
          <span>${escapeHtml(grp.dateLabel)}</span>
          ${
            grp.outflowSum > 0
              ? `<span class="tx-group-subtotal num">Keluar ${escapeHtml(formatRupiah(grp.outflowSum))}</span>`
              : ""
          }
        </div>
        <div class="list-stack">
          ${grp.items
            .map((item) => {
              const key = escapeHtml(item.timeline_key || `${item.entity_type}-${item.entity_id}`);
              const titleText =
                item.entry_kind === "transfer"
                  ? item.route_label || `${item.from_account_name} -> ${item.to_account_name}`
                  : item.description || item.category_name;
              const subParts = [];
              if (item.entry_kind === "transfer") {
                subParts.push(item.notes || "Transfer antar dompet");
                if (Number(item.fee_amount || 0) > 0) {
                  subParts.push(`Admin ${item.fee_amount_formatted}`);
                }
              } else if (item.notes && item.entry_kind === "income") {
                subParts.push(item.notes);
              }
              return `
            <div class="list-row ${item.is_deleted ? "is-deleted" : ""} ${item.entry_kind === "transfer" ? "is-transfer-row" : ""}" data-timeline-key="${key}">
              <div class="list-row-main">
                <div class="list-row-title">
                  <span>${escapeHtml(titleText)}</span>
                  ${renderCategoryChipOrDropdown(item)}
                  ${renderWalletChip(item)}
                  ${renderEntryBadge(item)}
                  ${item.split_bill_id ? '<span class="badge badge-teal">Split Bill</span>' : ""}
                  ${item.is_deleted ? '<span class="badge badge-red">Dihapus</span>' : ""}
                </div>
                ${subParts.length ? `<div class="list-row-sub">${escapeHtml(subParts.join(" | "))}</div>` : ""}
              </div>
              <div class="list-row-right">
                ${renderAmount(item)}
                ${renderActions(item)}
              </div>
            </div>
          `;
            })
            .join("")}
        </div>
      </div>
    `
      )
      .join("");

    listEl.innerHTML = `
      ${res.period_closed ? '<div class="callout" style="margin-bottom:10px;">Periode ini sudah dikunci. Buka kembali lewat Budget (Atur Budget) jika perlu mengubah transaksi.</div>' : ""}
      ${groupedHtml}
      ${autoBankToggleHtml}
    `;

    bindAutoBankToggle();

    bindInlineCategorySelects(listEl, {
      app,
      onUpdated: async () => {
        await app.refreshMeta();
        await loadList();
      },
    });

    const findItemByKey = (key) =>
      res.items.find((it) => (it.timeline_key || `${it.entity_type}-${it.entity_id}`) === key);

    listEl.querySelectorAll("[data-edit-item]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const item = findItemByKey(btn.dataset.editItem);
        if (!item) return;
        if (item.entity_type === "transfer") {
          openTransferDrawer({
            accounts: state.meta?.accounts || [],
            transfer: item,
            state,
            onSaved: async () => {
              await app.refreshMeta();
              await loadList();
            },
          });
          return;
        }
        if (item.entity_type === "income") {
          openIncomeDrawer({
            accounts: state.meta?.accounts || [],
            income: item,
            state,
            onSaved: async () => {
              await app.refreshMeta();
              await loadList();
            },
          });
          return;
        }
        if (item.entity_type === "transaction") {
          if (item.split_bill_id) {
            await openSplitBillEditor(item.split_bill_id, {
              app,
              onSaved: async () => {
                await app.refreshMeta();
                await loadList();
              },
            });
            return;
          }
          openTransactionEditor(item, {
            state,
            onSaved: async () => {
              await app.refreshMeta();
              await loadList();
            },
          });
        }
      });
    });

    listEl.querySelectorAll("[data-del-item]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const item = findItemByKey(btn.dataset.delItem);
        if (!item) return;

        if (item.entity_type === "transfer") {
          const ok = await confirmDialog({
            title: "Hapus transfer ini?",
            message: `Saldo ${item.from_account_name} dan ${item.to_account_name} (beserta biaya admin tertaut jika ada) akan dikembalikan otomatis.`,
            okLabel: "Hapus Transfer",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteTransfer(item.entity_id);
            showToast(delRes.message || "Transfer berhasil dihapus & saldo 2 dompet dikembalikan.", {
              type: "success",
            });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        if (item.entity_type === "income") {
          const ok = await confirmDialog({
            title: "Hapus catatan pemasukan ini?",
            message: "Saldo rekening tujuan akan disesuaikan kembali.",
            okLabel: "Hapus Pemasukan",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteIncome(item.entity_id);
            showToast(delRes.message || "Pemasukan berhasil dihapus.", {
              type: "success",
              actionLabel: "Urungkan",
              onAction: async () => {
                await api.restoreIncome(item.entity_id);
                await app.refreshMeta();
                await loadList();
                showToast("Pemasukan dipulihkan kembali.", { type: "success" });
              },
            });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        if (item.entity_type === "reimbursement_payment") {
          const ok = await confirmDialog({
            title: "Hapus riwayat pelunasan ini?",
            message: "Status tagihan di Utang & Piutang serta saldo dompet terkait akan dikembalikan.",
            okLabel: "Hapus Pelunasan",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteReimbursementPayment(item.parent_id, item.entity_id);
            showToast(delRes.message || "Pelunasan berhasil dihapus.", { type: "success" });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        if (item.entity_type === "wealth_asset_movement") {
          const ok = await confirmDialog({
            title: "Hapus riwayat mutasi aset ini?",
            message: "Nilai aset dan saldo dompet terkait akan dikembalikan otomatis.",
            okLabel: "Hapus Mutasi",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteWealthAssetMovement(item.entity_id);
            showToast(delRes.message || "Mutasi aset berhasil dihapus.", { type: "success" });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        if (item.entity_type === "goal_contribution") {
          const ok = await confirmDialog({
            title: "Hapus riwayat setoran target ini?",
            message: "Progres target dan saldo dompet terkait akan dikembalikan otomatis.",
            okLabel: "Hapus Setoran",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteGoalContribution(item.entity_id);
            showToast(delRes.message || "Setoran target berhasil dihapus.", { type: "success" });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        if (item.entity_type === "wealth_liability_payment") {
          const ok = await confirmDialog({
            title: "Hapus riwayat pembayaran utang ini?",
            message: "Sisa utang dan saldo dompet terkait akan dikembalikan otomatis.",
            okLabel: "Hapus Pembayaran",
            danger: true,
          });
          if (!ok) return;
          try {
            const delRes = await api.deleteWealthLiabilityPayment(item.entity_id);
            showToast(delRes.message || "Pembayaran utang berhasil dihapus.", { type: "success" });
            await app.refreshMeta();
            await loadList();
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
          return;
        }

        // Default: Pengeluaran Harian / Non-Harian / Split Bill
        const isSplit = Boolean(item.split_bill_id);
        const ok = await confirmDialog({
          title: isSplit ? "Hapus Split Bill ini beserta seluruh Utang & Piutang?" : "Hapus transaksi ini?",
          message: isSplit
            ? "Induk Split Bill, porsi pengeluaran pribadi, seluruh catatan Utang & Piutang teman, dan semua jejak mutasinya akan dihapus tuntas."
            : "Saldo dompet dan sisa budget terkait akan dikembalikan otomatis.",
          okLabel: isSplit ? "Hapus Split Bill" : "Hapus",
          danger: true,
        });
        if (!ok) return;
        try {
          const delRes = await api.deleteTransaction(item.entity_id);
          showToast(delRes.message, {
            type: "success",
            actionLabel: "Urungkan",
            onAction: async () => {
              await api.restoreTransaction(item.entity_id);
              await app.refreshMeta();
              await loadList();
              showToast(isSplit ? "Split Bill dipulihkan kembali." : "Transaksi dipulihkan kembali.", {
                type: "success",
              });
            },
          });
          await app.refreshMeta();
          await loadList();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });

    listEl.querySelectorAll("[data-restore-item]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const item = findItemByKey(btn.dataset.restoreItem);
        if (!item) return;
        try {
          const restRes =
            item.entity_type === "income"
              ? await api.restoreIncome(item.entity_id)
              : await api.restoreTransaction(item.entity_id);
          showToast(restRes.message || "Catatan dipulihkan.", { type: "success" });
          await app.refreshMeta();
          await loadList();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });

    if (isPrivacyMode()) {
      applyPrivacyMask(subBody);
    }
  };

  const debouncedReload = debounce(loadList, 200);
  syncDateChip();
  subBody.querySelectorAll("[data-tx-scope]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextScope = btn.dataset.txScope === "all" ? "all" : "period";
      if (filters.scope === nextScope) return;
      filters.scope = nextScope;
      state.txFilters = { ...filters };
      subBody.querySelectorAll("[data-tx-scope]").forEach((b) => {
        const active = b.dataset.txScope === filters.scope;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", String(active));
      });
      loadList();
    });
  });
  subBody.querySelector("#tx-search-input").addEventListener("input", (ev) => {
    filters.search = ev.target.value;
    debouncedReload();
  });
  subBody.querySelector("#tx-cat-filter").addEventListener("change", (ev) => {
    filters.category_id = ev.target.value;
    loadList();
  });
  subBody.querySelector("#tx-acc-filter").addEventListener("change", (ev) => {
    filters.account_id = ev.target.value;
    loadList();
  });
  subBody.querySelectorAll("[data-tx-kind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      filters.kind = btn.dataset.txKind;
      subBody.querySelectorAll("[data-tx-kind]").forEach((b) => {
        const active = b.dataset.txKind === filters.kind;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", String(active));
      });
      loadList();
    });
  });
  subBody.querySelector("#tx-deleted-toggle").addEventListener("change", (ev) => {
    filters.include_deleted = ev.target.checked;
    loadList();
  });

  await loadList();
}

async function renderTalanganTab(subBody, app) {
  const { state } = app;
  const data = await api.listReimbursements();
  const accounts = data.accounts || state.meta?.accounts || [];
  const categories = state.meta?.categories || [];

  renderDebtLedgerSection(subBody, {
    data,
    accounts,
    categories,
    app,
    showKpiCards: true,
    context: "transactions",
  });
}

async function renderSplitBillsTab(subBody, app) {
  const res = await api.listSplitBills();
  const items = Array.isArray(res.items) ? res.items : [];

  subBody.innerHTML = `
    <section class="section-block card">
      <div class="card-title-row">
        <div>
          <h2>Riwayat Split Bill (${items.length})</h2>
          <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:2px;">
            Patungan makan & tagihan bersama yang otomatis tersinkron ke Buku Utang & Piutang.
          </p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="btn-sb-new">+ Buat Split Bill</button>
      </div>

      ${
        items.length
          ? `<div class="list-stack">
              ${items
                .map((sb) => {
                  const shares = Array.isArray(sb.shares) ? sb.shares : [];
                  const participantPills = shares
                    .map(
                      (s) =>
                        `<span class="badge ${s.is_me ? "badge-teal" : "badge-neutral"}">${escapeHtml(s.name)}: <strong class="num">${escapeHtml(s.total_share_formatted || formatRupiah(s.total_share || 0))}</strong></span>`
                    )
                    .join("");
                  return `
                <article class="list-row" style="flex-wrap:wrap;gap:12px;" data-sb-id="${sb.id}">
                  <div class="list-row-main" style="min-width:220px;">
                    <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                      <span>${escapeHtml(sb.merchant)}</span>
                      <span class="badge badge-teal">${escapeHtml(sb.category_name || "Patungan")}</span>
                      <span class="badge badge-neutral">Dibayar: ${escapeHtml(sb.payer_name || "Saya")}</span>
                      ${sb.account_name ? `<span class="badge badge-neutral">Via ${escapeHtml(sb.account_name)}</span>` : ""}
                    </div>
                    <div class="list-row-sub" style="margin-top:4px;">
                      ${escapeHtml(sb.date_label)} | Total Tagihan <strong class="num">${escapeHtml(sb.grand_total_formatted)}</strong> | Porsi Pribadi <strong class="num">${escapeHtml(sb.personal_share_formatted)}</strong>
                    </div>
                    ${
                      participantPills
                        ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">${participantPills}</div>`
                        : ""
                    }
                  </div>
                  <div class="row-actions">
                    <button type="button" class="btn btn-subtle btn-xs" data-sb-edit="${sb.id}">Edit</button>
                    <button type="button" class="btn btn-subtle btn-xs" data-sb-copy="${sb.id}">Salin Rincian</button>
                    <button type="button" class="btn btn-subtle btn-xs" data-sb-debts="${sb.id}">Lihat Piutang</button>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-sb-del="${sb.id}">Hapus</button>
                  </div>
                </article>
              `;
                })
                .join("")}
            </div>`
          : `<div class="empty-state">
              <h3>Belum ada Split Bill</h3>
              <p>Hitung patungan item per item (termasuk pajak & diskon) lewat tombol "+ Buat Split Bill".</p>
            </div>`
      }
    </section>
  `;

  subBody.querySelector("#btn-sb-new")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "split_bill" });
  });

  subBody.querySelectorAll("[data-sb-edit]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sbId = Number(btn.dataset.sbEdit);
      const sb = items.find((item) => Number(item.id) === sbId);
      await openSplitBillEditor(sb || sbId, {
        app,
        onSaved: async () => {
          await app.refreshAll();
        },
      });
    });
  });

  subBody.querySelectorAll("[data-sb-debts]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.navigate("transactions", { txSubTab: "talangan" });
    });
  });

  subBody.querySelectorAll("[data-sb-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sb = items.find((item) => Number(item.id) === Number(btn.dataset.sbCopy));
      const text = sb?.share_text || `${sb?.merchant || "Split Bill"}: ${sb?.grand_total_formatted || ""}`;
      let copied = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          copied = true;
        }
      } catch (_err) {
        copied = false;
      }
      if (!copied) {
        try {
          const ta = document.createElement("textarea");
          ta.value = text;
          ta.setAttribute("readonly", "");
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          copied = document.execCommand("copy");
          ta.remove();
        } catch (_err2) {
          copied = false;
        }
      }
      showToast(copied ? "Rincian Split Bill disalin ke clipboard." : "Gagal menyalin otomatis.", {
        type: copied ? "success" : "error",
      });
    });
  });

  subBody.querySelectorAll("[data-sb-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sbId = Number(btn.dataset.sbDel);
      const sb = items.find((item) => Number(item.id) === sbId);
      const ok = await confirmDialog({
        title: `Hapus Split Bill "${sb?.merchant || ""}"?`,
        message: "Catatan Split Bill beserta transaksi dan tagihan utang/piutang tertaut akan dihapus otomatis.",
        okLabel: "Hapus Split Bill",
        danger: true,
      });
      if (!ok) return;
      try {
        const delRes = await api.deleteSplitBill(sbId);
        showToast(delRes.message || "Split Bill berhasil dihapus.", { type: "success" });
        await app.refreshMeta();
        await renderSplitBillsTab(subBody, app);
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function openManualExpenseDrawer(app, onSaved = null) {
  const { state } = app;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];

  openDrawer({
    title: "Catat Pengeluaran Manual",
    subtitle: "Isi tanggal, nominal rupiah, kategori, akun, atau opsi Utang & Piutang.",
    html: `
      <form id="manual-expense-form">
        <div class="form-grid">
          <div class="field">
            <label for="man-date">Tanggal</label>
            <input id="man-date" name="transaction_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
          </div>
          <div class="field">
            <label for="man-amount">Nominal Total (Rp)</label>
            <input id="man-amount" name="amount" type="text" class="input num" placeholder="Contoh: 45.000 atau 745.142,89" inputmode="decimal" data-nominal required />
          </div>
          <div class="field">
            <label for="man-cat">Kategori</label>
            <select id="man-cat" name="category_id" class="select">
              ${categories.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="man-acc">Akun Sumber Dana</label>
            <select id="man-acc" name="account_id" class="select">
              <option value="">(Tanpa Akun)</option>
              ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="man-desc">Catatan</label>
            <input id="man-desc" name="description" type="text" class="input" placeholder="Contoh: Belanja dapur mingguan" />
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_reward" id="man-reward-chk" />
              <span>Jangan potong jatah hari ini</span>
            </label>
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_split" id="man-split-chk" />
              <span>Ini transaksi Utang & Piutang / Split Bill</span>
            </label>
          </div>
        </div>

        <div id="man-split-panel" style="margin-top:12px;padding:12px;border-radius:10px;border:1px solid var(--border-subtle);background:var(--bg-surface-soft);" hidden>
          <div class="form-grid">
            <div class="field">
              <label for="man-split-dir">Arah Utang & Piutang</label>
              <select id="man-split-dir" name="split_direction" class="select">
                <option value="receivable">Piutang (Dibayarin Dulu)</option>
                <option value="payable">Utang (Dibayarin Teman)</option>
              </select>
            </div>
            <div class="field">
              <label for="man-split-cp">Nama Teman / Kantor</label>
              <input
                id="man-split-cp"
                name="split_counterparty"
                type="text"
                class="input"
                list="man-known-people-list"
                autocomplete="off"
                placeholder="Ketik nama atau pilih dari daftar"
                aria-describedby="man-split-cp-hint"
              />
              <datalist id="man-known-people-list">
                ${buildKnownPeopleDatalistOptions(state.meta?.known_people || [])}
              </datalist>
              <div id="man-split-cp-hint" class="person-alias-hint" aria-live="polite"></div>
            </div>
            <div class="field">
              <label for="man-split-n">Bagi Rata (Jumlah Orang)</label>
              <input id="man-split-n" name="split_count" type="number" class="input num" min="1" max="50" value="1" />
            </div>
            <div class="field">
              <label for="man-split-personal">Porsi Pribadi (Rp, 0 = murni utang/piutang)</label>
              <input id="man-split-personal" name="personal_share" type="text" class="input num" inputmode="decimal" data-nominal value="" placeholder="Contoh: 0 (murni utang/piutang)" />
            </div>
            <div class="field field-full" id="man-split-loan-acc-wrap" hidden>
              <label for="man-split-loan-acc">Masuk ke Dompet (Opsional - Pinjaman)</label>
              <select id="man-split-loan-acc" name="split_loan_account_id" class="select">
                <option value="">Kosong (Dibayarin teman saat belanja, saldo dompet tetap)</option>
                ${(state.meta?.accounts || [])
                  .map(
                    (a) =>
                      `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted || formatRupiah(a.current_balance || 0))})</option>`
                  )
                  .join("")}
              </select>
            </div>
          </div>
          <div class="split-preview-box" id="man-split-preview" style="margin-top:10px;">
            Budget harian hanya terpotong sebesar porsi pribadi.
          </div>
        </div>

        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary" id="btn-man-submit">Simpan Pengeluaran</button>
        </div>
      </form>
    `,
    onMount(panel) {
      panel.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      const form = panel.querySelector("#manual-expense-form");
      const splitChk = panel.querySelector("#man-split-chk");
      const splitPanel = panel.querySelector("#man-split-panel");
      const splitDirSel = panel.querySelector("#man-split-dir");
      const splitLoanWrap = panel.querySelector("#man-split-loan-acc-wrap");
      const splitLoanSel = panel.querySelector("#man-split-loan-acc");
      const splitCpInp = panel.querySelector("#man-split-cp");
      const splitCpHint = panel.querySelector("#man-split-cp-hint");
      const splitN = panel.querySelector("#man-split-n");
      const amtInp = panel.querySelector("#man-amount");
      const personalInp = panel.querySelector("#man-split-personal");
      const splitPrev = panel.querySelector("#man-split-preview");

      splitCpInp?.addEventListener("input", () => {
        const res = resolveAliasHint(splitCpInp.value, state.meta?.known_people || []);
        if (res.matched && res.viaAlias) {
          splitCpHint.textContent = `Terhubung ke profil ${res.canonicalName} melalui alias.`;
        } else if (res.matched) {
          splitCpHint.textContent = `Masuk ke grup ${res.canonicalName}.`;
        } else {
          splitCpHint.textContent = "";
        }
      });

      const refreshSplitPreview = () => {
        const dir = splitDirSel?.value || "receivable";
        const isPayable = dir === "payable";
        if (splitLoanWrap) splitLoanWrap.hidden = !isPayable;
        const isPayableLoan = isPayable && Boolean(splitLoanSel && splitLoanSel.value);
        if (isPayableLoan) {
          personalInp.value = "0";
          personalInp.readOnly = true;
          splitN.value = "1";
          splitN.disabled = true;
        } else {
          personalInp.readOnly = false;
          splitN.disabled = false;
        }
        const total = parseRpDigits(amtInp.value);
        const personal = isPayableLoan ? 0 : parseRpDigits(personalInp.value);
        if (isPayableLoan) {
          splitPrev.innerHTML = `<strong>Pinjaman Masuk Dompet:</strong> Saldo dompet bertambah <strong class="num text-pos">+${formatRupiah(total)}</strong> | Budget harian aman: <strong class="num">Rp0</strong> | Utang aktif: <strong class="num text-neg">${formatRupiah(total)}</strong>.`;
        } else {
          const reimb = isPayable ? (personal > 0 && personal <= total ? personal : total) : Math.max(0, total - personal);
          splitPrev.innerHTML = `Total <strong class="num">${formatRupiah(total)}</strong> | Porsi pribadi masuk budget: <strong class="num">${formatRupiah(personal)}</strong> | Dicatat sebagai ${isPayable ? "utang" : "piutang"}: <strong class="num ${isPayable ? "text-neg" : "text-pos"}">${formatRupiah(reimb)}</strong>.`;
        }
      };

      splitChk.addEventListener("change", () => {
        splitPanel.hidden = !splitChk.checked;
        refreshSplitPreview();
      });
      splitDirSel?.addEventListener("change", () => {
        if (splitDirSel.value !== "payable" && splitLoanSel) splitLoanSel.value = "";
        refreshSplitPreview();
      });
      splitLoanSel?.addEventListener("change", refreshSplitPreview);
      splitN.addEventListener("input", () => {
        if (splitDirSel?.value === "payable" && splitLoanSel?.value) return;
        const n = Math.max(1, Number(splitN.value || 1));
        const total = parseRpDigits(amtInp.value);
        if (n >= 2 && total > 0) personalInp.value = equalShareValue(total, n);
        else if (n === 1) personalInp.value = "";
        refreshSplitPreview();
      });
      amtInp.addEventListener("input", () => {
        if (splitChk.checked) {
          if (!(splitDirSel?.value === "payable" && splitLoanSel?.value)) {
            const n = Math.max(1, Number(splitN.value || 1));
            const total = parseRpDigits(amtInp.value);
            if (n >= 2 && total > 0) personalInp.value = equalShareValue(total, n);
          }
          refreshSplitPreview();
        }
      });
      personalInp.addEventListener("input", refreshSplitPreview);

      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        const btn = form.querySelector("#btn-man-submit");
        btn.disabled = true;
        try {
          if (fd.get("is_split") === "on") {
            const dir = String(fd.get("split_direction") || "receivable");
            const loanAccRaw = String(fd.get("split_loan_account_id") || "").trim();
            const isPayableLoan = dir === "payable" && Boolean(loanAccRaw);
            const total = parseRpDigits(fd.get("amount"));
            const personal = isPayableLoan ? 0 : parseRpDigits(fd.get("personal_share"));
            const res = await api.createReimbursement({
              direction: dir,
              transaction_date: String(fd.get("transaction_date") || ""),
              counterparty: String(fd.get("split_counterparty") || "").trim() || "Teman",
              description: String(fd.get("description") || ""),
              category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
              total_amount: total,
              personal_share: personal,
              reimbursable_amount: isPayableLoan
                ? total
                : dir === "payable"
                  ? personal > 0 && personal <= total
                    ? personal
                    : total
                  : Math.max(0, total - personal),
              split_count: isPayableLoan ? 1 : Math.max(1, Number(fd.get("split_count") || 1)),
              account_id: isPayableLoan
                ? Number(loanAccRaw)
                : dir === "receivable" && fd.get("account_id")
                  ? Number(fd.get("account_id"))
                  : null,
            });
            showToast(res.message, { type: "success" });
          } else {
            const res = await api.createTransaction({
              transaction_date: String(fd.get("transaction_date") || ""),
              amount: String(fd.get("amount") || ""),
              category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
              account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
              description: String(fd.get("description") || ""),
              is_reward: fd.get("is_reward") === "on",
              is_complete: true,
            });
            showToast(res.message, { type: "success" });
          }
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

function openCsvImportDrawer(app, onSaved = null) {
  const { state } = app;
  const accounts = state.meta?.accounts || [];
  let currentPreview = null;

  openDrawer({
    title: "Impor Mutasi CSV (3 Langkah Aman)",
    subtitle: "Pratinjau otomatis dengan kategori pintar dan anti data ganda (SHA-256).",
    html: `
      <div style="display:flex;justify-content:flex-end;margin-bottom:10px;">
        <a class="btn btn-subtle btn-xs" href="${escapeHtml(api.csvSampleUrl(state.asOfDate))}" download>Unduh Contoh CSV</a>
      </div>

      <form id="csv-upload-form">
        <div class="form-grid">
          <div class="field">
            <label for="csv-account">Akun Rekening / E-Wallet</label>
            <select id="csv-account" name="account_id" class="select">
              <option value="">(Tanpa Akun - khusus pengeluaran)</option>
              ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="csv-file">Pilih File CSV Mutasi</label>
            <input id="csv-file" name="file" type="file" accept=".csv,text/csv" class="input" />
          </div>
        </div>
        <div class="form-actions" style="justify-content:flex-start;">
          <button type="submit" class="btn btn-primary btn-sm">1. Pratinjau File CSV</button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-csv-use-sample">Coba Pakai Contoh CSV</button>
        </div>
      </form>

      <div id="csv-preview-slot" class="section-block"></div>
    `,
    onMount(panel) {
      const previewSlot = panel.querySelector("#csv-preview-slot");

      const renderPreviewResult = (pv) => {
        currentPreview = pv;
        const headerOpts = (selected) =>
          `<option value="">(Tidak dipetakan)</option>` +
          pv.headers
            .map((h) => `<option value="${escapeHtml(h)}" ${h === selected ? "selected" : ""}>${escapeHtml(h)}</option>`)
            .join("");

        const statusBadge = (st) => {
          if (st === "ready") return '<span class="badge badge-green">Siap</span>';
          if (st === "duplicate") return '<span class="badge badge-neutral">Ganda</span>';
          if (st === "closed_period") return '<span class="badge badge-yellow">Periode Tutup</span>';
          return '<span class="badge badge-red">Error</span>';
        };

        previewSlot.innerHTML = `
          <div class="grid-2" style="margin-bottom:14px;">
            <div class="metric-card"><div class="metric-label">Siap Disimpan</div><div class="kpi-value num text-pos">${pv.summary.ready_count}</div></div>
            <div class="metric-card"><div class="metric-label">Data Ganda</div><div class="kpi-value num">${pv.summary.duplicate_count}</div></div>
            <div class="metric-card"><div class="metric-label">Total Pengeluaran</div><div class="kpi-value num">${escapeHtml(pv.summary.total_ready_expense_formatted)}</div></div>
            <div class="metric-card"><div class="metric-label">Total Pemasukan</div><div class="kpi-value num text-pos">${escapeHtml(pv.summary.total_ready_income_formatted)}</div></div>
          </div>

          <details style="margin-bottom:14px;">
            <summary style="cursor:pointer;font-weight:700;font-size:var(--fs-body);color:var(--text-secondary);">
              2. Sesuaikan Pemetaan Kolom CSV (Opsional)
            </summary>
            <div class="form-grid" style="margin-top:10px;" id="csv-map-grid">
              <div class="field"><label>Kolom Tanggal</label><select class="select" data-map="date_col">${headerOpts(pv.mapping.date_col)}</select></div>
              <div class="field"><label>Kolom Keterangan</label><select class="select" data-map="description_col">${headerOpts(pv.mapping.description_col)}</select></div>
              <div class="field"><label>Kolom Nominal Tunggal</label><select class="select" data-map="amount_col">${headerOpts(pv.mapping.amount_col)}</select></div>
              <div class="field"><label>Kolom Debit (Keluar)</label><select class="select" data-map="debit_col">${headerOpts(pv.mapping.debit_col)}</select></div>
              <div class="field"><label>Kolom Kredit (Masuk)</label><select class="select" data-map="credit_col">${headerOpts(pv.mapping.credit_col)}</select></div>
              <div class="field"><label>Kolom Tipe (DB/CR)</label><select class="select" data-map="type_col">${headerOpts(pv.mapping.type_col)}</select></div>
            </div>
            <div class="form-actions" style="justify-content:flex-start;">
              <button type="button" class="btn btn-subtle btn-xs" id="btn-csv-remap">Terapkan Pemetaan</button>
            </div>
          </details>

          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Pilih</th>
                  <th>Status</th>
                  <th>Tanggal</th>
                  <th>Jenis</th>
                  <th>Keterangan</th>
                  <th>Kategori / Sumber</th>
                  <th class="text-right">Nominal</th>
                  <th>Catatan</th>
                </tr>
              </thead>
              <tbody>
                ${pv.rows
                  .map(
                    (r) => `
                  <tr>
                    <td>
                      <input type="checkbox" class="csv-row-chk" value="${r.row_number}" ${r.status === "ready" ? "checked" : "disabled"} />
                    </td>
                    <td>${statusBadge(r.status)}</td>
                    <td class="num">${escapeHtml(r.entry_date || "-")}</td>
                    <td>${r.kind === "income" ? "Pemasukan" : r.is_reward ? "Non-Harian" : "Pengeluaran"}</td>
                    <td>${escapeHtml(r.description)}</td>
                    <td>${escapeHtml(r.kind === "income" ? r.income_source : r.category_name || "-")}</td>
                    <td class="text-right num">${escapeHtml(r.amount_formatted)}</td>
                    <td class="text-muted">${escapeHtml(r.message)}</td>
                  </tr>
                `
                  )
                  .join("")}
              </tbody>
            </table>
          </div>

          <div class="form-actions">
            <button type="button" class="btn btn-primary" id="btn-csv-commit" ${pv.summary.ready_count === 0 ? "disabled" : ""}>
              3. Simpan ${pv.summary.ready_count} Baris ke Database
            </button>
          </div>
        `;

        previewSlot.querySelector("#btn-csv-remap")?.addEventListener("click", async () => {
          const fd = new FormData();
          fd.append("csv_content", currentPreview.csv_content);
          const accVal = panel.querySelector("#csv-account").value;
          if (accVal) fd.append("account_id", accVal);
          previewSlot.querySelectorAll("[data-map]").forEach((sel) => {
            if (sel.value) fd.append(sel.dataset.map, sel.value);
          });
          try {
            const updated = await api.previewCsv(fd);
            renderPreviewResult(updated);
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
        });

        previewSlot.querySelector("#btn-csv-commit")?.addEventListener("click", async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          const selectedRows = Array.from(previewSlot.querySelectorAll(".csv-row-chk:checked")).map((el) =>
            Number(el.value)
          );
          try {
            const res = await api.commitCsv({
              csv_content: currentPreview.csv_content,
              account_id: currentPreview.account_id,
              ...currentPreview.mapping,
              selected_row_numbers: selectedRows,
            });
            showToast(res.message, { type: "success" });
            closeDrawer();
            if (typeof onSaved === "function") await onSaved();
          } catch (err) {
            showToast(err.message, { type: "error" });
            btn.disabled = false;
          }
        });
      };

      panel.querySelector("#csv-upload-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fileInput = panel.querySelector("#csv-file");
        if (!fileInput.files || !fileInput.files[0]) {
          showToast("Pilih file CSV dulu, atau klik 'Coba Pakai Contoh CSV'.", { type: "error" });
          return;
        }
        const fd = new FormData();
        fd.append("file", fileInput.files[0]);
        const accVal = panel.querySelector("#csv-account").value;
        if (accVal) fd.append("account_id", accVal);
        try {
          const pv = await api.previewCsv(fd);
          renderPreviewResult(pv);
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });

      panel.querySelector("#btn-csv-use-sample").addEventListener("click", async () => {
        const fd = new FormData();
        fd.append("use_sample", "true");
        fd.append("reference_date", state.asOfDate);
        const accVal = panel.querySelector("#csv-account").value;
        if (accVal) fd.append("account_id", accVal);
        try {
          const pv = await api.previewCsv(fd);
          renderPreviewResult(pv);
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    },
  });
}
