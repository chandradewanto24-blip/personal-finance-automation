/* Komponen Pengaturan -> Rutin (Template & Pengingat Transaksi Rutin Bulanan) */

import { api } from "../api.js";
import {
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  openDrawer,
  showToast,
} from "../utils.js";

export async function renderRecurringSection(subBody, app) {
  const { state } = app;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];
  const pockets = state.meta?.locked_pockets || [];

  const res = await api.getRecurring({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });
  const items = Array.isArray(res.items) ? res.items : [];

  subBody.innerHTML = `
    <section class="section-block card">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
        <div>
          <h2 style="margin-bottom:2px;">Transaksi Rutin & Tagihan (${escapeHtml(res.month_label || "")})</h2>
          <p class="text-muted" style="font-size:0.8rem;">
            Catat tagihan kos, internet, langganan, gaji, atau setoran Pos Terkunci dalam 1 klik tanpa dobel catat.
          </p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="btn-add-recurring">+ Tambah Template Rutin</button>
      </div>

      ${
        items.length
          ? `<div class="list-stack">
              ${items
                .map((it) => {
                  const tpl = it.template;
                  const isPending = it.status === "pending";
                  const statusBadge =
                    it.status === "recorded"
                      ? "badge-green"
                      : it.status === "skipped"
                        ? "badge-neutral"
                        : it.urgency === "overdue"
                          ? "badge-red"
                          : it.urgency === "due_today" || it.urgency === "due_soon"
                            ? "badge-amber"
                            : "badge-neutral";
                  const detailParts = [
                    tpl.tx_type_label,
                    `Tgl ${tpl.due_day} (${it.due_date_label})`,
                    tpl.account_name || "Tanpa Akun",
                    tpl.category_name || "",
                    tpl.locked_pocket_name || "",
                  ].filter(Boolean);
                  return `
                <div class="list-row" style="padding:12px;gap:10px;flex-wrap:wrap;" data-rec-item="${tpl.id}">
                  <div class="list-row-main">
                    <div class="list-row-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                      <span>${escapeHtml(tpl.name)}</span>
                      <span class="badge ${statusBadge}">${escapeHtml(isPending ? it.urgency_label : it.status_label)}</span>
                      ${!tpl.is_active ? '<span class="badge badge-neutral">Nonaktif</span>' : ""}
                    </div>
                    <div class="list-row-sub">
                      ${escapeHtml(detailParts.join(" | "))}
                      ${tpl.notes ? ` | ${escapeHtml(tpl.notes)}` : ""}
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <strong class="tx-amount ${tpl.tx_type === "pemasukan" ? "text-pos" : ""}">${escapeHtml(tpl.amount_formatted)}</strong>
                    ${
                      isPending && tpl.is_active
                        ? `
                          <button type="button" class="btn btn-primary btn-xs" data-rec-record="${tpl.id}">Catat Bulan Ini</button>
                          <button type="button" class="btn btn-subtle btn-xs" data-rec-skip="${tpl.id}">Lewati Bulan Ini</button>
                        `
                        : ""
                    }
                    <button type="button" class="btn btn-subtle btn-xs" data-rec-edit="${tpl.id}">Edit</button>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-rec-del="${tpl.id}">Hapus</button>
                  </div>
                </div>
              `;
                })
                .join("")}
            </div>`
          : `<div class="empty-state">
              <h3>Belum ada template transaksi rutin</h3>
              <p>Tambahkan tagihan bulanan seperti kos, Wi-Fi, atau gaji agar muncul pengingat 1-klik tiap bulan.</p>
            </div>`
      }
    </section>
  `;

  subBody.querySelector("#btn-add-recurring")?.addEventListener("click", () => {
    openRecurringTemplateDrawer(null, {
      state,
      categories,
      accounts,
      pockets,
      onSaved: () => app.refreshAll(),
    });
  });

  subBody.querySelectorAll("[data-rec-edit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.recEdit);
      const found = items.find((it) => it.template.id === id);
      if (found) {
        openRecurringTemplateDrawer(found.template, {
          state,
          categories,
          accounts,
          pockets,
          onSaved: () => app.refreshAll(),
        });
      }
    });
  });

  subBody.querySelectorAll("[data-rec-record]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.recRecord);
      btn.disabled = true;
      try {
        const resRec = await api.recordRecurring(id, {
          year: state.year,
          month: state.month,
          action_date: state.asOfDate,
        });
        showToast(resRec.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  subBody.querySelectorAll("[data-rec-skip]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.recSkip);
      btn.disabled = true;
      try {
        const resSkip = await api.skipRecurring(id, {
          year: state.year,
          month: state.month,
          action_date: state.asOfDate,
        });
        showToast(resSkip.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  subBody.querySelectorAll("[data-rec-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.recDel);
      const found = items.find((it) => it.template.id === id);
      const ok = await confirmDialog({
        title: `Hapus template "${found ? found.template.name : "rutin"}"?`,
        message: "Transaksi yang sudah tercatat di bulan sebelumnya tetap aman; pengingat bulan berikutnya dihentikan.",
        okLabel: "Hapus Template",
        danger: true,
      });
      if (!ok) return;
      try {
        const delRes = await api.deleteRecurring(id);
        showToast(delRes.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function openRecurringTemplateDrawer(tpl, { state, categories, accounts, pockets, onSaved }) {
  const isEdit = Boolean(tpl);
  const incomeSources = state.meta?.income_sources || ["Gaji", "Bonus", "Cashback", "Lainnya"];
  const initType = tpl?.tx_type || "pengeluaran";

  openDrawer({
    title: isEdit ? `Edit Template Rutin: ${tpl.name}` : "Tambah Transaksi Rutin",
    html: `
      <form id="recurring-tpl-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="rec-name">Nama Transaksi Rutin</label>
            <input id="rec-name" name="name" type="text" class="input" value="${escapeHtml(tpl?.name || "")}" placeholder="Contoh: Kos Bulanan, Internet Biznet, Gaji" required />
          </div>
          <div class="field">
            <label for="rec-type">Tipe</label>
            <select id="rec-type" name="tx_type" class="select">
              <option value="pengeluaran" ${initType === "pengeluaran" ? "selected" : ""}>Pengeluaran Budget Harian</option>
              <option value="pemasukan" ${initType === "pemasukan" ? "selected" : ""}>Pemasukan Dompet</option>
              <option value="pos_terkunci" ${initType === "pos_terkunci" ? "selected" : ""}>Pos Terkunci (Setor / Tagihan)</option>
            </select>
          </div>
          <div class="field">
            <label for="rec-due">Tanggal Jatuh Tempo (1-31)</label>
            <input id="rec-due" name="due_day" type="number" min="1" max="31" class="input num" value="${escapeHtml(String(tpl?.due_day ?? 1))}" required />
          </div>
          <div class="field">
            <label for="rec-amount">Nominal (Rp)</label>
            <input id="rec-amount" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(tpl ? formatNominalInputValue(tpl.amount) : "")}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field">
            <label for="rec-acc">Rekening / Dompet</label>
            <select id="rec-acc" name="account_id" class="select">
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${Number(tpl?.account_id) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field" id="rec-cat-wrap">
            <label for="rec-cat">Kategori Budget</label>
            <select id="rec-cat" name="category_id" class="select">
              <option value="">-- Pilih Kategori --</option>
              ${categories
                .map(
                  (c) =>
                    `<option value="${c.id}" ${Number(tpl?.category_id) === Number(c.id) ? "selected" : ""}>${escapeHtml(c.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field" id="rec-src-wrap">
            <label for="rec-src">Sumber Pemasukan</label>
            <select id="rec-src" name="income_source" class="select">
              ${incomeSources
                .map(
                  (s) =>
                    `<option value="${escapeHtml(s)}" ${(tpl?.income_source || "Gaji") === s ? "selected" : ""}>${escapeHtml(s)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field" id="rec-pocket-wrap">
            <label for="rec-pocket">Pos Terkunci Tujuan</label>
            <select id="rec-pocket" name="locked_pocket_id" class="select">
              <option value="">-- Pilih Pos Terkunci --</option>
              ${pockets
                .map(
                  (p) =>
                    `<option value="${p.id}" ${Number(tpl?.locked_pocket_id) === Number(p.id) ? "selected" : ""}>${escapeHtml(p.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="rec-notes">Catatan (Opsional)</label>
            <input id="rec-notes" name="notes" type="text" class="input" value="${escapeHtml(tpl?.notes || "")}" placeholder="Contoh: Transfer ke pemilik kos" />
          </div>
          <div class="field field-full">
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
              <input type="checkbox" id="rec-active" name="is_active" ${tpl ? (tpl.is_active ? "checked" : "") : "checked"} />
              <span>Template aktif (tampilkan pengingat bulanan)</span>
            </label>
          </div>
        </div>
        <div class="form-actions" style="margin-top:14px;">
          <button type="submit" class="btn btn-primary btn-sm">${isEdit ? "Simpan Perubahan" : "Simpan Template"}</button>
          <button type="button" class="btn btn-subtle btn-sm" id="rec-cancel-btn">Batal</button>
        </div>
      </form>
    `,
    onMount: (panel) => {
      const form = panel.querySelector("#recurring-tpl-form");
      const typeSel = panel.querySelector("#rec-type");
      const catWrap = panel.querySelector("#rec-cat-wrap");
      const srcWrap = panel.querySelector("#rec-src-wrap");
      const pocketWrap = panel.querySelector("#rec-pocket-wrap");

      const syncTypeFields = () => {
        const val = typeSel.value;
        catWrap.style.display = val === "pengeluaran" || val === "pos_terkunci" ? "" : "none";
        srcWrap.style.display = val === "pemasukan" ? "" : "none";
        pocketWrap.style.display = val === "pos_terkunci" ? "" : "none";
      };
      syncTypeFields();
      typeSel.addEventListener("change", syncTypeFields);
      panel.querySelector("#rec-cancel-btn")?.addEventListener("click", closeDrawer);

      form?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        const btn = form.querySelector('button[type="submit"]');
        const txType = String(fd.get("tx_type") || "pengeluaran");
        const needsCat = txType === "pengeluaran" || txType === "pos_terkunci";
        const payload = {
          name: String(fd.get("name") || "").trim(),
          tx_type: txType,
          amount: String(fd.get("amount") || "0"),
          due_day: Number(fd.get("due_day") || 1),
          account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
          category_id: needsCat && fd.get("category_id") ? Number(fd.get("category_id")) : null,
          locked_pocket_id: txType === "pos_terkunci" && fd.get("locked_pocket_id") ? Number(fd.get("locked_pocket_id")) : null,
          income_source: txType === "pemasukan" ? String(fd.get("income_source") || "Lainnya") : "Lainnya",
          notes: String(fd.get("notes") || ""),
          is_active: form.querySelector("#rec-active").checked,
        };
        btn.disabled = true;
        try {
          const saved = isEdit
            ? await api.updateRecurring(tpl.id, payload)
            : await api.createRecurring(payload);
          showToast(saved.message, { type: "success" });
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
