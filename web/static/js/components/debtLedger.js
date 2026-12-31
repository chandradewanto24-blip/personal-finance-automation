/* Komponen Bersama Buku Utang & Piutang Per Orang (Auto-Netting, Profil Alias, Merge & Edit Custom) */

import { api } from "../api.js";
import {
  applyPrivacyMask,
  closeDrawer,
  confirmDialog,
  debounce,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  getLocalTodayIso,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

function parseRpValue(raw) {
  const n = parseNominal(raw);
  return n === null || Number.isNaN(n) ? 0 : n;
}

function equalShareValue(total, count) {
  return formatNominalInputValue(Math.round((total / count) * 100) / 100);
}

export function normalizePersonKeyClient(rawName) {
  return String(rawName || "")
    .trim()
    .replace(/\s+/g, " ")
    .toLowerCase();
}

function collectKnownPeople(knownPeople = [], profiles = [], people = []) {
  const byKey = new Map();

  for (const prof of profiles || []) {
    const canon = String(prof.canonical_name || "").trim();
    const key = normalizePersonKeyClient(canon);
    if (!key || key === "saya") continue;
    byKey.set(key, {
      person_key: key,
      display_name: canon,
      aliases: Array.isArray(prof.aliases) ? [...prof.aliases] : [],
      notes: String(prof.notes || ""),
      has_profile: true,
    });
  }

  for (const person of [...(knownPeople || []), ...(people || [])]) {
    const canon = String(person.canonical_name || person.display_name || "").trim();
    const key = normalizePersonKeyClient(person.person_key || canon);
    if (!key || key === "saya") continue;
    if (!byKey.has(key)) {
      byKey.set(key, {
        person_key: key,
        display_name: canon || key,
        aliases: Array.isArray(person.aliases) ? [...person.aliases] : [],
        notes: String(person.notes || ""),
        has_profile: Boolean(person.profile_id || person.has_profile),
      });
    } else {
      const existing = byKey.get(key);
      for (const al of person.aliases || []) {
        const cleanAl = String(al || "").trim();
        if (cleanAl && !existing.aliases.some((x) => normalizePersonKeyClient(x) === normalizePersonKeyClient(cleanAl))) {
          existing.aliases.push(cleanAl);
        }
      }
    }
  }

  return Array.from(byKey.values()).sort((a, b) =>
    a.display_name.toLowerCase().localeCompare(b.display_name.toLowerCase())
  );
}

export function resolveAliasHint(rawValue, knownPeople = [], profiles = []) {
  const clean = String(rawValue || "").trim();
  const key = normalizePersonKeyClient(clean);
  if (!key) {
    return { matched: false, canonicalName: "", viaAlias: false };
  }
  const directory = collectKnownPeople(knownPeople, profiles);
  for (const entry of directory) {
    if (normalizePersonKeyClient(entry.display_name) === key) {
      return { matched: true, canonicalName: entry.display_name, viaAlias: false };
    }
    for (const alias of entry.aliases || []) {
      if (normalizePersonKeyClient(alias) === key) {
        return { matched: true, canonicalName: entry.display_name, viaAlias: true };
      }
    }
  }
  return { matched: false, canonicalName: clean, viaAlias: false };
}

export function buildKnownPeopleDatalistOptions(knownPeople = [], profiles = []) {
  const directory = collectKnownPeople(knownPeople, profiles);
  const seenValues = new Set();
  const options = [];
  for (const entry of directory) {
    const name = entry.display_name;
    const key = normalizePersonKeyClient(name);
    if (seenValues.has(key)) continue;
    seenValues.add(key);
    const aliasText = (entry.aliases || []).filter(Boolean).join(", ");
    const labelSuffix = aliasText ? ` (Alias: ${aliasText})` : "";
    options.push(
      `<option value="${escapeHtml(name)}">${escapeHtml(name + labelSuffix)}</option>`
    );
  }
  return options.join("");
}

function resolveEditableReimbAmount(direction, total, personal) {
  if (direction === "payable") {
    return personal > 0 && personal <= total ? personal : total;
  }
  return Math.max(0, total - personal);
}

export function openDebtFormDrawer({
  state,
  accounts = [],
  categories = [],
  knownPeople = [],
  profiles = [],
  editItem = null,
  defaultCounterparty = "",
  onSaved,
}) {
  const isEdit = Boolean(editItem && editItem.id);
  const hasPaidHistory = isEdit && Number(editItem.paid_amount || 0) > 0;
  const isSplitItem = isEdit && Boolean(editItem.split_bill_id);
  const todayIso = state?.asOfDate || getLocalTodayIso();
  const directory = collectKnownPeople(knownPeople, profiles);

  const initialDir = isEdit ? editItem.direction : "receivable";
  const initialDate = isEdit ? editItem.transaction_date : todayIso;
  const initialDue = isEdit && editItem.due_date ? editItem.due_date : "";
  const initialCp = isEdit ? editItem.counterparty : defaultCounterparty;
  const initialTotal = isEdit
    ? formatNominalInputValue(editItem.total_amount ?? editItem.reimbursable_amount ?? 0)
    : "";
  const initialPersonal = isEdit
    ? formatNominalInputValue(editItem.personal_share ?? 0, { keepZero: true })
    : "";
  const initialSplitCount = isEdit ? Number(editItem.split_count || 1) : 1;
  const initialAccId = isEdit ? editItem.account_id || "" : accounts[0]?.id || "";
  const initialCatId = isEdit ? editItem.category_id || "" : categories[0]?.id || "";
  const initialDebtCat = isEdit ? editItem.debt_category || "" : "";
  const initialDesc = isEdit ? editItem.description || "" : "";

  openDrawer({
    title: isEdit ? `Edit Catatan (${editItem.counterparty})` : "Catat Utang / Piutang",
    subtitle: isEdit
      ? "Ubah pemilik orang, nominal, arah, tanggal, atau jatuh tempo catatan ini."
      : "Budget harian hanya terpotong porsi pribadimu, saldo dompet tetap akurat.",
    html: `
      <form id="debt-ledger-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="debt-form-dir">Jenis Catatan</label>
            <select id="debt-form-dir" name="direction" class="select" ${hasPaidHistory ? "disabled" : ""}>
              <option value="receivable" ${initialDir === "receivable" ? "selected" : ""}>Piutang (Saya bayarin dulu, orang lain ganti ke saya)</option>
              <option value="payable" ${initialDir === "payable" ? "selected" : ""}>Utang (Dibayarin teman / Pinjaman masuk dompet)</option>
            </select>
            ${
              hasPaidHistory
                ? `<input type="hidden" name="direction" value="${escapeHtml(initialDir)}" />
                   <span class="text-muted" style="font-size:var(--fs-caption);">Tipe dikunci karena sudah ada riwayat cicilan atau kompensasi.</span>`
                : ""
            }
          </div>

          <div class="field field-full">
            <label for="debt-form-cp">Nama Orang / Pihak <span aria-hidden="true">*</span></label>
            <input
              id="debt-form-cp"
              name="counterparty"
              type="text"
              class="input"
              list="debt-known-people-list"
              autocomplete="off"
              autocorrect="off"
              value="${escapeHtml(initialCp)}"
              placeholder="Ketik nama atau pilih dari daftar"
              aria-describedby="debt-form-cp-hint"
              required
              autofocus
            />
            <datalist id="debt-known-people-list">
              ${buildKnownPeopleDatalistOptions(knownPeople, profiles)}
            </datalist>
            <div id="debt-form-cp-hint" class="person-alias-hint" aria-live="polite"></div>
            ${
              directory.length
                ? `<div class="sb-assign-chips" id="debt-form-cp-chips" aria-label="Pilih cepat nama orang">
                    ${directory
                      .slice(0, 10)
                      .map(
                        (p) =>
                          `<button type="button" class="sb-assign-chip person-chip-btn" data-pick-cp="${escapeHtml(p.display_name)}">${escapeHtml(p.display_name)}</button>`
                      )
                      .join("")}
                  </div>`
                : ""
            }
          </div>

          <div class="field">
            <label for="debt-form-date">Tanggal Transaksi</label>
            <input id="debt-form-date" name="transaction_date" type="date" class="input" value="${escapeHtml(initialDate)}" required />
          </div>

          <div class="field">
            <label for="debt-form-due">Jatuh Tempo (Opsional)</label>
            <input id="debt-form-due" name="due_date" type="date" class="input" value="${escapeHtml(initialDue)}" />
          </div>

          <div class="field">
            <label for="debt-form-total">Total Tagihan (Rp) <span aria-hidden="true">*</span></label>
            <input id="debt-form-total" name="total_amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(initialTotal)}" placeholder="Contoh: 200.000" required />
          </div>

          <div class="field">
            <label for="debt-form-split-n">Bagi Rata (Jumlah Orang)</label>
            <input id="debt-form-split-n" name="split_count" type="number" class="input num" min="1" max="100" value="${initialSplitCount}" />
          </div>

          <div class="field">
            <label for="debt-form-personal">Porsi Pribadi (Rp, 0 = murni pinjaman)</label>
            <input id="debt-form-personal" name="personal_share" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(initialPersonal)}" placeholder="0" ${isSplitItem ? "readonly" : ""} />
          </div>

          <div class="field">
            <label for="debt-form-dcat">Label Kategori Utang (Opsional)</label>
            <input id="debt-form-dcat" name="debt_category" type="text" class="input" value="${escapeHtml(initialDebtCat)}" placeholder="Pinjaman, Utang & Piutang, Split Bill" />
          </div>

          <div class="field" id="debt-form-acc-wrap">
            <label for="debt-form-acc" id="debt-form-acc-label">Dompet Sumber Kas</label>
            <select id="debt-form-acc" name="account_id" class="select">
              <option value="" id="debt-form-acc-empty">Tidak memotong saldo dompet</option>
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${Number(initialAccId) === Number(a.id) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
          </div>

          <div class="field">
            <label for="debt-form-cat">Kategori Anggaran</label>
            <select id="debt-form-cat" name="category_id" class="select">
              ${categories
                .map(
                  (c) =>
                    `<option value="${c.id}" ${Number(initialCatId) === Number(c.id) ? "selected" : ""}>${escapeHtml(c.name)}</option>`
                )
                .join("")}
            </select>
          </div>

          <div class="field field-full">
            <label for="debt-form-desc">Keterangan</label>
            <input id="debt-form-desc" name="description" type="text" class="input" value="${escapeHtml(initialDesc)}" placeholder="Misal: Makan siang atau utang/piutang tiket" />
          </div>
        </div>

        ${
          isSplitItem
            ? `<div class="callout callout-info" style="margin-top:10px;">
                Item ini terhubung dengan Split Bill. Mengubah orang atau nominal di sini hanya memperbarui catatan item ini dan tidak mengubah porsi pribadimu di transaksi Split Bill.
              </div>`
            : ""
        }

        <div class="split-preview-box" id="debt-form-preview" style="margin-top:12px;">
          Masukkan total tagihan untuk melihat dampak saldo dan budget harian secara otomatis.
        </div>

        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary" id="btn-save-debt-form">
            ${isEdit ? "Simpan Perubahan" : "Simpan Catatan"}
          </button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const formEl = bodyEl.querySelector("#debt-ledger-form");
      const dirEl = bodyEl.querySelector("#debt-form-dir");
      const cpEl = bodyEl.querySelector("#debt-form-cp");
      const cpHintEl = bodyEl.querySelector("#debt-form-cp-hint");
      const totalEl = bodyEl.querySelector("#debt-form-total");
      const splitNEl = bodyEl.querySelector("#debt-form-split-n");
      const personalEl = bodyEl.querySelector("#debt-form-personal");
      const accWrap = bodyEl.querySelector("#debt-form-acc-wrap");
      const accLabel = bodyEl.querySelector("#debt-form-acc-label");
      const accEl = bodyEl.querySelector("#debt-form-acc");
      const accEmptyOpt = bodyEl.querySelector("#debt-form-acc-empty");
      const previewEl = bodyEl.querySelector("#debt-form-preview");

      const updateCpHint = () => {
        const res = resolveAliasHint(cpEl.value, knownPeople, profiles);
        if (res.matched && res.viaAlias) {
          cpHintEl.textContent = `Terhubung ke profil ${res.canonicalName} melalui alias.`;
        } else if (res.matched) {
          cpHintEl.textContent = `Masuk ke grup ${res.canonicalName}.`;
        } else {
          cpHintEl.textContent = "";
        }
      };

      const updatePreview = () => {
        const dir = hasPaidHistory ? initialDir : dirEl.value;
        const isPayable = dir === "payable";
        accWrap.hidden = isPayable && isSplitItem;
        if (accLabel) {
          accLabel.textContent = isPayable
            ? "Masuk ke Dompet (Opsional - Pinjaman)"
            : "Dompet Sumber Kas";
        }
        if (accEmptyOpt) {
          accEmptyOpt.textContent = isPayable
            ? "Kosong (Dibayarin teman saat belanja, saldo dompet tetap)"
            : "Tidak memotong saldo dompet";
        }

        const isPayableLoan = isPayable && !isSplitItem && Boolean(accEl && accEl.value);
        if (isPayableLoan) {
          personalEl.value = "0";
          personalEl.readOnly = true;
          splitNEl.value = "1";
          splitNEl.disabled = true;
        } else {
          personalEl.readOnly = isSplitItem;
          splitNEl.disabled = false;
        }

        const total = parseRpValue(totalEl.value);
        const personal = isPayableLoan ? 0 : parseRpValue(personalEl.value);
        const reimb = resolveEditableReimbAmount(dir, total, personal);

        if (total <= 0) {
          previewEl.textContent = "Masukkan total tagihan untuk melihat dampak saldo dan budget harian secara otomatis.";
          return;
        }
        if (dir === "receivable") {
          previewEl.innerHTML = `
            <strong>Rincian Pencatatan (Piutang):</strong><br/>
            Dompet sumber berkurang riil <strong class="num">${formatRupiah(total)}</strong> (jika dipilih)<br/>
            Budget harian terpotong porsi pribadi <strong class="num">${formatRupiah(personal)}</strong><br/>
            Masuk saldo Piutang aktif: <strong class="num text-pos">${formatRupiah(reimb)}</strong>
          `;
        } else if (isPayableLoan) {
          const accText = accEl?.selectedOptions?.[0]?.textContent?.split(" (")[0] || "dompet";
          previewEl.innerHTML = `
            <strong>Pinjaman Masuk Dompet:</strong><br/>
            Saldo ${escapeHtml(accText)} bertambah <strong class="num text-pos">+${formatRupiah(reimb)}</strong> (muncul di Mutasi Rekening)<br/>
            Budget harian aman (<strong class="num">Rp0</strong>)<br/>
            Masuk saldo Utang aktif: <strong class="num text-neg">${formatRupiah(reimb)}</strong> (Net Worth tetap netral)
          `;
        } else {
          previewEl.innerHTML = `
            <strong>Rincian Pencatatan (Dibayarin Teman):</strong><br/>
            Saldo dompet belum berubah sampai kamu cicil atau lunasi<br/>
            Budget harian terpotong porsi pribadi <strong class="num">${formatRupiah(personal)}</strong><br/>
            Masuk saldo Utang aktif: <strong class="num text-neg">${formatRupiah(reimb)}</strong>
          `;
        }
        if (isPrivacyMode()) {
          applyPrivacyMask(previewEl);
        }
      };

      const recalcEqualSplit = () => {
        if (isSplitItem) {
          updatePreview();
          return;
        }
        const dir = hasPaidHistory ? initialDir : dirEl.value;
        if (dir === "payable" && Boolean(accEl && accEl.value)) {
          updatePreview();
          return;
        }
        const n = Math.max(1, Number(splitNEl.value || 1));
        const total = parseRpValue(totalEl.value);
        if (n >= 2 && total > 0) {
          personalEl.value = equalShareValue(total, n);
        } else if (n === 1 && !isEdit) {
          personalEl.value = "";
        }
        updatePreview();
      };

      bodyEl.querySelectorAll("[data-pick-cp]").forEach((chip) => {
        chip.addEventListener("click", () => {
          cpEl.value = chip.dataset.pickCp || "";
          updateCpHint();
          cpEl.focus();
        });
      });

      cpEl.addEventListener("input", updateCpHint);
      dirEl?.addEventListener("change", () => {
        if (!isEdit && accEl) {
          if (dirEl.value === "payable") {
            accEl.value = "";
          } else if (!accEl.value && accounts[0]?.id) {
            accEl.value = String(accounts[0].id);
          }
        }
        updatePreview();
      });
      accEl?.addEventListener("change", updatePreview);
      totalEl.addEventListener("input", () => {
        if (!isSplitItem && Number(splitNEl.value || 1) >= 2) recalcEqualSplit();
        else updatePreview();
      });
      splitNEl.addEventListener("input", recalcEqualSplit);
      personalEl.addEventListener("input", updatePreview);
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);

      updateCpHint();
      updatePreview();

      formEl.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(formEl);
        const btn = bodyEl.querySelector("#btn-save-debt-form");
        const dir = hasPaidHistory ? initialDir : String(fd.get("direction") || "receivable");
        const total = parseRpValue(fd.get("total_amount"));
        const personal = isSplitItem ? 0 : parseRpValue(fd.get("personal_share"));
        const cpName = String(fd.get("counterparty") || "").trim();

        if (!cpName) {
          showToast("Nama orang atau pihak wajib diisi.", { type: "error" });
          cpEl.focus();
          return;
        }
        if (total <= 0) {
          showToast("Isi nominal tagihan lebih dari Rp0.", { type: "error" });
          totalEl.focus();
          return;
        }

        const accRaw = String(fd.get("account_id") || "").trim();
        const isPayableLoan = dir === "payable" && !isSplitItem && Boolean(accRaw);
        const effectivePersonal = isSplitItem || isPayableLoan ? 0 : personal;
        const reimbAmt = resolveEditableReimbAmount(dir, total, effectivePersonal);
        const payload = {
          direction: dir,
          transaction_date: String(fd.get("transaction_date") || todayIso),
          due_date: String(fd.get("due_date") || "").trim() || null,
          counterparty: cpName,
          description: String(fd.get("description") || "").trim(),
          debt_category: String(fd.get("debt_category") || "").trim(),
          category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
          total_amount: total,
          personal_share: effectivePersonal,
          reimbursable_amount: reimbAmt,
          split_count: isPayableLoan ? 1 : Math.max(1, Number(fd.get("split_count") || 1)),
          account_id: (dir === "receivable" || isPayableLoan) && accRaw ? Number(accRaw) : null,
          split_bill_id: isEdit ? editItem.split_bill_id ?? null : null,
        };

        btn.disabled = true;
        try {
          const res = isEdit
            ? await api.updateReimbursement(editItem.id, payload)
            : await api.createReimbursement(payload);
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

export function openPersonInstallmentDrawer({
  person,
  accounts = [],
  defaultAccountId = null,
  initialItemId = null,
  state,
  onSaved,
}) {
  if (!person) return;
  const activeItems = (person.items || []).filter(
    (item) => item.status !== "settled" && Number(item.remaining_amount ?? item.reimbursable_amount ?? 0) > 0
  );
  if (!activeItems.length) {
    showToast(`Seluruh catatan untuk ${person.display_name} sudah Lunas.`, { type: "info" });
    return;
  }

  const netSaldo = Number(person.saldo_bersih || 0);
  const initialTargetItem = initialItemId ? activeItems.find((x) => Number(x.id) === Number(initialItemId)) : null;
  const defaultDirection = initialTargetItem
    ? initialTargetItem.direction
    : netSaldo < 0
      ? "payable"
      : "receivable";
  const defaultAmt = initialTargetItem
    ? Number(initialTargetItem.remaining_amount ?? initialTargetItem.reimbursable_amount ?? 0)
    : Number(person.abs_saldo_bersih || activeItems[0].remaining_amount || 0);
  const chosenAccId = defaultAccountId || person.default_account_id || accounts[0]?.id || 0;
  const todayIso = state?.asOfDate || getLocalTodayIso();

  openDrawer({
    title:
      defaultDirection === "receivable"
        ? `Terima Cicilan dari ${person.display_name}`
        : `Bayar Cicilan ke ${person.display_name}`,
    subtitle: `Status saat ini: ${person.status_label}. Bisa pembagian otomatis (terlama dulu) atau pilih item tertentu.`,
    html: `
      <form id="person-installment-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="pi-target">Target Cicilan</label>
            <select id="pi-target" name="target_reimb_id" class="select">
              ${
                person.saldo_bersih !== 0
                  ? `<option value="">Pembagian otomatis (item ${netSaldo >= 0 ? "Piutang" : "Utang"} terlama dulu)</option>`
                  : ""
              }
              ${activeItems
                .map((it) => {
                  const tag = it.direction === "receivable" ? "Piutang" : "Utang";
                  const rem = it.remaining_amount_formatted || it.reimbursable_amount_formatted;
                  const lbl = `${tag} | ${it.date_label} | ${it.description || it.category_name} (Sisa ${rem})`;
                  return `<option value="${it.id}" ${initialItemId && Number(initialItemId) === Number(it.id) ? "selected" : ""}>${escapeHtml(lbl)}</option>`;
                })
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="pi-acc">Dompet Tujuan / Sumber</label>
            <select id="pi-acc" name="account_id" class="select" required>
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${Number(a.id) === Number(chosenAccId) ? "selected" : ""}>${escapeHtml(a.name)} (${escapeHtml(a.current_balance_formatted)})</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field">
            <label for="pi-amt">Nominal Cicilan (Rp) <span aria-hidden="true">*</span></label>
            <input id="pi-amt" name="amount" type="text" class="input num" inputmode="decimal" data-nominal value="${escapeHtml(formatNominalInputValue(defaultAmt > 0 ? defaultAmt : 0))}" required autofocus />
          </div>
          <div class="field">
            <label for="pi-date">Tanggal Pembayaran</label>
            <input id="pi-date" name="payment_date" type="date" class="input" value="${escapeHtml(todayIso)}" required />
          </div>
          <div class="field">
            <label for="pi-notes">Catatan (Opsional)</label>
            <input id="pi-notes" name="notes" type="text" class="input" placeholder="Misal: Cicilan tahap 1" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary" id="btn-save-person-inst">Simpan Cicilan</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const formEl = bodyEl.querySelector("#person-installment-form");
      const targetSel = bodyEl.querySelector("#pi-target");
      const amtIn = bodyEl.querySelector("#pi-amt");

      targetSel.addEventListener("change", () => {
        const val = targetSel.value;
        if (!val) {
          amtIn.value = formatNominalInputValue(Number(person.abs_saldo_bersih || 0));
          return;
        }
        const picked = activeItems.find((x) => Number(x.id) === Number(val));
        if (picked) {
          amtIn.value = formatNominalInputValue(picked.remaining_amount ?? picked.reimbursable_amount ?? 0);
        }
      });

      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);

      formEl.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(formEl);
        const btn = bodyEl.querySelector("#btn-save-person-inst");
        const payAmt = parseRpValue(fd.get("amount"));
        if (payAmt <= 0) {
          showToast("Isi nominal cicilan lebih dari Rp0.", { type: "error" });
          amtIn.focus();
          return;
        }
        const targetRaw = String(fd.get("target_reimb_id") || "").trim();
        const targetItem = targetRaw ? activeItems.find((x) => Number(x.id) === Number(targetRaw)) : null;

        btn.disabled = true;
        try {
          const res = await api.settlePerson({
            person_key: person.person_key,
            mode: "installment",
            account_id: Number(fd.get("account_id")),
            amount: payAmt,
            direction: targetItem ? targetItem.direction : netSaldo < 0 ? "payable" : "receivable",
            payment_date: String(fd.get("payment_date") || todayIso),
            notes: String(fd.get("notes") || "").trim(),
            target_reimb_id: targetItem ? Number(targetItem.id) : null,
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

export function openMergePersonDrawer({
  people = [],
  knownPeople = [],
  profiles = [],
  initialSource = "",
  onSaved,
}) {
  const directory = collectKnownPeople(knownPeople, profiles, people);
  const candidates = directory.length
    ? directory
    : (people || []).map((p) => ({
        person_key: p.person_key,
        display_name: p.display_name,
        aliases: p.aliases || [],
      }));

  openDrawer({
    title: "Gabungkan Nama (Merge)",
    subtitle: "Satukan riwayat utang, piutang, dan Split Bill lintas panggilan ke satu orang utama.",
    html: `
      <form id="merge-person-form">
        <div class="callout callout-info" style="margin-bottom:12px;">
          Semua item dan Split Bill milik nama sumber akan dipindahkan ke nama tujuan, dan nama sumber otomatis disimpan sebagai alias profil target agar input baru di masa depan langsung menyatu.
        </div>

        <fieldset class="merge-fieldset">
          <legend>1. Pilih Nama Sumber yang Ingin Digabung</legend>
          ${
            candidates.length
              ? `<div class="merge-source-grid">
                  ${candidates
                    .map((c, idx) => {
                      const isChecked =
                        initialSource &&
                        normalizePersonKeyClient(initialSource) === normalizePersonKeyClient(c.display_name);
                      const personGrp = (people || []).find((p) => p.person_key === c.person_key);
                      const metaLabel = personGrp ? personGrp.status_label : (c.aliases || []).join(", ");
                      return `
                        <label class="merge-source-item" for="merge-src-${idx}">
                          <input id="merge-src-${idx}" type="checkbox" name="source_check" value="${escapeHtml(c.display_name)}" ${isChecked ? "checked" : ""} />
                          <span>
                            <strong>${escapeHtml(c.display_name)}</strong>
                            ${metaLabel ? `<span class="text-muted" style="display:block;font-size:var(--fs-caption);">${escapeHtml(metaLabel)}</span>` : ""}
                          </span>
                        </label>
                      `;
                    })
                    .join("")}
                </div>`
              : `<p class="text-muted" style="font-size:var(--fs-subhead);">Belum ada daftar orang tercatat. Ketik nama sumber secara manual di bawah.</p>`
          }
        </fieldset>

        <div class="form-grid" style="margin-top:12px;">
          <div class="field field-full">
            <label for="merge-extra-src">Atau Ketik Nama Sumber Lain (pisahkan dengan koma)</label>
            <input id="merge-extra-src" name="extra_sources" type="text" class="input" autocomplete="off" placeholder="Misal: nama panggilan lain" />
          </div>
          <div class="field field-full">
            <label for="merge-target">2. Nama Tujuan (Utama) <span aria-hidden="true">*</span></label>
            <input id="merge-target" name="target_name" type="text" class="input" list="merge-target-list" autocomplete="off" placeholder="Ketik atau pilih nama utama tujuan" required />
            <datalist id="merge-target-list">
              ${buildKnownPeopleDatalistOptions(knownPeople, profiles)}
            </datalist>
          </div>
          <div class="field field-full">
            <label for="merge-notes">Catatan / Info Rekening (Opsional)</label>
            <input id="merge-notes" name="notes" type="text" class="input" placeholder="Misal: BCA 123456789" />
          </div>
        </div>

        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary" id="btn-submit-merge-person">Gabungkan Sekarang</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const formEl = bodyEl.querySelector("#merge-person-form");
      bodyEl.querySelector('[data-action="cancel"]')?.addEventListener("click", closeDrawer);

      formEl.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const checkedSources = Array.from(formEl.querySelectorAll('input[name="source_check"]:checked')).map(
          (el) => el.value
        );
        const extraRaw = String(formEl.querySelector("#merge-extra-src")?.value || "");
        const extraSources = extraRaw
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean);
        const sourceNames = [...new Set([...checkedSources, ...extraSources])];
        const targetName = String(formEl.querySelector("#merge-target")?.value || "").trim();
        const notes = String(formEl.querySelector("#merge-notes")?.value || "").trim();

        if (!sourceNames.length) {
          showToast("Pilih minimal 1 nama sumber yang akan digabungkan.", { type: "error" });
          return;
        }
        if (!targetName) {
          showToast("Isi nama tujuan utama.", { type: "error" });
          formEl.querySelector("#merge-target")?.focus();
          return;
        }

        const btn = bodyEl.querySelector("#btn-submit-merge-person");
        btn.disabled = true;
        try {
          const res = await api.mergePerson({
            source_names: sourceNames,
            target_name: targetName,
            notes,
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

export function openManageProfilesDrawer({
  profiles = [],
  people = [],
  knownPeople = [],
  onSaved,
}) {
  let activeProfiles = [...(profiles || [])];
  let editingId = null;

  openDrawer({
    title: "Kelola Orang & Alias",
    subtitle: "Atur nama utama dan daftar alias panggilan agar Split Bill maupun utang/piutang baru otomatis menyatu.",
    html: `<div id="profiles-drawer-root"></div>`,
    onMount(bodyEl) {
      const rootEl = bodyEl.querySelector("#profiles-drawer-root");

      const renderProfilesContent = () => {
        const editProf = editingId
          ? activeProfiles.find((p) => Number(p.id) === Number(editingId))
          : null;
        const profiledKeys = new Set(activeProfiles.map((p) => normalizePersonKeyClient(p.canonical_name)));
        const unprofiledPeople = collectKnownPeople(knownPeople, activeProfiles, people).filter(
          (k) => !profiledKeys.has(normalizePersonKeyClient(k.display_name))
        );

        rootEl.innerHTML = `
          <form id="profile-crud-form" class="profile-form-card">
            <h3 style="margin-bottom:8px;">${editProf ? `Edit Profil: ${escapeHtml(editProf.canonical_name)}` : "Tambah Profil Orang Baru"}</h3>
            <div class="form-grid">
              <div class="field">
                <label for="prof-canonical">Nama Utama <span aria-hidden="true">*</span></label>
                <input id="prof-canonical" name="canonical_name" type="text" class="input" autocomplete="off" value="${escapeHtml(editProf ? editProf.canonical_name : "")}" placeholder="Nama resmi atau panggilan utama" required />
              </div>
              <div class="field">
                <label for="prof-aliases">Daftar Alias (pisahkan koma)</label>
                <input id="prof-aliases" name="aliases" type="text" class="input" autocomplete="off" value="${escapeHtml(editProf ? (editProf.aliases || []).join(", ") : "")}" placeholder="Misal: panggilan 1, panggilan 2" />
              </div>
              <div class="field field-full">
                <label for="prof-notes">Info Rekening / Catatan (Opsional)</label>
                <input id="prof-notes" name="notes" type="text" class="input" value="${escapeHtml(editProf ? editProf.notes || "" : "")}" placeholder="Misal: BCA 123456 atau teman kantor" />
              </div>
            </div>
            <div class="form-actions" style="margin-top:10px;">
              ${editProf ? `<button type="button" class="btn btn-subtle btn-sm" id="btn-prof-cancel-edit">Batal Edit</button>` : ""}
              <button type="submit" class="btn btn-primary btn-sm" id="btn-prof-save">
                ${editProf ? "Perbarui Profil" : "+ Simpan Profil"}
              </button>
            </div>
          </form>

          ${
            unprofiledPeople.length
              ? `<div style="margin-top:14px;">
                  <div class="metric-label" style="margin-bottom:6px;">Orang Tercatat Tanpa Profil (${unprofiledPeople.length})</div>
                  <div class="sb-assign-chips">
                    ${unprofiledPeople
                      .map(
                        (u) =>
                          `<button type="button" class="sb-assign-chip person-chip-btn" data-quick-prof="${escapeHtml(u.display_name)}">+ Buat Profil ${escapeHtml(u.display_name)}</button>`
                      )
                      .join("")}
                  </div>
                </div>`
              : ""
          }

          <div style="margin-top:16px;">
            <div class="metric-label" style="margin-bottom:8px;">Daftar Profil Tersimpan (${activeProfiles.length})</div>
            ${
              activeProfiles.length
                ? `<div class="profile-list">
                    ${activeProfiles
                      .map(
                        (prof) => `
                        <article class="profile-row" data-profile-row="${prof.id}">
                          <div style="min-width:0;flex:1;">
                            <div class="list-row-title">
                              <strong>${escapeHtml(prof.canonical_name)}</strong>
                            </div>
                            ${
                              (prof.aliases || []).length
                                ? `<div class="person-alias-list" style="margin-top:4px;">
                                    ${prof.aliases
                                      .map((a) => `<span class="person-alias-tag">${escapeHtml(a)}</span>`)
                                      .join("")}
                                  </div>`
                                : `<div class="text-muted" style="font-size:var(--fs-caption);margin-top:2px;">Belum ada alias tambahan.</div>`
                            }
                            ${prof.notes ? `<div class="list-row-sub" style="margin-top:4px;">${escapeHtml(prof.notes)}</div>` : ""}
                          </div>
                          <div class="row-actions" style="flex-shrink:0;">
                            <button type="button" class="btn btn-subtle btn-xs" data-prof-edit="${prof.id}">Edit</button>
                            <button type="button" class="btn btn-danger-soft btn-xs" data-prof-del="${prof.id}">Hapus</button>
                          </div>
                        </article>
                      `
                      )
                      .join("")}
                  </div>`
                : `<div class="empty-state" style="padding:18px;">
                    <p>Belum ada profil orang tersimpan. Tambahkan di atas atau pakai tombol Gabungkan Nama.</p>
                  </div>`
            }
          </div>
        `;
        if (isPrivacyMode()) {
          applyPrivacyMask(rootEl);
        }

        const formEl = rootEl.querySelector("#profile-crud-form");
        const canonInput = rootEl.querySelector("#prof-canonical");

        rootEl.querySelector("#btn-prof-cancel-edit")?.addEventListener("click", () => {
          editingId = null;
          renderProfilesContent();
        });

        rootEl.querySelectorAll("[data-quick-prof]").forEach((btn) => {
          btn.addEventListener("click", () => {
            editingId = null;
            canonInput.value = btn.dataset.quickProf || "";
            rootEl.querySelector("#prof-aliases")?.focus();
          });
        });

        rootEl.querySelectorAll("[data-prof-edit]").forEach((btn) => {
          btn.addEventListener("click", () => {
            editingId = Number(btn.dataset.profEdit);
            renderProfilesContent();
            rootEl.querySelector("#prof-canonical")?.focus();
          });
        });

        rootEl.querySelectorAll("[data-prof-del]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const pid = Number(btn.dataset.profDel);
            const prof = activeProfiles.find((x) => Number(x.id) === pid);
            const ok = await confirmDialog({
              title: `Hapus profil ${prof?.canonical_name || "ini"}?`,
              message: "Catatan utang, piutang, dan Split Bill tetap tersimpan.",
              okLabel: "Hapus Profil",
              danger: true,
            });
            if (!ok) return;
            try {
              const res = await api.deletePersonProfile(pid);
              showToast(res.message, { type: "success" });
              activeProfiles = activeProfiles.filter((x) => Number(x.id) !== pid);
              if (editingId === pid) editingId = null;
              renderProfilesContent();
              if (typeof onSaved === "function") await onSaved();
            } catch (err) {
              showToast(err.message, { type: "error" });
            }
          });
        });

        formEl.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const fd = new FormData(formEl);
          const canon = String(fd.get("canonical_name") || "").trim();
          const aliasList = String(fd.get("aliases") || "")
            .split(",")
            .map((a) => a.trim())
            .filter(Boolean);
          const notes = String(fd.get("notes") || "").trim();
          const saveBtn = rootEl.querySelector("#btn-prof-save");

          if (!canon) {
            showToast("Nama utama wajib diisi.", { type: "error" });
            canonInput.focus();
            return;
          }

          saveBtn.disabled = true;
          try {
            const res = editingId
              ? await api.updatePersonProfile(editingId, { canonical_name: canon, aliases: aliasList, notes })
              : await api.createPersonProfile({ canonical_name: canon, aliases: aliasList, notes });
            showToast(res.message, { type: "success" });
            const listRes = await api.listPersonProfiles();
            activeProfiles = listRes.profiles || [];
            editingId = null;
            renderProfilesContent();
            if (typeof onSaved === "function") await onSaved();
          } catch (err) {
            showToast(err.message, { type: "error" });
          } finally {
            saveBtn.disabled = false;
          }
        });
      };

      renderProfilesContent();
    },
  });
}

function renderChronologicalItemHtml(item, accounts = []) {
  const isRec = item.direction === "receivable";
  const isDone = item.status === "settled";
  const isPartial = item.status === "partial";
  const payments = Array.isArray(item.payments) ? item.payments : [];
  const amtText = isDone
    ? item.reimbursable_amount_formatted
    : item.remaining_amount_formatted || item.reimbursable_amount_formatted;

  return `
    <article class="person-item-row" data-reimb-card="${item.id}">
      <div class="person-item-top">
        <div style="min-width:0;flex:1;">
          <div class="list-row-title">
            <span class="badge ${isRec ? "badge-teal" : "badge-amber"}">${isRec ? "Piutang" : "Utang"}</span>
            <span class="badge ${isDone ? "badge-green" : isPartial ? "badge-neutral" : "badge-yellow"}">${escapeHtml(item.status_label)}</span>
            ${!isRec && item.account_id && !item.split_bill_id ? '<span class="badge badge-teal">Pinjaman Masuk Dompet</span>' : ""}
            ${item.split_bill_id ? '<span class="badge badge-neutral">Split Bill</span>' : ""}
            <span>${escapeHtml(item.description || item.category_name || "Catatan")}</span>
          </div>
          <div class="list-row-sub" style="margin-top:4px;">
            ${escapeHtml(item.date_label)}
            ${item.debt_category ? ` | ${escapeHtml(item.debt_category)}` : ""}
            ${item.due_date_label ? ` | Jatuh tempo: ${escapeHtml(item.due_date_label)}` : ""}
          </div>
          <div class="list-row-sub">
            Awal: <strong class="num">${escapeHtml(item.reimbursable_amount_formatted)}</strong> |
            Terbayar: <strong class="num">${escapeHtml(item.paid_amount_formatted || "Rp0")}</strong>
            ${item.account_name && item.account_name !== "Tanpa Akun" ? ` | ${isRec ? "Sumber" : "Masuk Dompet"}: ${escapeHtml(item.account_name)}` : ""}
          </div>
          ${
            payments.length
              ? `<div class="debt-payment-history">
                  ${payments
                    .map(
                      (pay) => `
                        <div class="debt-pay-row">
                          <span>
                            ${escapeHtml(pay.date_label)} |
                            <strong class="num">${escapeHtml(pay.amount_formatted)}</strong>
                            ${
                              pay.is_offset
                                ? '<span class="badge badge-neutral">Impas/Kompensasi</span>'
                                : `via ${escapeHtml(pay.account_name || "-")}`
                            }
                            ${pay.notes ? ` (${escapeHtml(pay.notes)})` : ""}
                          </span>
                          <button type="button" class="btn btn-danger-soft btn-xs" data-del-pay-reimb="${item.id}" data-del-pay-id="${pay.id}">Hapus</button>
                        </div>
                      `
                    )
                    .join("")}
                </div>`
              : ""
          }
        </div>
        <div class="person-item-amt">
          <div class="metric-label">${isDone ? "Lunas" : isRec ? "Sisa Piutang" : "Sisa Utang"}</div>
          <div class="tx-amount ${isRec ? "text-pos" : "text-neg"}">${escapeHtml(amtText)}</div>
        </div>
      </div>

      <div class="person-item-actions">
        <button type="button" class="btn btn-subtle btn-xs" data-edit-reimb="${item.id}">Edit</button>
        ${
          !isDone
            ? accounts.length > 0
              ? `
                <button type="button" class="btn btn-subtle btn-xs" data-pay-item="${item.id}">
                  ${isRec ? "Terima Cicilan" : "Bayar Cicilan"}
                </button>
                <button type="button" class="btn btn-primary btn-xs" data-settle-item="${item.id}">
                  Lunas Item
                </button>
              `
              : `<span class="text-muted" style="font-size:var(--fs-caption);">Tambah dompet di menu Dompet untuk melunasi.</span>`
            : `<button type="button" class="btn btn-subtle btn-xs" data-unsettle-reimb="${item.id}">Batalkan Lunas</button>`
        }
        <button type="button" class="btn btn-danger-soft btn-xs" data-del-reimb="${item.id}">Hapus</button>
      </div>
    </article>
  `;
}

function renderFlatItemCardHtml(item, accounts = []) {
  const isRec = item.direction === "receivable";
  const isDone = item.status === "settled";
  const isPartial = item.status === "partial";
  const payments = Array.isArray(item.payments) ? item.payments : [];
  const amtText = isDone
    ? item.reimbursable_amount_formatted
    : item.remaining_amount_formatted || item.reimbursable_amount_formatted;

  return `
    <article class="talangan-row" data-reimb-card="${item.id}">
      <div class="talangan-row-top">
        <div style="min-width:0;flex:1;">
          <div class="list-row-title">
            <span>${escapeHtml(item.counterparty)}</span>
            <span class="badge ${isRec ? "badge-teal" : "badge-amber"}">${isRec ? "Piutang" : "Utang"}</span>
            <span class="badge ${isDone ? "badge-green" : isPartial ? "badge-neutral" : "badge-yellow"}">${escapeHtml(item.status_label)}</span>
            ${!isRec && item.account_id && !item.split_bill_id ? '<span class="badge badge-teal">Pinjaman Masuk Dompet</span>' : ""}
            ${item.split_bill_id ? '<span class="badge badge-neutral">Split Bill</span>' : ""}
          </div>
          <div class="list-row-sub" style="margin-top:4px;">
            ${escapeHtml(item.date_label)} | ${escapeHtml(item.description || item.category_name)}
            ${item.debt_category ? ` | ${escapeHtml(item.debt_category)}` : ""}
            ${item.due_date_label ? ` | Jatuh tempo: ${escapeHtml(item.due_date_label)}` : ""}
          </div>
          <div class="list-row-sub">
            Total <strong class="num">${escapeHtml(item.total_amount_formatted)}</strong> |
            Terbayar: <strong class="num">${escapeHtml(item.paid_amount_formatted || "Rp0")}</strong>
            ${item.account_name && item.account_name !== "Tanpa Akun" ? ` | ${isRec ? "Sumber" : "Masuk Dompet"}: ${escapeHtml(item.account_name)}` : ""}
          </div>
          ${
            payments.length
              ? `<div class="debt-payment-history">
                  ${payments
                    .map(
                      (pay) => `
                        <div class="debt-pay-row">
                          <span>
                            ${escapeHtml(pay.date_label)} |
                            <strong class="num">${escapeHtml(pay.amount_formatted)}</strong>
                            ${
                              pay.is_offset
                                ? '<span class="badge badge-neutral">Impas/Kompensasi</span>'
                                : `via ${escapeHtml(pay.account_name || "-")}`
                            }
                            ${pay.notes ? ` (${escapeHtml(pay.notes)})` : ""}
                          </span>
                          <button type="button" class="btn btn-danger-soft btn-xs" data-del-pay-reimb="${item.id}" data-del-pay-id="${pay.id}">Hapus</button>
                        </div>
                      `
                    )
                    .join("")}
                </div>`
              : ""
          }
        </div>
        <div style="text-align:right;flex-shrink:0;">
          <div class="metric-label">${isDone ? "Sudah Lunas" : isRec ? "Sisa Piutang" : "Sisa Utang"}</div>
          <div class="tx-amount ${isRec ? "text-pos" : "text-neg"}" style="font-size:var(--fs-headline);">
            ${escapeHtml(amtText)}
          </div>
        </div>
      </div>

      <div class="talangan-row-bottom">
        <div class="settle-inline">
          <button type="button" class="btn btn-subtle btn-xs" data-edit-reimb="${item.id}">Edit</button>
          ${
            !isDone
              ? accounts.length > 0
                ? `
                  <select class="select settle-select" data-settle-acc="${item.id}" aria-label="Pilih dompet pelunasan">
                    ${accounts
                      .map(
                        (a) =>
                          `<option value="${a.id}" ${Number(a.id) === Number(item.account_id) ? "selected" : ""}>${escapeHtml(a.name)}</option>`
                      )
                      .join("")}
                  </select>
                  <button type="button" class="btn btn-subtle btn-xs" data-pay-item="${item.id}">
                    ${isRec ? "Terima Cicilan" : "Bayar Cicilan"}
                  </button>
                  <button type="button" class="btn btn-primary btn-xs" data-settle-item="${item.id}">
                    Lunas Penuh
                  </button>
                `
                : `<span class="text-muted" style="font-size:var(--fs-caption);">Tambah dompet untuk melunasi.</span>`
              : `<button type="button" class="btn btn-subtle btn-xs" data-unsettle-reimb="${item.id}">Batalkan Lunas</button>`
          }
        </div>
        <div class="row-actions">
          <button type="button" class="btn btn-danger-soft btn-xs" data-del-reimb="${item.id}">Hapus</button>
        </div>
      </div>
    </article>
  `;
}

function renderPersonCardHtml(person, accounts = [], isExpanded = false) {
  const key = person.person_key;
  const activeCount = Number(person.active_item_count || 0);
  const totalCount = Number(person.total_item_count || 0);
  const aliases = Array.isArray(person.aliases) ? person.aliases : [];
  const defaultAcc = person.default_account_id || accounts[0]?.id || 0;
  const saldoNum = Number(person.saldo_bersih || 0);
  const isEven = person.net_direction === "even";
  const isSettled = person.net_direction === "settled" || activeCount === 0;

  let statusClass = "text-pos";
  if (saldoNum < 0) statusClass = "text-neg";
  else if (isEven) statusClass = "person-status-even";
  else if (isSettled) statusClass = "text-muted";

  const countBadge =
    activeCount > 0
      ? `<span class="badge badge-neutral">${activeCount} item aktif</span>`
      : `<span class="badge badge-green">${totalCount} catatan lunas</span>`;

  const aliasHtml = aliases.length
    ? `<div class="person-alias-list">
        ${aliases.slice(0, 3).map((a) => `<span class="person-alias-tag">${escapeHtml(a)}</span>`).join("")}
        ${aliases.length > 3 ? `<span class="person-alias-tag">+${aliases.length - 3} lainnya</span>` : ""}
      </div>`
    : "";

  const offsetStripHtml = person.has_mutual_offset
    ? `<div class="person-offset-strip">
        Piutang <strong class="num text-pos">${escapeHtml(person.total_piutang_aktif_formatted)}</strong>
        | Utang <strong class="num text-neg">${escapeHtml(person.total_utang_aktif_formatted)}</strong>
        | Saling potong otomatis <strong class="num">${escapeHtml(person.offsettable_amount_formatted)}</strong>
      </div>`
    : "";

  let actionsHtml = "";
  if (activeCount > 0) {
    if (isEven) {
      actionsHtml = `
        <div class="person-card-actions">
          <div class="settle-inline">
            <button type="button" class="btn btn-primary btn-xs" data-person-even="${escapeHtml(key)}">
              Tandai Impas (Rp0)
            </button>
          </div>
          <div class="row-actions">
            <button type="button" class="btn btn-subtle btn-xs" data-person-add="${escapeHtml(person.display_name)}">+ Catat</button>
          </div>
        </div>
      `;
    } else {
      const instLabel = saldoNum > 0 ? "Terima Cicilan" : "Bayar Cicilan";
      actionsHtml = `
        <div class="person-card-actions">
          ${
            accounts.length > 0
              ? `<div class="settle-inline">
                  <select class="select settle-select" data-person-acc="${escapeHtml(key)}" aria-label="Pilih dompet pelunasan ${escapeHtml(person.display_name)}">
                    ${accounts
                      .map(
                        (a) =>
                          `<option value="${a.id}" ${Number(a.id) === Number(defaultAcc) ? "selected" : ""}>${escapeHtml(a.name)}</option>`
                      )
                      .join("")}
                  </select>
                  <button type="button" class="btn btn-subtle btn-xs" data-person-installment="${escapeHtml(key)}">
                    ${instLabel}
                  </button>
                  <button type="button" class="btn btn-primary btn-xs" data-person-settle="${escapeHtml(key)}">
                    Lunas Bersih
                  </button>
                </div>`
              : `<span class="text-muted" style="font-size:var(--fs-subhead);">Tambah dompet di menu Dompet untuk memproses pelunasan.</span>`
          }
          <div class="row-actions">
            <button type="button" class="btn btn-subtle btn-xs" data-person-add="${escapeHtml(person.display_name)}">+ Catat</button>
          </div>
        </div>
      `;
    }
  }

  return `
    <article class="person-ledger-card" data-person-card="${escapeHtml(key)}">
      <div class="person-card-top">
        <div class="person-card-main">
          <div class="person-card-head">
            <h3 class="person-name">${escapeHtml(person.display_name)}</h3>
            ${countBadge}
          </div>
          ${aliasHtml}
          ${person.notes ? `<div class="list-row-sub" style="margin-top:4px;">${escapeHtml(person.notes)}</div>` : ""}
          ${offsetStripHtml}
        </div>
        <div class="person-status-box">
          <span class="metric-label">Saldo Bersih</span>
          <span class="person-status-amount num ${statusClass}">${escapeHtml(person.status_label)}</span>
        </div>
      </div>

      ${actionsHtml}

      <details class="person-details-disclosure" data-person-details="${escapeHtml(key)}" ${isExpanded ? "open" : ""}>
        <summary class="person-details-toggle">Lihat Rincian (${totalCount} item)</summary>
        <div class="person-details-body">
          ${(person.items || []).map((item) => renderChronologicalItemHtml(item, accounts)).join("")}
        </div>
      </details>
    </article>
  `;
}

export function renderDebtLedgerSection(
  container,
  { data, accounts = [], categories = [], app, showKpiCards = true, context = "transactions" }
) {
  const { state } = app;
  const viewMode = state.debtViewMode === "item" ? "item" : "person";
  const statusFilter = state.debtStatus || state.talanganFilter || "open";
  const dirFilter = state.debtDirection || "all";
  const searchQuery = String(state.debtSearch || "");
  state.debtViewMode = viewMode;
  state.debtStatus = statusFilter;
  state.talanganFilter = statusFilter;
  state.debtDirection = dirFilter;

  const people = Array.isArray(data?.people) ? data.people : [];
  const items = Array.isArray(data?.items) ? data.items : [];
  const profiles = Array.isArray(data?.profiles) ? data.profiles : [];
  const knownPeople = Array.isArray(data?.known_people) ? data.known_people : state.meta?.known_people || [];
  const summary = data?.summary || {};
  const activeAccounts = accounts.filter((a) => a.is_active !== false);
  const expandedSet = new Set(Array.isArray(state.debtExpandedKeys) ? state.debtExpandedKeys : []);

  const kpiHtml = showKpiCards
    ? `
      <section class="grid-3">
        <div class="metric-card">
          <div class="metric-label">Piutang Aktif</div>
          <div class="kpi-value text-pos">${escapeHtml(summary.receivable_open_formatted || "Rp0")}</div>
          <div class="metric-sub">
            ${Number(summary.receivable_person_count || 0)} orang belum lunas ke kamu
            ${
              Number(summary.total_offsettable_amount || 0) > 0
                ? ` | Saling potong ${escapeHtml(summary.total_offsettable_amount_formatted)}`
                : ""
            }
          </div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Utang Aktif</div>
          <div class="kpi-value text-neg">${escapeHtml(summary.payable_open_formatted || "Rp0")}</div>
          <div class="metric-sub">${Number(summary.payable_person_count || 0)} orang harus kamu bayar</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Posisi Bersih</div>
          <div class="kpi-value ${Number(summary.net_open_total || 0) < 0 ? "text-neg" : "text-pos"}">${escapeHtml(summary.net_open_formatted || "Rp0")}</div>
          <div class="metric-sub">
            ${Number(summary.even_person_count || 0) > 0 ? `${Number(summary.even_person_count)} orang impas | ` : ""}${Number(summary.settled_count || 0)} catatan lunas
          </div>
        </div>
      </section>
    `
    : "";

  const activeCountLabel =
    viewMode === "person" ? Number(summary.active_person_count || 0) : Number(summary.open_count || 0);
  const settledCountLabel =
    viewMode === "person" ? Number(summary.settled_person_count || 0) : Number(summary.settled_count || 0);
  const totalCountLabel =
    viewMode === "person" ? Number(summary.total_person_count || 0) : Number(summary.total_count || 0);

  container.innerHTML = `
    ${kpiHtml}

    <section class="${context === "transactions" ? "section-block card" : ""}">
      <div class="debt-toolbar">
        <div class="debt-toolbar-filters">
          <div class="tabs-bar" role="group" aria-label="Mode tampilan utang piutang">
            <button type="button" class="tab-btn ${viewMode === "person" ? "is-active" : ""}" data-debt-view="person" id="btn-debt-view-person">Per Orang</button>
            <button type="button" class="tab-btn ${viewMode === "item" ? "is-active" : ""}" data-debt-view="item" id="btn-debt-view-item">Per Item</button>
          </div>

          <div class="tabs-bar" role="group" aria-label="Filter status lunas">
            <button type="button" class="tab-btn ${statusFilter === "open" ? "is-active" : ""}" data-debt-status="open" id="filter-reimb-open">Belum Lunas (${activeCountLabel})</button>
            <button type="button" class="tab-btn ${statusFilter === "settled" ? "is-active" : ""}" data-debt-status="settled" id="filter-reimb-settled">Lunas (${settledCountLabel})</button>
            <button type="button" class="tab-btn ${statusFilter === "all" ? "is-active" : ""}" data-debt-status="all" id="filter-reimb-all">Semua (${totalCountLabel})</button>
          </div>

          <div class="tabs-bar" role="group" aria-label="Filter arah saldo">
            <button type="button" class="tab-btn ${dirFilter === "all" ? "is-active" : ""}" data-debt-dir="all">Semua Arah</button>
            <button type="button" class="tab-btn ${dirFilter === "receivable" ? "is-active" : ""}" data-debt-dir="receivable">Piutang</button>
            <button type="button" class="tab-btn ${dirFilter === "payable" ? "is-active" : ""}" data-debt-dir="payable">Utang</button>
          </div>
        </div>

        <div class="debt-toolbar-actions">
          <search class="debt-search-wrap">
            <label for="debt-search-input" class="visually-hidden">Cari orang, alias, atau keterangan</label>
            <input
              id="debt-search-input"
              type="search"
              class="input debt-search-input"
              autocomplete="off"
              value="${escapeHtml(searchQuery)}"
              placeholder="Cari orang, alias, keterangan..."
            />
          </search>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-debt-manage-profiles">Kelola Orang & Alias</button>
          <button type="button" class="btn btn-subtle btn-sm" id="btn-debt-merge-person">Gabungkan Nama</button>
          <button type="button" class="btn btn-primary btn-sm" id="btn-open-new-talangan">+ Catat Utang / Piutang</button>
        </div>
      </div>

      <div id="debt-orphan-banner-slot"></div>
      <div class="list-stack" id="debt-ledger-list-slot" style="margin-top:12px;"></div>
    </section>
  `;

  const listSlot = container.querySelector("#debt-ledger-list-slot");
  const orphanSlot = container.querySelector("#debt-orphan-banner-slot");
  if (orphanSlot) {
    api
      .getOrphanReimbursements()
      .then((orphRes) => {
        const count = Number(orphRes?.count || 0);
        if (!count || !orphanSlot.isConnected) return;
        orphanSlot.innerHTML = `
          <div class="callout callout-warn" style="margin-top:12px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div style="min-width:220px;font-size:var(--fs-subhead);">
              <strong>Ditemukan ${count} data sisa Split Bill (${escapeHtml(orphRes.total_amount_formatted || "Rp0")}).</strong>
              <span class="text-muted"> Transaksi induknya sudah dihapus sebelumnya, sehingga catatan ini bisa dibersihkan agar saldo dompet kembali akurat.</span>
            </div>
            <button type="button" class="btn btn-danger-soft btn-xs" id="btn-debt-clean-orphans">Bersihkan Data Sisa Split Bill</button>
          </div>
        `;
        if (isPrivacyMode()) {
          applyPrivacyMask(orphanSlot);
        }
        orphanSlot.querySelector("#btn-debt-clean-orphans")?.addEventListener("click", async () => {
          const ok = await confirmDialog({
            title: "Bersihkan Data Sisa Split Bill?",
            message: `${count} catatan Utang & Piutang sisa (${orphRes.total_amount_formatted || "Rp0"}) akan dihapus dan saldo dompet terkait otomatis dipulihkan.`,
            okLabel: "Bersihkan Sekarang",
            danger: true,
          });
          if (!ok) return;
          try {
            const cleanRes = await api.cleanupOrphanReimbursements({});
            showToast(cleanRes.message || "Data sisa berhasil dibersihkan.", { type: "success" });
            await app.refreshAll();
          } catch (err) {
            showToast(err.message || "Gagal membersihkan data sisa.", { type: "error" });
          }
        });
      })
      .catch(() => {});
  }

  const bindListEvents = () => {
    listSlot.querySelectorAll("[data-person-details]").forEach((detailsEl) => {
      detailsEl.addEventListener("toggle", () => {
        const key = detailsEl.dataset.personDetails;
        if (!key) return;
        const set = new Set(Array.isArray(state.debtExpandedKeys) ? state.debtExpandedKeys : []);
        if (detailsEl.open) set.add(key);
        else set.delete(key);
        state.debtExpandedKeys = Array.from(set);
      });
    });

    listSlot.querySelectorAll("[data-person-installment]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.personInstallment;
        const person = people.find((p) => p.person_key === key);
        const sel = listSlot.querySelector(`[data-person-acc="${CSS.escape(key)}"]`);
        openPersonInstallmentDrawer({
          person,
          accounts: activeAccounts,
          defaultAccountId: Number(sel?.value || 0),
          state,
          onSaved: () => app.refreshAll(),
        });
      });
    });

    listSlot.querySelectorAll("[data-person-settle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.dataset.personSettle;
        const sel = listSlot.querySelector(`[data-person-acc="${CSS.escape(key)}"]`);
        const accId = Number(sel?.value || 0);
        if (!accId) {
          showToast("Pilih dompet pelunasan dulu ya.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const res = await api.settlePerson({
            person_key: key,
            mode: "net_settle",
            account_id: accId,
            payment_date: state.asOfDate,
          });
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });

    listSlot.querySelectorAll("[data-person-even]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.dataset.personEven;
        btn.disabled = true;
        try {
          const res = await api.settlePerson({
            person_key: key,
            mode: "net_settle",
            payment_date: state.asOfDate,
          });
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });

    listSlot.querySelectorAll("[data-person-add]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openDebtFormDrawer({
          state,
          accounts: activeAccounts,
          categories,
          knownPeople,
          profiles,
          defaultCounterparty: btn.dataset.personAdd || "",
          onSaved: () => app.refreshAll(),
        });
      });
    });

    listSlot.querySelectorAll("[data-edit-reimb]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.editReimb);
        const item = items.find((x) => Number(x.id) === id);
        if (!item) return;
        openDebtFormDrawer({
          state,
          accounts: activeAccounts,
          categories,
          knownPeople,
          profiles,
          editItem: item,
          onSaved: () => app.refreshAll(),
        });
      });
    });

    listSlot.querySelectorAll("[data-pay-item]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.payItem);
        const item = items.find((x) => Number(x.id) === id);
        if (!item) return;
        const itemKey = normalizePersonKeyClient(item.counterparty);
        let person = people.find((p) => p.person_key === itemKey) ||
          people.find((p) => (p.items || []).some((it) => Number(it.id) === id));
        if (!person) {
          person = {
            person_key: itemKey,
            display_name: item.counterparty,
            saldo_bersih: item.direction === "receivable" ? Number(item.remaining_amount || 0) : -Number(item.remaining_amount || 0),
            abs_saldo_bersih: Number(item.remaining_amount || 0),
            status_label: item.status_label,
            default_account_id: item.account_id,
            items: [item],
          };
        }
        const flatSel = listSlot.querySelector(`[data-settle-acc="${id}"]`);
        const personSel = listSlot.querySelector(`[data-person-acc="${CSS.escape(person.person_key)}"]`);
        openPersonInstallmentDrawer({
          person,
          accounts: activeAccounts,
          defaultAccountId: Number(flatSel?.value || personSel?.value || item.account_id || 0),
          initialItemId: id,
          state,
          onSaved: () => app.refreshAll(),
        });
      });
    });

    listSlot.querySelectorAll("[data-settle-item]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.settleItem);
        const item = items.find((x) => Number(x.id) === id);
        const flatSel = listSlot.querySelector(`[data-settle-acc="${id}"]`);
        const cardEl = btn.closest("[data-person-card]");
        const personKey = cardEl?.dataset.personCard || "";
        const personSel = personKey
          ? listSlot.querySelector(`[data-person-acc="${CSS.escape(personKey)}"]`)
          : null;
        const accId = Number(flatSel?.value || personSel?.value || item?.account_id || activeAccounts[0]?.id || 0);
        if (!accId) {
          showToast("Pilih dompet pelunasan dulu ya.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const res = await api.settleReimbursement(id, {
            settlement_account_id: accId,
            settlement_date: state.asOfDate,
          });
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });

    listSlot.querySelectorAll("[data-unsettle-reimb]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.unsettleReimb);
        btn.disabled = true;
        try {
          const res = await api.unsettleReimbursement(id);
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
          btn.disabled = false;
        }
      });
    });

    listSlot.querySelectorAll("[data-del-reimb]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.delReimb);
        const ok = await confirmDialog({
          title: "Hapus catatan utang/piutang ini?",
          message: "Saldo dompet dan porsi pribadi di budget harian akan otomatis disesuaikan kembali.",
          okLabel: "Hapus",
          danger: true,
        });
        if (!ok) return;
        try {
          const res = await api.deleteReimbursement(id);
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });

    listSlot.querySelectorAll("[data-del-pay-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const reimbId = Number(btn.dataset.delPayReimb);
        const paymentId = Number(btn.dataset.delPayId);
        const ok = await confirmDialog({
          title: "Batalkan & hapus cicilan/pelunasan ini?",
          message: "Sisa utang/piutang akan dibuka kembali dan saldo dompet terkait akan dikembalikan.",
          okLabel: "Hapus Pembayaran",
          danger: true,
        });
        if (!ok) return;
        try {
          const res = await api.deleteReimbursementPayment(reimbId, paymentId);
          showToast(res.message, { type: "success" });
          await app.refreshAll();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });
  };

  const renderFilteredList = () => {
    const needle = String(state.debtSearch || "").trim().toLowerCase();
    const curStatus = state.debtStatus || "open";
    const curDir = state.debtDirection || "all";
    const curMode = state.debtViewMode === "item" ? "item" : "person";

    if (curMode === "person") {
      const visiblePeople = people.filter((p) => {
        const activeCnt = Number(p.active_item_count || 0);
        if (curStatus === "open" && activeCnt <= 0) return false;
        if (curStatus === "settled" && activeCnt > 0) return false;
        if (curDir === "receivable" && p.net_direction !== "receivable") return false;
        if (curDir === "payable" && p.net_direction !== "payable") return false;
        if (needle) {
          const itemTexts = (p.items || []).map(
            (it) => `${it.description || ""} ${it.debt_category || ""} ${it.category_name || ""}`
          );
          const hay = [
            p.display_name,
            ...(p.aliases || []),
            ...(p.raw_variants || []),
            p.notes || "",
            ...itemTexts,
          ]
            .join(" ")
            .toLowerCase();
          if (!hay.includes(needle)) return false;
        }
        return true;
      });

      listSlot.innerHTML = visiblePeople.length
        ? visiblePeople.map((p) => renderPersonCardHtml(p, activeAccounts, expandedSet.has(p.person_key))).join("")
        : `
          <div class="empty-state">
            <h3>${curStatus === "open" && !needle ? "Semua utang & piutang sudah beres!" : "Belum ada catatan yang cocok"}</h3>
            <p>${curStatus === "open" && !needle ? "Tidak ada saldo utang maupun piutang aktif saat ini." : "Ubah filter, kata kunci pencarian, atau catat utang/piutang baru."}</p>
          </div>
        `;
    } else {
      const visibleItems = items.filter((item) => {
        if (curStatus === "open" && !["open", "partial"].includes(item.status)) return false;
        if (curStatus === "settled" && item.status !== "settled") return false;
        if (curDir !== "all" && item.direction !== curDir) return false;
        if (needle) {
          const hay = [
            item.counterparty,
            item.description || "",
            item.debt_category || "",
            item.category_name || "",
          ]
            .join(" ")
            .toLowerCase();
          if (!hay.includes(needle)) return false;
        }
        return true;
      });

      listSlot.innerHTML = visibleItems.length
        ? visibleItems.map((it) => renderFlatItemCardHtml(it, activeAccounts)).join("")
        : `
          <div class="empty-state">
            <h3>${curStatus === "open" && !needle ? "Semua utang & piutang sudah beres!" : "Belum ada catatan yang cocok"}</h3>
            <p>Ubah filter atau klik '+ Catat Utang / Piutang' untuk menambah catatan.</p>
          </div>
        `;
    }
    bindListEvents();
    if (isPrivacyMode()) {
      applyPrivacyMask(listSlot);
    }
  };

  renderFilteredList();

  container.querySelectorAll("[data-debt-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.debtViewMode = btn.dataset.debtView === "item" ? "item" : "person";
      renderDebtLedgerSection(container, { data, accounts, categories, app, showKpiCards, context });
    });
  });

  container.querySelectorAll("[data-debt-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = btn.dataset.debtStatus || "open";
      state.debtStatus = val;
      state.talanganFilter = val;
      renderDebtLedgerSection(container, { data, accounts, categories, app, showKpiCards, context });
    });
  });

  container.querySelectorAll("[data-debt-dir]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.debtDirection = btn.dataset.debtDir || "all";
      renderDebtLedgerSection(container, { data, accounts, categories, app, showKpiCards, context });
    });
  });

  const searchInput = container.querySelector("#debt-search-input");
  searchInput?.addEventListener(
    "input",
    debounce((ev) => {
      state.debtSearch = ev.target.value;
      renderFilteredList();
    }, 150)
  );

  container.querySelector("#btn-open-new-talangan")?.addEventListener("click", () => {
    openDebtFormDrawer({
      state,
      accounts: activeAccounts,
      categories,
      knownPeople,
      profiles,
      onSaved: () => app.refreshAll(),
    });
  });

  container.querySelector("#btn-debt-merge-person")?.addEventListener("click", () => {
    openMergePersonDrawer({
      people,
      knownPeople,
      profiles,
      onSaved: () => app.refreshAll(),
    });
  });

  container.querySelector("#btn-debt-manage-profiles")?.addEventListener("click", () => {
    openManageProfilesDrawer({
      profiles,
      people,
      knownPeople,
      onSaved: () => app.refreshAll(),
    });
  });

  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}
