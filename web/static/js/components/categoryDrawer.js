/* Komponen Drawer Rincian Kategori & Dropdown Ganti Kategori 1-Klik + Kamus Keyword */

import { api } from "../api.js";
import { openTransactionEditor } from "./editors.js";
import {
  applyPrivacyMask,
  confirmDialog,
  escapeHtml,
  isPrivacyMode,
  openDrawer,
  showToast,
} from "../utils.js";

export function renderInlineCategorySelectHtml({
  txId,
  categoryId,
  categoryName = "",
  categories = [],
  disabled = false,
  compact = false,
}) {
  if (!txId || !Array.isArray(categories) || categories.length === 0) {
    return `<span class="badge badge-neutral">${escapeHtml(categoryName || "Tanpa Kategori")}</span>`;
  }

  const options = [];
  let hasCurrent = false;
  for (const c of categories) {
    if (!c || c.id === null || c.id === undefined) continue;
    const isSel = Number(c.id) === Number(categoryId);
    if (isSel) hasCurrent = true;
    options.push(
      `<option value="${c.id}" ${isSel ? "selected" : ""}>${escapeHtml(c.name)}</option>`
    );
  }
  if (!hasCurrent && categoryId) {
    options.unshift(
      `<option value="${categoryId}" selected>${escapeHtml(categoryName || "Kategori")}</option>`
    );
  }

  return `
    <select
      class="cat-inline-select ${compact ? "is-compact" : ""}"
      data-cat-patch-tx="${txId}"
      data-prev-cat-id="${categoryId ?? ""}"
      aria-label="Ganti kategori transaksi"
      title="Ganti kategori 1-klik"
      ${disabled ? "disabled" : ""}
    >${options.join("")}</select>
  `;
}

export function bindInlineCategorySelects(rootEl, { app, onUpdated = null } = {}) {
  if (!rootEl) return;
  rootEl.querySelectorAll("[data-cat-patch-tx]").forEach((sel) => {
    sel.addEventListener("click", (ev) => ev.stopPropagation());
    sel.addEventListener("change", async () => {
      const txId = Number(sel.dataset.catPatchTx);
      const nextCatId = Number(sel.value);
      const prevCatId = sel.dataset.prevCatId || "";
      if (!txId || !nextCatId) return;

      sel.disabled = true;
      try {
        const res = await api.patchTransactionCategory(txId, nextCatId);
        sel.dataset.prevCatId = String(nextCatId);
        const suggestedKw = res.suggested_keyword;
        if (suggestedKw) {
          showToast(res.message || "Kategori diperbarui.", {
            type: "success",
            duration: 7000,
            actionLabel: `Ingat "${suggestedKw}" -> ${res.category_name}?`,
            onAction: async () => {
              try {
                const kwRes = await api.saveCategoryKeyword({
                  keyword: suggestedKw,
                  category_id: nextCatId,
                });
                showToast(kwRes.message || "Aturan Kamus Keyword tersimpan.", { type: "success" });
                if (typeof app?.refreshMeta === "function") {
                  await app.refreshMeta();
                }
              } catch (kwErr) {
                showToast(kwErr.message || "Gagal menyimpan keyword.", { type: "error" });
              }
            },
          });
        } else {
          showToast(res.message || "Kategori diperbarui.", { type: "success" });
        }

        if (typeof onUpdated === "function") {
          await onUpdated(res);
        } else if (typeof app?.refreshAll === "function") {
          await app.refreshAll();
        }
      } catch (err) {
        if (prevCatId) sel.value = prevCatId;
        showToast(err.message || "Gagal mengganti kategori.", { type: "error" });
      } finally {
        sel.disabled = false;
      }
    });
  });
}

