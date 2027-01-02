/* Drawer Cepat Dompet: Catat Pemasukan, Transfer (Tambah & Edit), & Mutasi Rekening Bergaya m-Banking */

import { api } from "../api.js";
import {
  bindInlineCategorySelects,
  renderInlineCategorySelectHtml,
} from "./categoryDrawer.js";
import { openDebtFormDrawer } from "./debtLedger.js";
import { openTransactionEditor } from "./editors.js";
import { openSplitBillEditor } from "./quickAddModal.js";
import {
  applyPrivacyMask,
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  getLocalTodayIso,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

const CUSTOM_INCOME_SOURCE_VALUE = "__custom__";

const MUTATION_TYPE_LABELS = [
  { value: "all", label: "Semua Mutasi" },
  { value: "expense", label: "Pengeluaran Harian" },
  { value: "reward", label: "Reward" },
  { value: "income", label: "Pemasukan" },
  { value: "transfer", label: "Transfer" },
  { value: "locked", label: "Non-Harian" },
  { value: "settlement", label: "Utang & Piutang" },
  { value: "wealth", label: "Kekayaan & Target" },
  { value: "reconciliation", label: "Samakan dengan Bank" },
  { value: "automation", label: "Bunga / Admin" },
];

export function openIncomeDrawer({
  accounts = [],
  incomeSources = null,
  defaultAccountId = null,
  income = null,
  state = {},
  onSaved = null,
} = {}) {
  const incomeId = income?.id ?? income?.entity_id ?? null;
  const isEdit = Boolean(income && incomeId);
  const activeAccounts = accounts.filter((a) => a.is_active !== false);
  const selectableAccounts = [...activeAccounts];
  if (isEdit && income.account_id && !selectableAccounts.some((a) => Number(a.id) === Number(income.account_id))) {
    const existingAcc = accounts.find((a) => Number(a.id) === Number(income.account_id));
    if (existingAcc) {
      selectableAccounts.push(existingAcc);
    } else {
      selectableAccounts.push({
        id: income.account_id,
        name: income.account_name || `Akun #${income.account_id}`,
        current_balance_formatted: "Nonaktif",
      });
    }
  }
  const baseSources = incomeSources || state.meta?.income_sources || [
    "Gaji Bulanan",
    "Bonus & Tunjangan",
    "Freelance & Proyek",
    "Investasi & Dividen",
    "Pengembalian / Cashback",
    "Lainnya",
  ];
  const existingSource = isEdit ? String(income.source || "").trim() : "";
  const isCustomInitial = Boolean(isEdit && existingSource && !baseSources.includes(existingSource));
  const defaultDate = isEdit
    ? income.entry_date || income.transaction_date || state.asOfDate || getLocalTodayIso()
    : state.asOfDate || getLocalTodayIso();
  const selectedAccId = isEdit ? income.account_id : defaultAccountId;

  openDrawer({
    title: isEdit ? "Edit Pemasukan" : "Catat Pemasukan",
    subtitle: isEdit
      ? "Perubahan nominal, tanggal, atau dompet tujuan akan langsung menghitung ulang saldo rekening."
      : "Menambah saldo rekening tujuan tanpa mengubah target budget bulanan.",
    html: `
      ${
        selectableAccounts.length === 0
          ? '<div class="callout">Tambahkan minimal satu rekening aktif terlebih dahulu.</div>'
          : `
        <form id="drawer-income-form">
          <div class="form-grid">
            <div class="field">
              <label for="inc-d-acc">Akun Tujuan</label>
              <select id="inc-d-acc" name="account_id" class="select" required>
                ${selectableAccounts
                  .map(
                    (a) =>
                      `<option value="${a.id}" ${Number(selectedAccId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="field">
              <label for="inc-d-date">Tanggal</label>
              <input id="inc-d-date" name="entry_date" type="date" class="input" value="${escapeHtml(defaultDate)}" required />
            </div>
            <div class="field">
              <label for="inc-d-amount">Nominal (Rp)</label>
              <input id="inc-d-amount" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(isEdit ? formatNominalInputValue(income.amount) : "")}" placeholder="Contoh: 5.000.000" required />
            </div>
            <div class="field">
              <label for="inc-d-source">Sumber Pemasukan</label>
              <select id="inc-d-source" name="source_preset" class="select">
                ${baseSources
                  .map(
                    (s) =>
                      `<option value="${escapeHtml(s)}" ${!isCustomInitial && isEdit && existingSource === s ? "selected" : ""}>${escapeHtml(s)}</option>`
                  )
                  .join("")}
                <option value="${CUSTOM_INCOME_SOURCE_VALUE}" ${isCustomInitial ? "selected" : ""}>Tulis sumber sendiri...</option>
              </select>
            </div>
            <div class="field field-full" id="inc-d-source-custom-wrap" ${isCustomInitial ? "" : "hidden"}>
              <label for="inc-d-source-custom">Nama Sumber Kustom</label>
              <input id="inc-d-source-custom" name="source_custom" type="text" class="input" value="${escapeHtml(isCustomInitial ? existingSource : "")}" placeholder="Contoh: Jual Barang Bekas, Royalti, Hadiah" ${isCustomInitial ? "required" : ""} />
            </div>
            <div class="field field-full">
              <label for="inc-d-notes">Catatan (Opsional)</label>
              <input id="inc-d-notes" name="notes" type="text" class="input" value="${escapeHtml(isEdit ? income.notes || "" : "")}" placeholder="Contoh: Gaji bulan Desember" />
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
            <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Simpan Pemasukan"}</button>
          </div>
        </form>
      `
      }
    `,
    onMount(bodyEl) {
      const sourceSelect = bodyEl.querySelector("#inc-d-source");
      const customWrap = bodyEl.querySelector("#inc-d-source-custom-wrap");
      const customInput = bodyEl.querySelector("#inc-d-source-custom");

      const syncCustomSourceField = ({ focus = false } = {}) => {
        const isCustom = sourceSelect?.value === CUSTOM_INCOME_SOURCE_VALUE;
        if (customWrap) customWrap.hidden = !isCustom;
        if (customInput) {
          customInput.required = isCustom;
          if (isCustom && focus) customInput.focus();
        }
      };

      sourceSelect?.addEventListener("change", () => syncCustomSourceField({ focus: true }));
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      if (isPrivacyMode()) {
        applyPrivacyMask(bodyEl);
      }
      bodyEl.querySelector("#drawer-income-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const amt = parseNominal(fd.get("amount"));
        if (!amt || amt <= 0) {
          showToast("Nominal pemasukan wajib lebih dari Rp0.", { type: "error" });
          return;
        }
        const presetVal = String(fd.get("source_preset") || "");
        const resolvedSource =
          presetVal === CUSTOM_INCOME_SOURCE_VALUE
            ? String(fd.get("source_custom") || "").trim()
            : presetVal.trim();
        if (!resolvedSource) {
          showToast("Tulis nama sumber pemasukan dulu ya.", { type: "error" });
          customInput?.focus();
          return;
        }
        btn.disabled = true;
        try {
          const payload = {
            account_id: Number(fd.get("account_id")),
            entry_date: String(fd.get("entry_date") || defaultDate),
            amount: amt,
            source: resolvedSource,
            notes: String(fd.get("notes") || "").trim(),
          };
          const res = isEdit
            ? await api.updateIncome(incomeId, payload)
            : await api.createIncome(payload);
          showToast(res.message || (isEdit ? "Pemasukan diperbarui." : "Pemasukan berhasil dicatat."), { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved(res);
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

export function openTransferDrawer({
  accounts = [],
  transfer = null,
  defaultFromId = null,
  state = {},
  onSaved = null,
} = {}) {
  const isEdit = Boolean(transfer);
  const activeAccounts = accounts.filter((a) => a.is_active !== false);
  const defaultDate = transfer?.transfer_date || state.asOfDate || getLocalTodayIso();
  const fromId = transfer?.from_account_id ?? defaultFromId ?? activeAccounts[0]?.id ?? "";
  const toId =
    transfer?.to_account_id ??
    (activeAccounts.find((a) => Number(a.id) !== Number(fromId))?.id || activeAccounts[0]?.id || "");

  openDrawer({
    title: isEdit ? "Edit Transfer Antar Dompet" : "Transfer Antar Dompet",
    subtitle: "Pokok transfer memindahkan saldo antar dompet tanpa mengganggu budget harian.",
    html: `
      ${
        activeAccounts.length < 2
          ? '<div class="callout">Buat minimal dua rekening aktif agar bisa melakukan transfer antar dompet.</div>'
          : `
        <form id="drawer-transfer-form">
          <div class="form-grid">
            <div class="field">
              <label for="tr-d-from">Dari Akun</label>
              <select id="tr-d-from" name="from_account_id" class="select" required>
                ${activeAccounts
                  .map(
                    (a) =>
                      `<option value="${a.id}" ${Number(fromId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="field">
              <label for="tr-d-to">Ke Akun</label>
              <select id="tr-d-to" name="to_account_id" class="select" required>
                ${activeAccounts
                  .map(
                    (a) =>
                      `<option value="${a.id}" ${Number(toId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="field">
              <label for="tr-d-date">Tanggal Transfer</label>
              <input id="tr-d-date" name="transfer_date" type="date" class="input" value="${escapeHtml(defaultDate)}" required />
            </div>
            <div class="field">
              <label for="tr-d-amount">Nominal Transfer (Rp)</label>
              <input id="tr-d-amount" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(transfer ? formatNominalInputValue(transfer.amount) : "")}" placeholder="Contoh: 500.000" required />
            </div>
            <div class="field">
              <label for="tr-d-fee">Biaya Admin Transfer (Rp)</label>
              <input id="tr-d-fee" name="fee_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(transfer && transfer.fee_amount > 0 ? formatNominalInputValue(transfer.fee_amount) : "")}" placeholder="Opsional: 2.500" />
            </div>
            <div class="field">
              <label for="tr-d-notes">Catatan</label>
              <input id="tr-d-notes" name="notes" type="text" class="input" value="${escapeHtml(transfer?.notes || "")}" placeholder="Contoh: Top up SeaBank" />
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
            <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Catat Transfer"}</button>
          </div>
        </form>
      `
      }
    `,
    onMount(bodyEl) {
      if (isPrivacyMode()) {
        applyPrivacyMask(bodyEl);
      }
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-transfer-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const fromAcc = Number(fd.get("from_account_id"));
        const toAcc = Number(fd.get("to_account_id"));
        if (fromAcc === toAcc) {
          showToast("Akun asal dan tujuan transfer tidak boleh sama.", { type: "error" });
          return;
        }
        const amt = parseNominal(fd.get("amount"));
        const fee = parseNominal(fd.get("fee_amount")) ?? 0;
        if (!amt || amt <= 0) {
          showToast("Nominal transfer harus lebih dari Rp0.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const payload = {
            from_account_id: fromAcc,
            to_account_id: toAcc,
            transfer_date: String(fd.get("transfer_date") || defaultDate),
            amount: amt,
            fee_amount: fee,
            notes: String(fd.get("notes") || "").trim(),
          };
          const res = isEdit
            ? await api.updateTransfer(transfer.id, payload)
            : await api.createTransfer(payload);
          showToast(res.message || "Transfer tersimpan.", { type: "success" });
          closeDrawer();
          if (typeof onSaved === "function") await onSaved(res);
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}

export async function openAccountMutationsDrawer({
  accountId,
  app,
  initialMonthFilter = true,
  onOpenReconcile = null,
  onOpenAutomation = null,
  onMutated = null,
} = {}) {
  const { state } = app;
  let usePeriod = initialMonthFilter;
  let mutType = "all";

  const refreshUnderlying = async () => {
    if (typeof onMutated === "function") {
      await onMutated();
    } else {
      await app.refreshAll();
    }
  };

  const renderContent = async () => {
    const res = await api.getAccountMutations(accountId, {
      year: usePeriod ? state.year : undefined,
      month: usePeriod ? state.month : undefined,
      mutation_type: mutType,
      as_of_date: state.asOfDate,
    });
    const acc = res.account;
    const sum = res.summary || {};
    const mutations = Array.isArray(res.mutations) ? res.mutations : [];
    const orphanCount = Number(res.orphan_count || 0);
    const activeAccounts = (state.meta?.accounts || []).filter((a) => a.is_active !== false);

    openDrawer({
      title: `Mutasi Rekening: ${acc.name}`,
      subtitle: `${acc.account_type_label} | Saldo saat ini ${acc.current_balance_formatted}`,
      html: `
        <div class="mutasi-hero-box">
          <div>
            <div class="metric-label">Saldo Asli Rekening</div>
            <div class="mutasi-hero-bal num">${escapeHtml(acc.current_balance_formatted)}</div>
            ${
              Number(res.locked_amount || 0) > 0
                ? `<div class="wallet-lock-split num" style="margin-top:6px;">
                    <span>Terkunci ${escapeHtml(res.locked_amount_formatted)}</span>
                    <span class="sep">|</span>
                    <span class="${Number(res.free_amount || 0) < 0 ? "text-neg" : "text-pos"}">Bebas ${escapeHtml(res.free_amount_formatted)}</span>
                  </div>`
                : `<div class="text-muted" style="font-size:0.75rem;margin-top:4px;">Tidak ada catatan Non-Harian yang tertaut</div>`
            }
          </div>
          <div class="mutasi-quick-actions">
            <button type="button" class="btn btn-primary btn-xs" id="mut-qa-income">+ Pemasukan</button>
            <button type="button" class="btn btn-subtle btn-xs" id="mut-qa-transfer">Transfer</button>
            <button type="button" class="btn btn-subtle btn-xs" id="mut-qa-reconcile">Samakan dengan Bank</button>
            <button type="button" class="btn btn-subtle btn-xs" id="mut-qa-auto">Atur Bunga/Admin</button>
          </div>
        </div>

        ${
          orphanCount > 0
            ? `<div class="callout" style="margin-bottom:12px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;border-color:rgba(217,119,6,0.35);background:rgba(254,243,199,0.55);">
                <div style="min-width:200px;font-size:0.8rem;">
                  <strong>${orphanCount} data sisa Split Bill (${escapeHtml(res.orphan_total_formatted || "Rp0")}) masih memotong rekening ini.</strong>
                  <div class="text-muted">Transaksi induknya sudah dihapus sebelumnya. Bersihkan agar saldo kembali akurat.</div>
                </div>
                <button type="button" class="btn btn-danger-soft btn-xs" id="mut-btn-clean-orphans">Bersihkan Data Sisa</button>
              </div>`
            : ""
        }

        <div class="mutasi-filter-bar">
          <select id="mut-period-select" class="select" aria-label="Filter periode mutasi">
            <option value="month" ${usePeriod ? "selected" : ""}>Bulan Ini (${state.month}/${state.year})</option>
            <option value="all" ${!usePeriod ? "selected" : ""}>Semua Bulan</option>
          </select>
          <select id="mut-type-select" class="select" aria-label="Filter jenis mutasi">
            ${MUTATION_TYPE_LABELS.map(
              (m) => `<option value="${m.value}" ${mutType === m.value ? "selected" : ""}>${escapeHtml(m.label)}</option>`
            ).join("")}
          </select>
        </div>

        <div class="grid-3 mutasi-summary-grid" style="margin-bottom:10px;">
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Kas Masuk</div>
            <div class="num text-pos" style="font-weight:800;font-size:0.95rem;">+${escapeHtml(sum.total_in_formatted || "Rp0")}</div>
          </div>
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Kas Keluar</div>
            <div class="num text-neg" style="font-weight:800;font-size:0.95rem;">-${escapeHtml(sum.total_out_formatted || "Rp0")}</div>
          </div>
          <div class="metric-card" style="padding:10px 12px;">
            <div class="metric-label">Perubahan Bersih</div>
            <div class="num" style="font-weight:800;font-size:0.95rem;">${escapeHtml(sum.net_change_formatted || "Rp0")}</div>
          </div>
        </div>
        ${
          sum.opening_balance_formatted !== undefined || sum.closing_balance_formatted !== undefined
            ? `<div class="text-muted num" style="font-size:0.75rem;margin-bottom:14px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <span>Saldo Awal Periode: <strong>${escapeHtml(sum.opening_balance_formatted || acc.initial_balance_formatted)}</strong></span>
                <span>Saldo Akhir: <strong>${escapeHtml(sum.closing_balance_formatted || acc.current_balance_formatted)}</strong></span>
              </div>`
            : ""
        }

        <h3 style="margin-bottom:8px;">Arus Mutasi Kronologis (${mutations.length})</h3>
        ${
          mutations.length
            ? `<div class="list-stack mutasi-list">
                ${mutations
                  .map((m, idx) => {
                    const deltaNum = Number(m.delta_amount || 0);
                    const isPos = deltaNum > 0;
                    const amtCls = deltaNum > 0 ? "text-pos" : deltaNum < 0 ? "text-neg" : "text-muted";
                    const badgeHtml =
                      m.entity_type === "transaction" && m.editable && !m.split_bill_id
                        ? renderInlineCategorySelectHtml({
                            txId: m.entity_id,
                            categoryId: m.category_id,
                            categoryName: m.category_name || m.badge,
                            categories: state.meta?.categories || [],
                            compact: true,
                          })
                        : `<span class="badge ${m.is_orphan ? "badge-amber" : isPos ? "badge-green" : m.kind === "transfer" ? "badge-neutral" : "badge-teal"}">${escapeHtml(m.badge)}</span>`;
                    return `
                  <div class="list-row mutasi-row" data-mut-idx="${idx}">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(m.title)}</span>
                        ${badgeHtml}
                        ${
                          m.entity_type === "transaction" && (m.locked_pocket_id || m.kind === "locked")
                            ? `<span class="badge badge-neutral">Pos: ${escapeHtml(m.locked_pocket_name || "Terkunci")}</span>`
                            : ""
                        }
                        ${m.split_bill_id && !m.is_orphan ? '<span class="badge badge-teal">Split Bill</span>' : ""}
                      </div>
                      <div class="list-row-sub">
                        ${escapeHtml(m.date_label)} | ${escapeHtml(m.subtitle)} | <strong class="num">Saldo ${escapeHtml(m.running_balance_formatted)}</strong>
                      </div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount num ${amtCls}">${escapeHtml(m.delta_formatted)}</span>
                      ${
                        m.editable || m.deletable
                          ? `<div class="row-actions">
                              ${m.editable ? `<button type="button" class="btn btn-subtle btn-xs" data-mut-edit="${idx}" aria-label="Edit ${escapeHtml(m.title)}">Edit</button>` : ""}
                              ${m.deletable ? `<button type="button" class="btn btn-danger-soft btn-xs" data-mut-del="${idx}" aria-label="Hapus ${escapeHtml(m.title)}">Hapus</button>` : ""}
                            </div>`
                          : ""
                      }
                    </div>
                  </div>
                `;
                  })
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:22px 14px;">
                <h3>Belum ada mutasi di filter ini</h3>
                <p>Coba ubah filter ke Semua Bulan atau catat pemasukan / transfer pertama rekening ini.</p>
              </div>`
        }
      `,
      onMount(bodyEl) {
        if (isPrivacyMode()) {
          applyPrivacyMask(bodyEl);
        }
        bindInlineCategorySelects(bodyEl, {
          app,
          onUpdated: async () => {
            await refreshUnderlying();
            await renderContent();
          },
        });
        bodyEl.querySelector("#mut-btn-clean-orphans")?.addEventListener("click", async () => {
          const ok = await confirmDialog({
            title: "Bersihkan Data Sisa Split Bill?",
            message: `${orphanCount} catatan Utang & Piutang sisa (${res.orphan_total_formatted || "Rp0"}) di rekening ${acc.name} akan dihapus dan saldo otomatis dipulihkan.`,
            okLabel: "Bersihkan",
            danger: true,
          });
          if (!ok) return;
          try {
            const cleanRes = await api.cleanupOrphanReimbursements({ account_id: accountId });
            showToast(cleanRes.message || "Data sisa dibersihkan.", { type: "success" });
            await refreshUnderlying();
            await renderContent();
          } catch (err) {
            showToast(err.message || "Gagal membersihkan data sisa.", { type: "error" });
          }
        });
        bodyEl.querySelector("#mut-period-select")?.addEventListener("change", async (ev) => {
          usePeriod = ev.target.value === "month";
          await renderContent();
        });
        bodyEl.querySelector("#mut-type-select")?.addEventListener("change", async (ev) => {
          mutType = ev.target.value;
          await renderContent();
        });

        bodyEl.querySelector("#mut-qa-income")?.addEventListener("click", () => {
          openIncomeDrawer({
            accounts: state.meta?.accounts || activeAccounts,
            defaultAccountId: acc.id,
            state,
            onSaved: async () => {
              await refreshUnderlying();
              await renderContent();
            },
          });
        });

        bodyEl.querySelector("#mut-qa-transfer")?.addEventListener("click", () => {
          openTransferDrawer({
            accounts: activeAccounts,
            defaultFromId: acc.id,
            state,
            onSaved: async () => {
              await refreshUnderlying();
              await renderContent();
            },
          });
        });

        bodyEl.querySelector("#mut-qa-reconcile")?.addEventListener("click", () => {
          if (typeof onOpenReconcile === "function") {
            closeDrawer();
            onOpenReconcile(acc.id);
          } else {
            app.navigate("wallets", { walletSubTab: "reconcile", reconcileAccountId: acc.id });
          }
        });

        bodyEl.querySelector("#mut-qa-auto")?.addEventListener("click", () => {
          if (typeof onOpenAutomation === "function") {
            onOpenAutomation(acc);
          }
        });

        bodyEl.querySelectorAll("[data-mut-edit]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const m = mutations[Number(btn.dataset.mutEdit)];
            if (!m) return;
            if (m.entity_type === "transaction") {
              if (m.split_bill_id) {
                await openSplitBillEditor(m.split_bill_id, {
                  app,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
                return;
              }
              const txRes = await api.listTransactions({
                year: Number(m.date.slice(0, 4)),
                month: Number(m.date.slice(5, 7)),
                as_of_date: state.asOfDate,
              });
              const found = (txRes.items || []).find(
                (x) => x.entity_type === "transaction" && Number(x.id) === Number(m.entity_id)
              );
              if (found && found.split_bill_id) {
                await openSplitBillEditor(found.split_bill_id, {
                  app,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
              } else {
                const txFallback = found || {
                  id: m.entity_id,
                  transaction_date: m.date,
                  date_label: m.date_label,
                  amount: m.amount ?? Math.abs(Number(m.delta_amount || 0)),
                  amount_formatted: formatRupiah(m.amount ?? Math.abs(Number(m.delta_amount || 0))),
                  category_id: m.category_id ?? null,
                  category_name: m.category_name || "Tanpa Kategori",
                  account_id: m.account_id ?? acc.id,
                  account_name: acc.name,
                  locked_pocket_id: m.locked_pocket_id ?? null,
                  locked_pocket_name: m.locked_pocket_name || "",
                  description: m.description || m.title || "",
                  is_reward: Boolean(m.is_reward),
                  is_complete: m.is_complete !== false,
                };
                openTransactionEditor(txFallback, {
                  state,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
              }
            } else if (m.entity_type === "income") {
              const wRes = await api.getWallets({
                year: Number(m.date.slice(0, 4)),
                month: Number(m.date.slice(5, 7)),
                as_of_date: state.asOfDate,
              });
              const inc = (wRes.incomes || []).find((i) => Number(i.id) === Number(m.entity_id)) || {
                id: m.entity_id,
                account_id: m.account_id ?? acc.id,
                account_name: acc.name,
                entry_date: m.entry_date || m.date,
                amount: m.amount ?? Math.abs(Number(m.delta_amount || 0)),
                source: m.source || "Lainnya",
                notes: m.notes || "",
              };
              openIncomeDrawer({
                accounts: wRes.accounts || state.meta?.accounts || activeAccounts,
                income: inc,
                state,
                onSaved: async () => {
                  await refreshUnderlying();
                  await renderContent();
                },
              });
            } else if (m.entity_type === "reimbursement") {
              if (m.split_bill_id && !m.is_orphan) {
                await openSplitBillEditor(m.split_bill_id, {
                  app,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
                return;
              }
              const rRes = await api.listReimbursements();
              const reimb = (rRes.items || []).find((r) => r.id === m.entity_id);
              if (reimb) {
                openDebtFormDrawer({
                  state,
                  accounts: rRes.accounts || activeAccounts,
                  categories: state.meta?.categories || [],
                  knownPeople: rRes.known_people || state.meta?.known_people || [],
                  profiles: rRes.profiles || [],
                  editItem: reimb,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
              }
            } else if (m.entity_type === "transfer") {
              const wRes = await api.getWallets({
                year: Number(m.date.slice(0, 4)),
                month: Number(m.date.slice(5, 7)),
                as_of_date: state.asOfDate,
              });
              const tr = (wRes.transfers || []).find((t) => t.id === m.entity_id);
              if (tr) {
                openTransferDrawer({
                  accounts: activeAccounts,
                  transfer: tr,
                  state,
                  onSaved: async () => {
                    await refreshUnderlying();
                    await renderContent();
                  },
                });
              }
            }
          });
        });

        bodyEl.querySelectorAll("[data-mut-del]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const m = mutations[Number(btn.dataset.mutDel)];
            if (!m) return;
            const isLiveSplitBill =
              (m.entity_type === "transaction" || m.entity_type === "reimbursement") &&
              Boolean(m.split_bill_id) &&
              !m.is_orphan;
            const ok = await confirmDialog({
              title: isLiveSplitBill ? "Hapus Split Bill ini beserta seluruh Utang & Piutang?" : `Hapus ${m.badge}?`,
              message: isLiveSplitBill
                ? "Induk Split Bill, porsi pengeluaran pribadi, seluruh catatan Utang & Piutang teman, dan semua jejak mutasinya akan dihapus tuntas."
                : "Saldo rekening terkait akan otomatis dihitung ulang.",
              okLabel: "Hapus",
              danger: true,
            });
            if (!ok) return;
            try {
              if (m.entity_type === "transaction") {
                await api.deleteTransaction(m.entity_id);
              } else if (m.entity_type === "income") {
                const delRes = await api.deleteIncome(m.entity_id);
                showToast(delRes.message || "Pemasukan dihapus & saldo diperbarui.", {
                  type: "success",
                  actionLabel: "Urungkan",
                  onAction: async () => {
                    await api.restoreIncome(m.entity_id);
                    await refreshUnderlying();
                    await renderContent();
                    showToast("Pemasukan dipulihkan kembali.", { type: "success" });
                  },
                });
                await refreshUnderlying();
                await renderContent();
                return;
              } else if (m.entity_type === "transfer") {
                await api.deleteTransfer(m.entity_id);
              } else if (m.entity_type === "reconciliation") {
                await api.deleteReconciliation(m.entity_id);
              } else if (m.entity_type === "automation_log") {
                await api.deleteAutomationLog(m.entity_id);
              } else if (m.entity_type === "reimbursement") {
                if (m.split_bill_id && !m.is_orphan) {
                  await api.deleteSplitBill(m.split_bill_id);
                } else {
                  await api.deleteReimbursement(m.entity_id);
                }
              } else if (m.entity_type === "reimbursement_payment") {
                await api.deleteReimbursementPayment(m.parent_id, m.entity_id);
              } else if (m.entity_type === "wealth_liability_payment") {
                await api.deleteWealthLiabilityPayment(m.entity_id);
              }
              showToast("Mutasi dihapus & saldo diperbarui.", { type: "success" });
              await refreshUnderlying();
              await renderContent();
            } catch (err) {
              showToast(err.message, { type: "error" });
            }
          });
        });
      },
    });
  };

  await renderContent();
}
