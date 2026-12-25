/* Panel & Modal Pos Terkunci: + Kunci Dana (Live Dana Bebas Countdown), Pakai, & 1-Klik Lepas ke Dana Bebas */

import { api } from "../api.js";
import {
  closeDrawer,
  confirmDialog,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  formatSignedRupiah,
  getLocalTodayIso,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

export function openLockedPocketModal({
  pocket = null,
  cashLayers = null,
  accounts = [],
  pocketTypes = null,
  state = {},
  onSaved = null,
} = {}) {
  const isEdit = Boolean(pocket);
  const resolvedTypes = pocketTypes || state.meta?.locked_pocket_types || [
    { value: "savings_buffer", label: "Tabungan / Buffer" },
    { value: "routine_obligation", label: "Kewajiban Rutin" },
    { value: "other", label: "Lainnya" },
  ];
  const baseFree = Number(cashLayers?.dana_bebas_murni || 0);
  const existingRemaining = isEdit ? Number(pocket.remaining_amount || 0) : 0;
  const existingSpent = isEdit ? Number(pocket.spent_amount || 0) : 0;
  const availableBeforePocket = baseFree + existingRemaining;

  const computeLiveFree = (allocVal) => {
    const cleanAlloc = Math.max(0, Number(allocVal || 0));
    const nextRemaining = isEdit ? Math.max(0, cleanAlloc - existingSpent) : cleanAlloc;
    return availableBeforePocket - nextRemaining;
  };

  const initialAlloc = isEdit ? Number(pocket.allocated_amount || 0) : 0;
  const initialLiveFree = computeLiveFree(initialAlloc);

  openDrawer({
    title: isEdit ? `Edit Pos: ${pocket.name}` : "Kunci Dana ke Pos Terkunci",
    subtitle: "Dana dikunci di atas catatan saldo m-Banking tanpa memotong saldo asli bank.",
    html: `
      <div class="live-free-banner ${initialLiveFree < 0 ? "is-deficit" : ""}" id="lp-live-free-banner">
        <div>
          <div class="live-free-label">Dana Bebas Tersedia</div>
          <div class="live-free-value num" id="lp-live-free-val">${escapeHtml(initialLiveFree < 0 ? formatSignedRupiah(initialLiveFree) : formatRupiah(initialLiveFree))}</div>
        </div>
        <div class="live-free-hint" id="lp-live-free-hint">
          ${initialLiveFree < 0 ? "Melebihi Dana Bebas Murni (akan berstatus Defisit Kas)" : "Siap disisihkan dari Dana Bebas Murni"}
        </div>
      </div>

      <form id="locked-pocket-modal-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="lp-name">Nama Pos Terkunci</label>
            <input id="lp-name" name="name" type="text" class="input" value="${escapeHtml(pocket?.name || "")}" placeholder="Contoh: Bayar Kos, Dana Darurat, Kado Ultah" required />
          </div>
          <div class="field">
            <label for="lp-type">Jenis Pos</label>
            <select id="lp-type" name="pocket_type" class="select">
              ${resolvedTypes
                .map(
                  (pt) =>
                    `<option value="${pt.value}" ${pocket?.pocket_type === pt.value ? "selected" : ""}>${escapeHtml(pt.label)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="lp-amt">Nominal Dikunci (Rp)</label>
            <input id="lp-amt" name="allocated_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(pocket ? formatNominalInputValue(pocket.allocated_amount) : "")}" placeholder="Contoh: 1.500.000" required />
          </div>
          <div class="field field-full">
            <label for="lp-acc">Simpan di Dompet (Opsional)</label>
            <select id="lp-acc" name="account_id" class="select">
              <option value="">Tidak ditautkan ke dompet tertentu</option>
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${Number(pocket?.account_id) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
            <div class="form-hint">Jika ditautkan, kartu dompet akan otomatis menampilkan rincian Terkunci vs Bebas.</div>
          </div>
          <div class="field field-full">
            <label for="lp-notes">Catatan (Opsional)</label>
            <input id="lp-notes" name="notes" type="text" class="input" value="${escapeHtml(pocket?.notes || "")}" placeholder="Contoh: Bayar tiap tanggal 5" />
          </div>
          ${
            isEdit
              ? `<div class="field field-full">
                  <label class="checkbox-row">
                    <input type="checkbox" name="is_active" ${pocket.is_active ? "checked" : ""} />
                    <span>Pos aktif digunakan</span>
                  </label>
                </div>`
              : ""
          }
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">${isEdit ? "Simpan Perubahan" : "Kunci Dana Sekarang"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const amtInput = bodyEl.querySelector("#lp-amt");
      const bannerEl = bodyEl.querySelector("#lp-live-free-banner");
      const valEl = bodyEl.querySelector("#lp-live-free-val");
      const hintEl = bodyEl.querySelector("#lp-live-free-hint");

      const updateLiveFree = () => {
        const parsed = parseNominal(amtInput.value);
        const liveFree = computeLiveFree(parsed ?? 0);
        valEl.textContent = liveFree < 0 ? formatSignedRupiah(liveFree) : formatRupiah(liveFree);
        bannerEl.classList.toggle("is-deficit", liveFree < 0);
        hintEl.textContent =
          liveFree < 0
            ? "Melebihi Dana Bebas Murni (akan memicu status Defisit Kas)"
            : "Siap disisihkan dari Dana Bebas Murni";
      };

      amtInput.addEventListener("input", updateLiveFree);
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);

      bodyEl.querySelector("#locked-pocket-modal-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const rawAmt = parseNominal(fd.get("allocated_amount"));
        if (rawAmt === null || rawAmt < 0) {
          showToast("Masukkan nominal Pos Terkunci yang valid.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const payload = {
            name: String(fd.get("name") || "").trim(),
            pocket_type: String(fd.get("pocket_type") || "savings_buffer"),
            allocated_amount: rawAmt,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            notes: String(fd.get("notes") || "").trim(),
            is_active: isEdit ? fd.get("is_active") === "on" : true,
          };
          const params = {
            year: state.year,
            month: state.month,
            as_of_date: state.asOfDate,
          };
          const res = isEdit
            ? await api.updateLockedPocket(pocket.id, payload, params)
            : await api.createLockedPocket(payload, params);
          showToast(res.message || "Pos Terkunci tersimpan.", { type: "success" });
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

export function openUseLockedPocketModal({
  pocket,
  accounts = [],
  categories = [],
  state = {},
  onSaved = null,
} = {}) {
  const defaultDate = state.asOfDate || getLocalTodayIso();
  const defaultAccId = pocket.account_id || (accounts[0]?.id ?? "");
  const defaultCatId = categories[0]?.id ?? "";

  openDrawer({
    title: `Pakai Pos: ${pocket.name}`,
    subtitle: "Memotong saldo rekening & sisa pos terkunci tanpa mengurangi jatah budget harian.",
    html: `
      <div class="live-free-banner" style="margin-bottom:12px;">
        <div>
          <div class="live-free-label">Sisa Dana Pos Terkunci</div>
          <div class="live-free-value num">${escapeHtml(pocket.remaining_amount_formatted)}</div>
        </div>
        <div class="live-free-hint">0% dampak ke sisa kemarin / jatah harian</div>
      </div>

      <form id="use-pocket-form">
        <div class="form-grid">
          <div class="field">
            <label for="up-date">Tanggal Pemakaian</label>
            <input id="up-date" name="transaction_date" type="date" class="input" value="${escapeHtml(defaultDate)}" required />
          </div>
          <div class="field">
            <label for="up-amount">Nominal Dipakai (Rp)</label>
            <input id="up-amount" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(pocket.remaining_amount || 0))}" required />
          </div>
          <div class="field">
            <label for="up-account">Dompet Sumber Pembayaran</label>
            <select id="up-account" name="account_id" class="select" required>
              ${
                accounts.length
                  ? accounts
                      .map(
                        (a) =>
                          `<option value="${a.id}" ${Number(defaultAccId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                      )
                      .join("")
                  : '<option value="">Belum ada rekening aktif</option>'
              }
            </select>
          </div>
          <div class="field">
            <label for="up-cat">Kategori Catatan</label>
            <select id="up-cat" name="category_id" class="select">
              ${categories
                .map(
                  (c) =>
                    `<option value="${c.id}" ${Number(defaultCatId) === Number(c.id) ? "selected" : ""}>${escapeHtml(c.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="up-desc">Keterangan</label>
            <input id="up-desc" name="description" type="text" class="input" value="${escapeHtml(`Pakai ${pocket.name}`)}" placeholder="Contoh: Bayar kos bulan ini" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary" ${accounts.length === 0 ? "disabled" : ""}>Catat Pemakaian Pos</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#use-pocket-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const amt = parseNominal(fd.get("amount"));
        if (!amt || amt <= 0) {
          showToast("Nominal pemakaian harus lebih dari Rp0.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const res = await api.useLockedPocket(
            pocket.id,
            {
              transaction_date: String(fd.get("transaction_date") || defaultDate),
              amount: amt,
              account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
              category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
              description: String(fd.get("description") || "").trim(),
            },
            {
              year: state.year,
              month: state.month,
              as_of_date: state.asOfDate,
            }
          );
          showToast(res.message || "Pemakaian Pos Terkunci berhasil dicatat.", { type: "success" });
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

export function renderLockedPocketsSection(
  slot,
  {
    pockets = [],
    accounts = [],
    cashLayers = null,
    pocketTypes = [],
    app,
  } = {}
) {
  const { state } = app;
  const activeAccounts = accounts.filter((a) => a.is_active !== false);
  const categories = state.meta?.categories || [];
  const activeCount = pockets.filter((p) => p.is_active).length;

  slot.innerHTML = `
    <section class="section-block card">
      <div class="card-title-row" style="margin-bottom:14px;">
        <div>
          <h2>Pos Terkunci Non-Operasional (${activeCount} aktif)</h2>
          <p class="text-muted" style="font-size:0.78rem;margin:2px 0 0;">
            Pemakaian Pos Terkunci memotong saldo rekening & sisa pos tanpa memengaruhi jatah budget harian maupun sisa kemarin.
          </p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="btn-lp-add-pocket">+ Kunci Dana</button>
      </div>

      ${
        pockets.length
          ? `<div class="pocket-grid">
              ${pockets
                .map((p) => {
                  const hasRemaining = p.is_active && Number(p.remaining_amount || 0) > 0;
                  return `
                <article class="pocket-card ${p.is_active ? "" : "is-archived"}" data-pocket-card="${p.id}">
                  <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                    <div style="min-width:0;">
                      <div style="font-weight:800;font-size:0.95rem;">${escapeHtml(p.name)}</div>
                      <div class="text-muted" style="font-size:0.75rem;">
                        ${escapeHtml(p.pocket_type_label)}${p.account_name ? ` | Disimpan di ${escapeHtml(p.account_name)}` : ""}
                      </div>
                    </div>
                    <span class="badge ${p.is_active ? "badge-teal" : "badge-neutral"}">${p.is_active ? "Aktif" : "Selesai / Dilepas"}</span>
                  </div>

                  <div class="compact-stat-box" style="padding:10px 12px;">
                    <div class="compact-stat-label">Sisa Dana Pos</div>
                    <div class="compact-stat-value num">${escapeHtml(p.remaining_amount_formatted)}</div>
                    <div class="compact-stat-sub">Target ${escapeHtml(p.allocated_amount_formatted)} | Terpakai ${escapeHtml(p.spent_amount_formatted)}</div>
                  </div>

                  ${p.notes ? `<div class="text-muted" style="font-size:0.76rem;">${escapeHtml(p.notes)}</div>` : ""}

                  <div class="pocket-card-actions">
                    ${
                      hasRemaining
                        ? `<button type="button" class="btn btn-primary btn-xs" data-use-pocket="${p.id}">Pakai</button>`
                        : ""
                    }
                    ${
                      p.is_active
                        ? `<button type="button" class="btn btn-subtle btn-xs" data-release-pocket="${p.id}">Lepas ke Dana Bebas</button>`
                        : ""
                    }
                    <button type="button" class="btn btn-subtle btn-xs" data-edit-pocket="${p.id}">Edit</button>
                    <button type="button" class="btn btn-danger-soft btn-xs" data-del-pocket="${p.id}">Hapus</button>
                  </div>
                </article>
              `;
                })
                .join("")}
            </div>`
          : `<div class="empty-state">
              <h3>Belum ada Pos Terkunci</h3>
              <p>Kunci sebagian Dana Bebas untuk kewajiban seperti Kos, Subscription, Dana Darurat, atau Tabungan agar aman terpisah dari uang jajan harian.</p>
            </div>`
      }
    </section>
  `;

  slot.querySelector("#btn-lp-add-pocket")?.addEventListener("click", () => {
    openLockedPocketModal({
      pocket: null,
      cashLayers,
      accounts: activeAccounts,
      pocketTypes,
      state,
      onSaved: () => app.refreshAll(),
    });
  });

  slot.querySelectorAll("[data-use-pocket]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = pockets.find((x) => x.id === Number(btn.dataset.usePocket));
      if (!p) return;
      openUseLockedPocketModal({
        pocket: p,
        accounts: activeAccounts,
        categories,
        state,
        onSaved: () => app.refreshAll(),
      });
    });
  });

  slot.querySelectorAll("[data-release-pocket]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.releasePocket);
      btn.disabled = true;
      try {
        const res = await api.releaseLockedPocket(id, {
          year: state.year,
          month: state.month,
          as_of_date: state.asOfDate,
        });
        showToast(res.message || "Sisa pos berhasil dilepas ke Dana Bebas Murni.", { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
        btn.disabled = false;
      }
    });
  });

  slot.querySelectorAll("[data-edit-pocket]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = pockets.find((x) => x.id === Number(btn.dataset.editPocket));
      if (!p) return;
      openLockedPocketModal({
        pocket: p,
        cashLayers,
        accounts: activeAccounts,
        pocketTypes,
        state,
        onSaved: () => app.refreshAll(),
      });
    });
  });

  slot.querySelectorAll("[data-del-pocket]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const p = pockets.find((x) => x.id === Number(btn.dataset.delPocket));
      if (!p) return;
      const ok = await confirmDialog({
        title: `Hapus Pos "${p.name}"?`,
        message: "Saldo bank asli tidak berubah. Jika pos masih punya histori transaksi, gunakan tombol Lepas ke Dana Bebas.",
        okLabel: "Hapus Pos",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteLockedPocket(p.id, {
          year: state.year,
          month: state.month,
          as_of_date: state.asOfDate,
        });
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}