export async function openCategoryDetailDrawer({
  categoryId,
  app,
  year = null,
  month = null,
  scope = "period",
  onMutated = null,
} = {}) {
  if (!categoryId || !app) return;
  const { state } = app;
  const targetYear = year || state.year;
  const targetMonth = month || state.month;
  const cleanScope = scope === "all" ? "all" : "period";

  const notifyParent = async () => {
    if (typeof onMutated === "function") {
      await onMutated();
    } else if (typeof app.refreshAll === "function") {
      await app.refreshAll();
    }
  };

  const renderDrawerContent = async () => {
    const detail = await api.getCategoryDetail(categoryId, {
      year: targetYear,
      month: targetMonth,
      as_of_date: state.asOfDate,
      scope: cleanScope,
    });
    const cat = detail.category || {};
    const txs = Array.isArray(detail.transactions) ? detail.transactions : [];
    const activeCategories = state.meta?.categories || [];
    const isAllScope = detail.scope === "all" || cleanScope === "all";

    const pctTargetLabel = isAllScope
      ? "Gabungan seluruh periode"
      : detail.pct_of_target !== null && detail.pct_of_target !== undefined
        ? `${Number(detail.pct_of_target).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% dari target`
        : `${Number(detail.pct_of_monthly_budget || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}% dari total budget`;

    const targetBoxSub = isAllScope
      ? "Lintas semua periode"
      : cat.budget_scope === "special"
        ? detail.allocated_amount > 0
          ? `Batas Non-Harian (${detail.allocated_amount_formatted})`
          : "Fleksibel (tanpa batas kaku)"
        : detail.allocated_amount > 0
          ? `Target ${detail.allocated_amount_formatted} (${Number(detail.allocated_percentage || 0).toLocaleString("id-ID", { maximumFractionDigits: 1 })}%)`
          : "Belum ada batas rencana";

    openDrawer({
      title: `Rincian Kategori: ${cat.name || "Kategori"}`,
      subtitle: `${detail.month_label} | ${detail.tx_count} transaksi`,
      html: `
        <div class="cat-drawer-stats">
          <div class="compact-stat-box">
            <div class="compact-stat-label">${isAllScope ? "Total Terpakai" : "Terpakai Periode Ini"}</div>
            <div class="compact-stat-value">${escapeHtml(detail.operational_spent_formatted || "Rp0")}</div>
            <div class="compact-stat-sub">${escapeHtml(pctTargetLabel)}</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Rencana Budget</div>
            <div class="compact-stat-value">${escapeHtml(isAllScope ? "-" : detail.allocated_amount > 0 ? detail.allocated_amount_formatted : cat.budget_scope === "special" ? "Fleksibel" : "-")}</div>
            <div class="compact-stat-sub">${escapeHtml(targetBoxSub)}</div>
          </div>
          <div class="compact-stat-box">
            <div class="compact-stat-label">Rata-rata / Terbesar</div>
            <div class="compact-stat-value">${escapeHtml(detail.avg_amount_formatted || "Rp0")}</div>
            <div class="compact-stat-sub">Maks: <span class="nowrap-val">${escapeHtml(detail.max_amount_formatted || "Rp0")}</span></div>
          </div>
        </div>

        <div class="card-title-row" style="margin-bottom:8px;">
          <h3>Daftar Transaksi (${txs.length})</h3>
          <span class="text-muted" style="font-size:0.75rem;">Ubah kategori langsung dari badge dropdown.</span>
        </div>

        ${
          txs.length
            ? `<div class="list-stack" id="cat-drawer-tx-list">
                ${txs
                  .map((tx) => {
                    const extraBadge = tx.locked_pocket_id
                      ? `<span class="badge badge-teal">Pos: ${escapeHtml(tx.locked_pocket_name || "Terkunci")}</span>`
                      : tx.is_reward || tx.category_budget_scope === "special" || tx.is_special_budget
                        ? `<span class="badge badge-terracotta">Non-Harian</span>`
                        : "";
                    return `
                  <div class="list-row" data-cat-tx-id="${tx.id}" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">
                        <span>${escapeHtml(tx.description || tx.category_name || "Pengeluaran")}</span>
                        ${extraBadge}
                        ${renderInlineCategorySelectHtml({
                          txId: tx.id,
                          categoryId: tx.category_id,
                          categoryName: tx.category_name,
                          categories: activeCategories,
                          compact: true,
                        })}
                      </div>
                      <div class="list-row-sub">
                        ${escapeHtml(tx.date_label || tx.transaction_date)}${tx.account_name ? ` | ${escapeHtml(tx.account_name)}` : ""}
                      </div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount num text-neg">-${escapeHtml(tx.amount_formatted)}</span>
                      <div class="row-actions">
                        <button type="button" class="btn btn-subtle btn-xs" data-cd-edit="${tx.id}">Edit</button>
                        <button type="button" class="btn btn-danger-soft btn-xs" data-cd-del="${tx.id}">Hapus</button>
                      </div>
                    </div>
                  </div>
                `;
                  })
                  .join("")}
              </div>`
            : `<div class="empty-state" style="padding:20px 14px;">
                <h3>Belum ada transaksi di kategori ini</h3>
                <p>Transaksi yang masuk atau dipindahkan ke kategori ${escapeHtml(cat.name || "ini")} pada ${escapeHtml(detail.month_label)} akan tampil di sini.</p>
              </div>`
        }
      `,
      onMount(bodyEl) {
        bindInlineCategorySelects(bodyEl, {
          app,
          onUpdated: async () => {
            await notifyParent();
            await renderDrawerContent();
          },
        });

        bodyEl.querySelectorAll("[data-cd-edit]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const tx = txs.find((t) => Number(t.id) === Number(btn.dataset.cdEdit));
            if (!tx) return;
            openTransactionEditor(tx, {
              state,
              onSaved: async () => {
                await notifyParent();
                await openCategoryDetailDrawer({
                  categoryId,
                  app,
                  year: targetYear,
                  month: targetMonth,
                  scope: cleanScope,
                  onMutated,
                });
              },
            });
          });
        });

        bodyEl.querySelectorAll("[data-cd-del]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const tx = txs.find((t) => Number(t.id) === Number(btn.dataset.cdDel));
            if (!tx) return;
            const ok = await confirmDialog({
              title: "Hapus transaksi ini?",
              message: `${tx.description || tx.category_name} sebesar ${tx.amount_formatted} akan dipindah ke daftar terhapus dan saldo akun disesuaikan.`,
              okLabel: "Hapus Transaksi",
              danger: true,
            });
            if (!ok) return;
            try {
              const res = await api.deleteTransaction(tx.id);
              showToast(res.message || "Transaksi dihapus.", { type: "success" });
              await notifyParent();
              await renderDrawerContent();
            } catch (err) {
              showToast(err.message || "Gagal menghapus transaksi.", { type: "error" });
            }
          });
        });

        if (isPrivacyMode()) {
          applyPrivacyMask(bodyEl);
        }
      },
    });
  };

  await renderDrawerContent();
}
