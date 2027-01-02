/* Modal + Catat Cepat (Pengeluaran/Pemasukan/Transfer + Scan Struk AI + Split Bill Ala GoPay) */

import { api } from "../api.js";
import {
  buildKnownPeopleDatalistOptions,
  openDebtFormDrawer,
  resolveAliasHint,
} from "./debtLedger.js";
import {
  applyPrivacyMask,
  closeDrawer,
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

export function openQuickAddModal(
  app,
  { initialTab = "expense", initialDate = null, triggerFilePicker = false, editSplitBill = null, onSaved = null } = {}
) {
  const isEditingSplitBill = Boolean(editSplitBill && editSplitBill.id);
  const meta = app.state.meta || {};
  const categories = meta.categories || [];
  const accounts = meta.accounts || [];
  const incomeSources = meta.income_sources || ["Gaji Bulanan", "Bonus", "Freelance", "Dividen / Bunga", "Lainnya"];
  const scannerConfigured = Boolean(meta.receipt_scanner?.configured);
  const defaultDate = isEditingSplitBill
    ? editSplitBill.transaction_date || app.state.asOfDate || meta.today || getLocalTodayIso()
    : initialDate || app.state.asOfDate || meta.today || getLocalTodayIso();

  const catOptions = categories
    .map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`)
    .join("");
  const accOptionsOptional =
    `<option value="">Pilih dompet (opsional)</option>` +
    accounts
      .map(
        (a) =>
          `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(formatRupiah(a.current_balance))})</option>`
      )
      .join("");
  const accOptionsRequired = accounts.length
    ? accounts
        .map(
          (a) =>
            `<option value="${a.id}">${escapeHtml(a.name)} (${escapeHtml(formatRupiah(a.current_balance))})</option>`
        )
        .join("")
    : `<option value="">Belum ada rekening aktif</option>`;
  const incSourceOptions = incomeSources
    .map((src) => `<option value="${escapeHtml(src)}">${escapeHtml(src)}</option>`)
    .join("");

  const categoryNameById = new Map(categories.map((c) => [String(c.id), c.name]));
  const categoryScopeById = new Map(
    categories.map((c) => [String(c.id), c.budget_scope === "special" ? "special" : "daily"])
  );
  const accountNameById = new Map(accounts.map((a) => [String(a.id), a.name]));

  let activeTab = isEditingSplitBill
    ? "split_bill"
    : ["expense", "income", "transfer", "split_bill"].includes(initialTab)
      ? initialTab
      : "expense";
  let previewObjectUrl = null;
  let sbPreviewObjectUrl = null;
  let pasteHandler = null;

  let scanController = null;
  let scanRequestSeq = 0;
  let lastPickedFile = null;
  let isScanning = false;

  let sbScanController = null;
  let sbScanRequestSeq = 0;
  let sbLastPickedFile = null;
  let sbIsScanning = false;

  let quickParseSeq = 0;
  let quickDebounceGen = 0;
  let quickLoadingTimer = null;
  const autofillTimers = new Map();
  let isSubmittingForm = false;

  function revokePreviewUrl() {
    if (previewObjectUrl) {
      URL.revokeObjectURL(previewObjectUrl);
      previewObjectUrl = null;
    }
  }

  function revokeSbPreviewUrl() {
    if (sbPreviewObjectUrl) {
      URL.revokeObjectURL(sbPreviewObjectUrl);
      sbPreviewObjectUrl = null;
    }
  }

  openDrawer({
    title: isEditingSplitBill ? `Edit Split Bill: ${editSplitBill.merchant || "Patungan"}` : "Catat Cepat",
    subtitle: isEditingSplitBill
      ? "Perubahan dompet, nominal, item, atau tanggal otomatis memperbarui seluruh Utang & Piutang dan saldo dompet terkait."
      : "Scan struk atau screenshot m-Banking, Split Bill ala GoPay, atau catat manual.",
    html: `
      <div class="qa-wrap">
        <!-- Catat Cepat 1 Baris di Dalam Drawer (Ketik Langsung / Enter) -->
        <div class="qa-quickbar-wrap" id="qa-drawer-quickbar" ${isEditingSplitBill ? "hidden" : ""}>
          <div class="qa-quickbar-header">
            <label class="qa-quickbar-title" for="qa-drawer-quick-input">Catat Cepat 1 Baris</label>
            <span class="badge badge-teal">Ketik langsung · otomatis isi form</span>
          </div>
          <div class="qa-quickbar-row">
            <input
              type="text"
              id="qa-drawer-quick-input"
              class="input"
              placeholder="Contoh: makan siang 35rb bca · kopi 45k khusus · tf bca ke gopay 200rb"
              autocomplete="off"
              enterkeyhint="done"
            />
          </div>
          <div class="qa-quickbar-preview" id="qa-drawer-quick-preview" aria-live="polite" hidden></div>
        </div>

        <!-- Tab Jenis Transaksi -->
        <div class="tabs-bar qa-tabs" role="tablist" aria-label="Jenis pencatatan" ${isEditingSplitBill ? "hidden" : ""}>
          <button type="button" class="tab-btn ${activeTab === "expense" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "expense"}" data-qa-tab="expense" id="qa-tab-expense">Pengeluaran</button>
          <button type="button" class="tab-btn ${activeTab === "income" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "income"}" data-qa-tab="income" id="qa-tab-income">Pemasukan</button>
          <button type="button" class="tab-btn ${activeTab === "transfer" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "transfer"}" data-qa-tab="transfer" id="qa-tab-transfer">Transfer</button>
          <button type="button" class="tab-btn ${activeTab === "split_bill" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "split_bill"}" data-qa-tab="split_bill" id="qa-tab-split_bill">Split Bill</button>
          <button type="button" class="tab-btn" role="tab" aria-selected="false" data-qa-debt="1" id="qa-tab-debt">Utang & Piutang</button>
        </div>

        <!-- Form Utama Transaksi Tunggal -->
        <form id="qa-form" class="form-stack" novalidate ${activeTab === "split_bill" ? "hidden" : ""}>
          <div class="form-grid">
            <div class="field">
              <label class="field-label" for="qa-date">Tanggal</label>
              <input id="qa-date" class="input" type="date" value="${escapeHtml(defaultDate)}" required />
            </div>
            <div class="field">
              <label class="field-label" for="qa-amount">Nominal (Rp)</label>
              <input id="qa-amount" class="input num" type="text" inputmode="decimal" data-nominal placeholder="Contoh: 45.000 atau 745.142,89" required />
            </div>
          </div>

          <!-- Field Khusus Pengeluaran -->
          <div id="qa-fields-expense" class="form-stack" ${activeTab === "expense" ? "" : "hidden"}>
            <div class="form-grid">
              <div class="field">
                <label class="field-label" for="qa-category">Kategori</label>
                <select id="qa-category" class="select">${catOptions}</select>
                <div class="qa-cat-suggestions" id="qa-cat-suggestions" role="group" aria-label="Rekomendasi kategori" hidden></div>
                <div class="qa-cat-scope-hint" id="qa-cat-scope-hint" hidden></div>
              </div>
              <div class="field">
                <label class="field-label" for="qa-exp-account">Dompet / Rekening</label>
                <select id="qa-exp-account" class="select">${accOptionsOptional}</select>
              </div>
            </div>
            <div class="field">
              <label class="field-label" for="qa-exp-desc">Judul Transaksi</label>
              <input id="qa-exp-desc" class="input" type="text" maxlength="140" placeholder="Contoh: Kopi Fore, Indomaret, PLN Token" />
            </div>
            <div class="field">
              <label class="field-label" for="qa-exp-notes">Catatan Detail (opsional)</label>
              <input id="qa-exp-notes" class="input" type="text" maxlength="160" placeholder="Rincian item atau keterangan singkat" />
            </div>
            <label class="inline-check">
              <input type="checkbox" id="qa-exp-reward" />
              <span>Jangan potong jatah hari ini</span>
            </label>
          </div>

          <!-- Field Khusus Pemasukan -->
          <div id="qa-fields-income" class="form-stack" ${activeTab === "income" ? "" : "hidden"}>
            <div class="form-grid">
              <div class="field">
                <label class="field-label" for="qa-inc-source">Sumber Pemasukan</label>
                <select id="qa-inc-source" class="select">${incSourceOptions}</select>
              </div>
              <div class="field">
                <label class="field-label" for="qa-inc-account">Masuk ke Rekening</label>
                <select id="qa-inc-account" class="select">${accOptionsRequired}</select>
              </div>
            </div>
            <div class="field">
              <label class="field-label" for="qa-inc-notes">Keterangan</label>
              <input id="qa-inc-notes" class="input" type="text" maxlength="180" placeholder="Contoh: Gaji bulanan, cashback, bonus proyek" />
            </div>
          </div>

          <!-- Field Khusus Transfer -->
          <div id="qa-fields-transfer" class="form-stack" ${activeTab === "transfer" ? "" : "hidden"}>
            <div class="form-grid">
              <div class="field">
                <label class="field-label" for="qa-tr-from">Dari Rekening</label>
                <select id="qa-tr-from" class="select">${accOptionsRequired}</select>
              </div>
              <div class="field">
                <label class="field-label" for="qa-tr-to">Ke Rekening</label>
                <select id="qa-tr-to" class="select">${accOptionsRequired}</select>
              </div>
            </div>
            <div class="form-grid">
              <div class="field">
                <label class="field-label" for="qa-tr-fee">Biaya Admin (opsional)</label>
                <input id="qa-tr-fee" class="input num" type="text" inputmode="decimal" data-nominal placeholder="Contoh: 2.500" />
              </div>
              <div class="field">
                <label class="field-label" for="qa-tr-notes">Catatan</label>
                <input id="qa-tr-notes" class="input" type="text" maxlength="180" placeholder="Contoh: Top up e-wallet" />
              </div>
            </div>
          </div>

          <div class="form-actions">
            <button type="button" class="btn btn-subtle" id="qa-btn-cancel">Batal</button>
            <button type="submit" class="btn btn-primary" id="qa-btn-submit">Simpan Pengeluaran</button>
          </div>
        </form>

        <!-- Area Scan Struk / Screenshot Pintar (Transaksi Tunggal, Strip Kompak) -->
        <div id="qa-single-scan-wrap" ${activeTab === "split_bill" ? "hidden" : ""}>
          <div class="receipt-dropzone receipt-dropzone-compact" id="qa-dropzone" tabindex="0" role="button" aria-label="Unggah atau tempel gambar struk atau screenshot transaksi">
            <input type="file" id="qa-receipt-file" accept="image/*" hidden />
            <div class="receipt-dropzone-idle" id="qa-drop-idle">
              <div class="receipt-drop-icon" aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
              </div>
              <div class="receipt-drop-text">
                <div class="receipt-drop-title">Scan Struk / Screenshot</div>
                <div class="receipt-drop-sub">Pilih foto, tarik ke sini, atau <kbd>Ctrl+V</kbd></div>
              </div>
              <button type="button" class="btn btn-subtle btn-xs" id="qa-btn-pick">Pilih Gambar</button>
            </div>

            <div class="receipt-dropzone-preview" id="qa-drop-preview" hidden>
              <img id="qa-preview-img" class="receipt-thumb" width="48" height="48" alt="Pratinjau struk" />
              <div class="receipt-preview-meta">
                <div id="qa-scan-status" class="receipt-scan-status"></div>
                <div id="qa-scan-warnings" class="receipt-scan-warnings"></div>
              </div>
              <button type="button" class="btn btn-ghost btn-xs" id="qa-btn-rescan">Ganti</button>
            </div>
          </div>

          <div id="qa-unconfigured-note" class="receipt-info-box" ${scannerConfigured ? "hidden" : ""} style="margin-top:8px;">
            Fitur Scan Struk otomatis butuh <strong>GEMINI_API_KEY</strong> di pengaturan server. Kamu tetap bisa isi form manual di atas.
          </div>
        </div>

        <!-- Mode Split Bill Ala GoPay -->
        <div id="qa-fields-split_bill" class="sb-section" ${activeTab === "split_bill" ? "" : "hidden"}>
          <div class="receipt-dropzone" id="sb-dropzone" tabindex="0" role="button" aria-label="Scan struk Split Bill per item">
            <input type="file" id="sb-receipt-file" accept="image/*" hidden />
            <div class="receipt-dropzone-idle" id="sb-drop-idle">
              <div class="receipt-drop-icon" aria-hidden="true">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>
              </div>
              <div class="receipt-drop-text">
                <div class="receipt-drop-title">Scan Struk Split Bill Per Item</div>
                <div class="receipt-drop-sub">Ekstrak daftar menu, pajak, ongkir, dan diskon otomatis, atau tambah manual di bawah.</div>
              </div>
              <button type="button" class="btn btn-subtle btn-xs" id="sb-btn-pick">Pilih Struk</button>
            </div>
            <div class="receipt-dropzone-preview" id="sb-drop-preview" hidden>
              <img id="sb-preview-img" class="receipt-thumb" alt="Pratinjau struk split bill" />
              <div class="receipt-preview-meta">
                <div id="sb-scan-status" class="receipt-scan-status"></div>
                <div id="sb-scan-warnings" class="receipt-scan-warnings"></div>
              </div>
              <button type="button" class="btn btn-ghost btn-xs" id="sb-btn-rescan">Ganti</button>
            </div>
          </div>

          <div class="form-grid">
            <div class="field">
              <label for="sb-merchant">Nama Tempat / Struk</label>
              <input id="sb-merchant" type="text" class="input" placeholder="Misal: RamenYA, Kopi Kenangan" />
            </div>
            <div class="field">
              <label for="sb-date">Tanggal</label>
              <input id="sb-date" type="date" class="input" value="${escapeHtml(defaultDate)}" />
            </div>
            <div class="field">
              <label for="sb-category">Kategori Porsi Saya</label>
              <select id="sb-category" class="select">${catOptions}</select>
            </div>
            <div class="field">
              <label for="sb-dist-mode">Distribusi Pajak/Ongkir/Diskon</label>
              <select id="sb-dist-mode" class="select">
                <option value="proportional">Proporsional sesuai pesanan</option>
                <option value="equal">Bagi rata per orang</option>
              </select>
            </div>
          </div>

          <!-- Partisipan -->
          <div style="border-top:1px solid var(--border-subtle);padding-top:10px;">
            <div class="card-title-row" style="margin-bottom:6px;">
              <h3>Siapa Saja yang Ikut?</h3>
              <span class="text-muted" style="font-size:var(--fs-caption);">Ketuk nama di daftar atau tambah baru</span>
            </div>
            <div class="sb-participants-bar" id="sb-participants-bar"></div>
            <div id="sb-known-suggestions" class="sb-participants-bar" style="margin-top:6px;"></div>
            <div style="display:flex;gap:8px;margin-top:8px;">
              <label for="sb-new-person-input" class="visually-hidden">Tambah nama teman ke Split Bill</label>
              <input
                id="sb-new-person-input"
                type="text"
                class="input"
                list="sb-known-people-datalist"
                autocomplete="off"
                placeholder="Nama teman atau alias (misal: Budi)"
                aria-describedby="sb-alias-hint"
              />
              <datalist id="sb-known-people-datalist"></datalist>
              <button type="button" class="btn btn-subtle btn-sm" id="sb-add-person-btn">+ Tambah</button>
            </div>
            <div id="sb-alias-hint" class="person-alias-hint" aria-live="polite"></div>
          </div>

          <!-- Daftar Item Struk -->
          <div style="border-top:1px solid var(--border-subtle);padding-top:10px;">
            <div class="card-title-row" style="margin-bottom:8px;">
              <h3>Daftar Item (${accounts.length ? "Ketuk nama yang memesan" : "Atur porsi per orang"})</h3>
              <button type="button" class="btn btn-subtle btn-xs" id="sb-add-item-btn">+ Tambah Item</button>
            </div>
            <div id="sb-items-list" class="list-stack"></div>
          </div>

          <!-- Biaya Tambahan & Diskon -->
          <div class="form-grid" style="border-top:1px solid var(--border-subtle);padding-top:10px;">
            <div class="field">
              <label for="sb-tax">Pajak / PB1 (Rp)</label>
              <input id="sb-tax" type="text" class="input num" inputmode="decimal" data-nominal placeholder="0" />
            </div>
            <div class="field">
              <label for="sb-service">Service Charge (Rp)</label>
              <input id="sb-service" type="text" class="input num" inputmode="decimal" data-nominal placeholder="0" />
            </div>
            <div class="field">
              <label for="sb-fee">Ongkir / Biaya Layanan (Rp)</label>
              <input id="sb-fee" type="text" class="input num" inputmode="decimal" data-nominal placeholder="0" />
            </div>
            <div class="field">
              <label for="sb-discount">Diskon / Voucher (Rp)</label>
              <input id="sb-discount" type="text" class="input num" inputmode="decimal" data-nominal placeholder="0" />
            </div>
          </div>

          <!-- Akuntansi Pembayar -->
          <div style="border-top:1px solid var(--border-subtle);padding-top:10px;">
            <div class="form-grid">
              <div class="field">
                <label for="sb-payer-type">Dibayar Duluan Oleh</label>
                <select id="sb-payer-type" class="select">
                  <option value="self">Saya (Bayarin teman dulu, jadi piutang)</option>
                  <option value="other">Orang Lain (Saya punya utang)</option>
                </select>
              </div>
              <div class="field" id="sb-self-acc-wrap">
                <label for="sb-account">Dompet Pembayar (Saya)</label>
                <select id="sb-account" class="select">${accOptionsOptional}</select>
              </div>
              <div class="field" id="sb-other-payer-wrap" hidden>
                <label for="sb-payer-name">Nama yang Bayar</label>
                <select id="sb-payer-name" class="select"></select>
              </div>
              <div class="field">
                <label for="sb-dest-info">Info Rekening Transfer (opsional, untuk teks WA)</label>
                <input id="sb-dest-info" type="text" class="input" placeholder="Misal: BCA 1234567890 a.n. Chandra" />
              </div>
              <div class="field">
                <label for="sb-due-date">Jatuh Tempo (opsional)</label>
                <input id="sb-due-date" type="date" class="input" />
              </div>
              <div class="field field-full">
                <label for="sb-notes">Catatan Split Bill (opsional)</label>
                <input id="sb-notes" type="text" class="input" placeholder="Misal: Makan siang tim proyek" />
              </div>
            </div>
          </div>

          <!-- Ringkasan Pembagian -->
          <div class="sb-summary-box" id="sb-summary-box">
            <div class="text-muted" style="font-size:var(--fs-subhead);">Tambahkan item dan pilih orang untuk melihat ringkasan pembagian tagihan.</div>
          </div>

          <div class="form-actions" style="justify-content:space-between;flex-wrap:wrap;">
            <button type="button" class="btn btn-subtle btn-sm" id="sb-copy-share">Salin Ringkasan Tagihan</button>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-subtle btn-sm" id="sb-btn-cancel">Batal</button>
              <button type="button" class="btn btn-primary btn-sm" id="sb-submit-btn">Simpan Split Bill</button>
            </div>
          </div>
        </div>
      </div>
    `,
    onClose: () => {
      quickDebounceGen += 1;
      quickParseSeq += 1;
      if (quickLoadingTimer) {
        clearTimeout(quickLoadingTimer);
        quickLoadingTimer = null;
      }
      autofillTimers.forEach((timerId) => clearTimeout(timerId));
      autofillTimers.clear();
      if (scanController) {
        scanController.abort();
        scanController = null;
      }
      if (sbScanController) {
        sbScanController.abort();
        sbScanController = null;
      }
      revokePreviewUrl();
      revokeSbPreviewUrl();
      if (pasteHandler) {
        window.removeEventListener("paste", pasteHandler);
        pasteHandler = null;
      }
    },
    onMount: (bodyEl) => {
      const singleScanWrap = bodyEl.querySelector("#qa-single-scan-wrap");
      const qaForm = bodyEl.querySelector("#qa-form");
      const splitPanel = bodyEl.querySelector("#qa-fields-split_bill");
      const dqInput = bodyEl.querySelector("#qa-drawer-quick-input");
      const dqPreview = bodyEl.querySelector("#qa-drawer-quick-preview");
      const catSugWrap = bodyEl.querySelector("#qa-cat-suggestions");
      const catScopeHintEl = bodyEl.querySelector("#qa-cat-scope-hint");
      let lastDrawerQuickParsed = null;
      let lastCategorySuggestions = [];

      const dropzone = bodyEl.querySelector("#qa-dropzone");
      const fileInput = bodyEl.querySelector("#qa-receipt-file");
      const btnPick = bodyEl.querySelector("#qa-btn-pick");
      const btnRescan = bodyEl.querySelector("#qa-btn-rescan");
      const dropIdle = bodyEl.querySelector("#qa-drop-idle");
      const dropPreview = bodyEl.querySelector("#qa-drop-preview");
      const previewImg = bodyEl.querySelector("#qa-preview-img");
      const statusEl = bodyEl.querySelector("#qa-scan-status");
      const warnEl = bodyEl.querySelector("#qa-scan-warnings");
      const unconfEl = bodyEl.querySelector("#qa-unconfigured-note");
      const submitBtn = bodyEl.querySelector("#qa-btn-submit");

      const expFields = bodyEl.querySelector("#qa-fields-expense");
      const incFields = bodyEl.querySelector("#qa-fields-income");
      const trFields = bodyEl.querySelector("#qa-fields-transfer");
      const trFrom = bodyEl.querySelector("#qa-tr-from");
      const trTo = bodyEl.querySelector("#qa-tr-to");
      if (trTo && accounts.length >= 2) {
        trTo.value = String(accounts[1].id);
      }

      function updateCategoryScopeHint() {
        if (!catScopeHintEl) return;
        if (activeTab !== "expense") {
          catScopeHintEl.hidden = true;
          catScopeHintEl.textContent = "";
          return;
        }
        const catVal = bodyEl.querySelector("#qa-category")?.value || "";
        const isSpecial = categoryScopeById.get(String(catVal)) === "special";
        if (isSpecial) {
          catScopeHintEl.hidden = false;
          catScopeHintEl.textContent = "Kategori Non-Harian: otomatis tidak memotong jatah harian.";
        } else {
          catScopeHintEl.hidden = true;
          catScopeHintEl.textContent = "";
        }
      }

      function renderCategorySuggestions(suggestions = lastCategorySuggestions) {
        if (!catSugWrap) return;
        if (activeTab !== "expense") {
          catSugWrap.hidden = true;
          catSugWrap.innerHTML = "";
          return;
        }
        const list = Array.isArray(suggestions) ? suggestions : [];
        const valid = list
          .filter((item) => item && item.category_id && categoryNameById.has(String(item.category_id)))
          .slice(0, 3);
        const shouldShow =
          valid.length >= 2 || (valid.length === 1 && Number(valid[0].score || 0) >= 70);
        if (!shouldShow) {
          catSugWrap.hidden = true;
          catSugWrap.innerHTML = "";
          return;
        }
        const catSel = bodyEl.querySelector("#qa-category");
        const activeCatId = String(catSel?.value || "");
        catSugWrap.innerHTML = valid
          .map((item) => {
            const idStr = String(item.category_id);
            const isAct = idStr === activeCatId;
            const isSpecial =
              item.budget_scope === "special" || categoryScopeById.get(idStr) === "special";
            const label = item.category_name || categoryNameById.get(idStr) || "";
            const reason = item.reason || "";
            return `<button type="button" class="qa-cat-chip ${isAct ? "is-active" : ""} ${isSpecial ? "is-special" : ""}" data-qa-cat-sug="${escapeHtml(idStr)}" aria-pressed="${isAct ? "true" : "false"}" title="${escapeHtml(reason)}">${isAct ? '<span aria-hidden="true">&#10003;</span> ' : ""}${escapeHtml(label)}</button>`;
          })
          .join("");
        catSugWrap.hidden = false;

        catSugWrap.querySelectorAll("[data-qa-cat-sug]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const nextId = String(btn.dataset.qaCatSug || "");
            if (!catSel || !nextId) return;
            catSel.value = nextId;
            markFieldAutofilled(catSel);
            renderCategorySuggestions(lastCategorySuggestions);
            updateCategoryScopeHint();
            if (dqPreview && !dqPreview.hidden) {
              renderDrawerQuickPreviewFromForm();
            }
          });
        });
      }

      const tabLabels = {
        expense: "Simpan Pengeluaran",
        income: "Simpan Pemasukan",
        transfer: "Simpan Transfer",
      };

      function switchTab(nextTab, { skipPreviewSync = false } = {}) {
        if (!["expense", "income", "transfer", "split_bill"].includes(nextTab)) return;
        activeTab = nextTab;
        let activeBtn = null;
        bodyEl.querySelectorAll("[data-qa-tab]").forEach((btn) => {
          const isActive = btn.dataset.qaTab === activeTab;
          btn.classList.toggle("is-active", isActive);
          btn.setAttribute("aria-selected", String(isActive));
          if (isActive) activeBtn = btn;
        });
        activeBtn?.scrollIntoView({ inline: "nearest", block: "nearest" });
        const isSplit = activeTab === "split_bill";
        singleScanWrap.hidden = isSplit;
        qaForm.hidden = isSplit;
        splitPanel.hidden = !isSplit;
        if (isSplit) {
          if (dqPreview) dqPreview.hidden = true;
          renderCategorySuggestions([]);
          updateCategoryScopeHint();
        } else {
          expFields.hidden = activeTab !== "expense";
          incFields.hidden = activeTab !== "income";
          trFields.hidden = activeTab !== "transfer";
          submitBtn.textContent = tabLabels[activeTab];
          renderCategorySuggestions(activeTab === "expense" ? lastCategorySuggestions : []);
          updateCategoryScopeHint();
          if (!skipPreviewSync && dqPreview && !dqPreview.hidden) {
            renderDrawerQuickPreviewFromForm();
          }
        }
      }

      switchTab(activeTab);
      bodyEl.querySelectorAll("[data-qa-tab]").forEach((btn) => {
        btn.addEventListener("click", () => switchTab(btn.dataset.qaTab));
      });
      bodyEl.querySelector("[data-qa-debt]")?.addEventListener("click", () => {
        openDebtFormDrawer({
          state: app.state,
          accounts,
          categories,
          knownPeople: meta.known_people || [],
          onSaved: async () => {
            if (typeof onSaved === "function") await onSaved();
            else await app.refreshAll();
          },
        });
      });

      function setScanLock(locked) {
        isScanning = locked;
        if (fileInput) fileInput.disabled = locked;
        if (btnPick) btnPick.disabled = locked;
        if (btnRescan) btnRescan.disabled = locked;
      }

      function openPicker(ev) {
        if (ev) ev.stopPropagation();
        if (isScanning) return;
        fileInput?.click();
      }

      btnPick?.addEventListener("click", openPicker);
      btnRescan?.addEventListener("click", openPicker);
      dropzone?.addEventListener("click", (ev) => {
        if (ev.target.closest("button") || isScanning) return;
        fileInput?.click();
      });
      dropzone?.addEventListener("keydown", (ev) => {
        if ((ev.key === "Enter" || ev.key === " ") && !isScanning) {
          ev.preventDefault();
          fileInput?.click();
        }
      });

      dropzone?.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        if (!isScanning) dropzone.classList.add("is-dragover");
      });
      dropzone?.addEventListener("dragleave", () => {
        dropzone.classList.remove("is-dragover");
      });
      dropzone?.addEventListener("drop", (ev) => {
        ev.preventDefault();
        dropzone.classList.remove("is-dragover");
        if (isScanning) return;
        const dropped = ev.dataTransfer?.files?.[0];
        if (dropped) processReceiptFile(dropped);
      });

      fileInput?.addEventListener("change", () => {
        const picked = fileInput.files?.[0];
        if (picked && !isScanning) processReceiptFile(picked);
        fileInput.value = "";
      });

      pasteHandler = (ev) => {
        const items = ev.clipboardData?.items;
        if (!items) return;
        for (const item of items) {
          if (item.type && item.type.startsWith("image/")) {
            const blob = item.getAsFile();
            if (blob) {
              ev.preventDefault();
              const ext = item.type.split("/")[1] || "png";
              const file = new File([blob], `clipboard-receipt.${ext}`, { type: item.type });
              if (activeTab === "split_bill") {
                if (!sbIsScanning) processSplitBillFile(file);
              } else if (!isScanning) {
                processReceiptFile(file);
              }
              break;
            }
          }
        }
      };
      window.addEventListener("paste", pasteHandler);

      async function processReceiptFile(file) {
        if (!file.type || !file.type.startsWith("image/")) {
          showToast("Pilih file gambar (JPG, PNG, WEBP, atau screenshot).", { type: "error" });
          return;
        }
        lastPickedFile = file;
        scanRequestSeq += 1;
        const reqId = scanRequestSeq;
        if (scanController) scanController.abort();
        scanController = new AbortController();

        setScanLock(true);
        revokePreviewUrl();
        previewObjectUrl = URL.createObjectURL(file);
        previewImg.src = previewObjectUrl;
        dropIdle.hidden = true;
        dropPreview.hidden = false;
        dropzone.classList.add("is-scanning");
        dropzone.classList.remove("is-detected", "is-warn");
        dropzone?.scrollIntoView({ block: "nearest" });
        statusEl.innerHTML = `<span class="receipt-spinner" aria-hidden="true"></span><span>Menganalisis struk dengan AI...</span>`;
        warnEl.innerHTML = "";

        try {
          const refDate = bodyEl.querySelector("#qa-date")?.value || defaultDate;
          const res = await api.parseReceiptScreenshot(file, refDate, { signal: scanController.signal });
          if (reqId !== scanRequestSeq) return;
          setScanLock(false);
          dropzone.classList.remove("is-scanning");

          if (!res.configured || res.ok === false) {
            dropzone.classList.add("is-warn");
            statusEl.innerHTML = `<strong>Scan otomatis belum aktif</strong>`;
            warnEl.innerHTML = `
              <div>${escapeHtml(res.message || "Fitur Scan Struk membutuhkan GEMINI_API_KEY di pengaturan server.")}</div>
              <div style="margin-top:6px;"><button type="button" class="btn btn-subtle btn-xs" id="qa-btn-retry">Coba Lagi</button></div>
            `;
            warnEl.querySelector("#qa-btn-retry")?.addEventListener("click", (e) => {
              e.stopPropagation();
              if (lastPickedFile) processReceiptFile(lastPickedFile);
            });
            if (unconfEl) {
              unconfEl.hidden = false;
              unconfEl.textContent = res.message || unconfEl.textContent;
            }
            dropzone?.scrollIntoView({ block: "nearest" });
            return;
          }

          if (unconfEl) unconfEl.hidden = true;
          dropzone.classList.add("is-detected");
          statusEl.innerHTML = `<strong>Terdeteksi:</strong> ${escapeHtml(res.summary_text || "Data struk berhasil dibaca")}`;
          const warnings = Array.isArray(res.warnings) ? res.warnings : [];
          warnEl.innerHTML = warnings.length
            ? warnings.map((w) => `<div>Catatan: ${escapeHtml(w)}</div>`).join("")
            : `<div>Cek sekilas hasil di atas, lalu tekan Simpan.</div>`;

          switchTab(res.type || "expense");

          const dateInput = bodyEl.querySelector("#qa-date");
          if (dateInput && res.date) dateInput.value = res.date;
          const amountInput = bodyEl.querySelector("#qa-amount");
          if (amountInput && Number(res.amount) > 0) {
            amountInput.value = formatNominalInputValue(res.amount, { keepZero: false });
          }

          if (res.type === "expense") {
            const catSel = bodyEl.querySelector("#qa-category");
            if (catSel && res.category_id) catSel.value = String(res.category_id);
            const accSel = bodyEl.querySelector("#qa-exp-account");
            if (accSel && res.account_id) accSel.value = String(res.account_id);
            const descIn = bodyEl.querySelector("#qa-exp-desc");
            if (descIn) descIn.value = res.description || "";
            const notesIn = bodyEl.querySelector("#qa-exp-notes");
            if (notesIn) notesIn.value = res.notes || "";
          } else if (res.type === "income") {
            const srcSel = bodyEl.querySelector("#qa-inc-source");
            if (srcSel && res.income_source) {
              const hasOpt = Array.from(srcSel.options).some((o) => o.value === res.income_source);
              if (hasOpt) srcSel.value = res.income_source;
            }
            const accSel = bodyEl.querySelector("#qa-inc-account");
            if (accSel && res.account_id) accSel.value = String(res.account_id);
            const notesIn = bodyEl.querySelector("#qa-inc-notes");
            if (notesIn) {
              notesIn.value = [res.description, res.notes].filter(Boolean).join(" - ").slice(0, 180);
            }
          } else if (res.type === "transfer") {
            if (trFrom && (res.from_account_id || res.account_id)) {
              trFrom.value = String(res.from_account_id || res.account_id);
            }
            if (trTo && (res.to_account_id || res.target_account_id)) {
              trTo.value = String(res.to_account_id || res.target_account_id);
            }
            const feeIn = bodyEl.querySelector("#qa-tr-fee");
            if (feeIn) {
              feeIn.value = Number(res.admin_fee) > 0 ? formatNominalInputValue(res.admin_fee, { keepZero: false }) : "";
            }
            const notesIn = bodyEl.querySelector("#qa-tr-notes");
            if (notesIn) {
              notesIn.value = [res.description, res.notes].filter(Boolean).join(" - ").slice(0, 180);
            }
          }

          if (dqPreview && !dqPreview.hidden) {
            renderDrawerQuickPreviewFromForm();
          }
          showToast("Struk berhasil dibaca. Cek sekilas lalu tekan Simpan.", { type: "success" });
        } catch (err) {
          if (err?.name === "AbortError" || reqId !== scanRequestSeq) return;
          setScanLock(false);
          dropzone.classList.remove("is-scanning");
          dropzone.classList.add("is-warn");
          const friendly = err?.message || "Gagal membaca gambar struk. Coba lagi atau isi manual.";
          statusEl.innerHTML = `<strong>Gagal membaca gambar</strong>`;
          warnEl.innerHTML = `
            <div>${escapeHtml(friendly)}</div>
            <div style="margin-top:6px;"><button type="button" class="btn btn-subtle btn-xs" id="qa-btn-retry">Coba Lagi</button></div>
          `;
          warnEl.querySelector("#qa-btn-retry")?.addEventListener("click", (e) => {
            e.stopPropagation();
            if (lastPickedFile) processReceiptFile(lastPickedFile);
          });
          dropzone?.scrollIntoView({ block: "nearest" });
          showToast(friendly, { type: "error" });
        }
      }

      bodyEl.querySelector("#qa-btn-cancel")?.addEventListener("click", closeDrawer);

      qaForm?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        if (isSubmittingForm) return;
        const entryDate = bodyEl.querySelector("#qa-date")?.value;
        const amountVal = parseNominal(bodyEl.querySelector("#qa-amount")?.value);
        if (!amountVal || amountVal <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          bodyEl.querySelector("#qa-amount")?.focus();
          return;
        }

        isSubmittingForm = true;
        submitBtn.disabled = true;
        const dqCommitBtn = dqPreview?.querySelector("#qa-dq-commit");
        if (dqCommitBtn) dqCommitBtn.disabled = true;
        try {
          if (activeTab === "expense") {
            const categoryId = Number(bodyEl.querySelector("#qa-category")?.value);
            const accVal = bodyEl.querySelector("#qa-exp-account")?.value;
            const title = (bodyEl.querySelector("#qa-exp-desc")?.value || "").trim();
            const notes = (bodyEl.querySelector("#qa-exp-notes")?.value || "").trim();
            const description =
              title && notes && !title.toLowerCase().includes(notes.toLowerCase())
                ? `${title} (${notes})`.slice(0, 200)
                : (title || notes).slice(0, 200);
            const isReward = Boolean(bodyEl.querySelector("#qa-exp-reward")?.checked);

            const res = await api.createTransaction({
              transaction_date: entryDate,
              amount: amountVal,
              category_id: categoryId,
              description,
              is_reward: isReward,
              account_id: accVal ? Number(accVal) : null,
            });
            closeDrawer();
            showToast(res.message || "Pengeluaran tersimpan.", { type: "success" });
            await app.refreshAll();
          } else if (activeTab === "income") {
            const accVal = bodyEl.querySelector("#qa-inc-account")?.value;
            if (!accVal) {
              showToast("Tambahkan rekening di menu Dompet dulu sebelum mencatat pemasukan.", { type: "error" });
              return;
            }
            const source = bodyEl.querySelector("#qa-inc-source")?.value || "Lainnya";
            const notes = (bodyEl.querySelector("#qa-inc-notes")?.value || "").trim();
            const res = await api.createIncome({
              account_id: Number(accVal),
              entry_date: entryDate,
              amount: amountVal,
              source,
              notes,
            });
            closeDrawer();
            showToast(res.message || "Pemasukan tersimpan.", { type: "success" });
            await app.refreshAll();
          } else if (activeTab === "transfer") {
            const fromId = Number(trFrom?.value);
            const toId = Number(trTo?.value);
            if (!fromId || !toId) {
              showToast("Tambahkan minimal 2 rekening di menu Dompet untuk mencatat transfer.", { type: "error" });
              return;
            }
            if (fromId === toId) {
              showToast("Rekening asal dan tujuan harus berbeda.", { type: "error" });
              return;
            }
            const feeParsed = parseNominal(bodyEl.querySelector("#qa-tr-fee")?.value);
            const feeAmount = feeParsed !== null && feeParsed > 0 ? feeParsed : 0;
            const notes = (bodyEl.querySelector("#qa-tr-notes")?.value || "").trim();
            const res = await api.createTransfer({
              from_account_id: fromId,
              to_account_id: toId,
              transfer_date: entryDate,
              amount: amountVal,
              fee_amount: feeAmount,
              notes,
            });
            closeDrawer();
            showToast(res.message || "Transfer tersimpan.", { type: "success" });
            await app.refreshAll();
          }
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          isSubmittingForm = false;
          submitBtn.disabled = false;
          if (dqPreview && !dqPreview.hidden && activeTab !== "split_bill") {
            renderDrawerQuickPreviewFromForm();
          }
        }
      });

      /* ================== LOGIKA SPLIT BILL ALA GOPAY ================== */
      const initialSbParticipants =
        isEditingSplitBill && Array.isArray(editSplitBill.participants) && editSplitBill.participants.length
          ? [...editSplitBill.participants]
          : ["Saya"];
      if (!initialSbParticipants.some((p) => String(p).toLowerCase() === "saya")) {
        initialSbParticipants.unshift("Saya");
      }
      const initialSbItems =
        isEditingSplitBill && Array.isArray(editSplitBill.items) && editSplitBill.items.length
          ? editSplitBill.items.map((it) => {
              const assigns =
                Array.isArray(it.assignments) && it.assignments.length
                  ? it.assignments.map((a) =>
                      typeof a === "string"
                        ? { participant: a, qty: 1 }
                        : { participant: a.participant, qty: Number(a.qty || 1) }
                    )
                  : [{ participant: "Saya", qty: 1 }];
              return {
                item_name: it.item_name || "",
                qty: Number(it.qty || 1),
                unit_price: Number(it.unit_price || 0),
                assignments: assigns,
                customQty: assigns.some((a) => Number(a.qty || 1) !== 1),
              };
            })
          : [{ item_name: "", qty: 1, unit_price: 0, assignments: ["Saya"] }];
      const sbState = {
        participants: initialSbParticipants,
        knownSuggestions: (meta.known_people || []).map((p) => p.display_name).filter(Boolean),
        knownPeople: Array.isArray(meta.known_people) ? [...meta.known_people] : [],
        items: initialSbItems,
        calcResult: null,
      };

      const sbDropzone = bodyEl.querySelector("#sb-dropzone");
      const sbFileInput = bodyEl.querySelector("#sb-receipt-file");
      const sbBtnPick = bodyEl.querySelector("#sb-btn-pick");
      const sbBtnRescan = bodyEl.querySelector("#sb-btn-rescan");
      const sbDropIdle = bodyEl.querySelector("#sb-drop-idle");
      const sbDropPreview = bodyEl.querySelector("#sb-drop-preview");
      const sbPreviewImg = bodyEl.querySelector("#sb-preview-img");
      const sbStatusEl = bodyEl.querySelector("#sb-scan-status");
      const sbWarnEl = bodyEl.querySelector("#sb-scan-warnings");

      const sbMerchantIn = bodyEl.querySelector("#sb-merchant");
      const sbDateIn = bodyEl.querySelector("#sb-date");
      const sbCatSel = bodyEl.querySelector("#sb-category");
      const sbDistSel = bodyEl.querySelector("#sb-dist-mode");
      const sbPartBar = bodyEl.querySelector("#sb-participants-bar");
      const sbSugBar = bodyEl.querySelector("#sb-known-suggestions");
      const sbNewPersonIn = bodyEl.querySelector("#sb-new-person-input");
      const sbKnownDatalist = bodyEl.querySelector("#sb-known-people-datalist");
      const sbAliasHintEl = bodyEl.querySelector("#sb-alias-hint");
      const sbItemsList = bodyEl.querySelector("#sb-items-list");
      const sbTaxIn = bodyEl.querySelector("#sb-tax");
      const sbServiceIn = bodyEl.querySelector("#sb-service");
      const sbFeeIn = bodyEl.querySelector("#sb-fee");
      const sbDiscountIn = bodyEl.querySelector("#sb-discount");
      const sbPayerTypeSel = bodyEl.querySelector("#sb-payer-type");
      const sbSelfAccWrap = bodyEl.querySelector("#sb-self-acc-wrap");
      const sbAccountSel = bodyEl.querySelector("#sb-account");
      const sbOtherPayerWrap = bodyEl.querySelector("#sb-other-payer-wrap");
      const sbPayerNameSel = bodyEl.querySelector("#sb-payer-name");
      const sbDestIn = bodyEl.querySelector("#sb-dest-info");
      const sbDueIn = bodyEl.querySelector("#sb-due-date");
      const sbNotesIn = bodyEl.querySelector("#sb-notes");
      const sbSummaryBox = bodyEl.querySelector("#sb-summary-box");
      const sbCopyBtn = bodyEl.querySelector("#sb-copy-share");
      const sbSubmitBtn = bodyEl.querySelector("#sb-submit-btn");

      function setSbScanLock(locked) {
        sbIsScanning = locked;
        if (sbFileInput) sbFileInput.disabled = locked;
        if (sbBtnPick) sbBtnPick.disabled = locked;
        if (sbBtnRescan) sbBtnRescan.disabled = locked;
      }

      sbBtnPick?.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!sbIsScanning) sbFileInput?.click();
      });
      sbBtnRescan?.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!sbIsScanning) sbFileInput?.click();
      });
      sbDropzone?.addEventListener("click", (ev) => {
        if (ev.target.closest("button") || sbIsScanning) return;
        sbFileInput?.click();
      });
      sbFileInput?.addEventListener("change", () => {
        const picked = sbFileInput.files?.[0];
        if (picked && !sbIsScanning) processSplitBillFile(picked);
        sbFileInput.value = "";
      });

      function buildSplitBillPayloadBase() {
        const normalizedItems = sbState.items
          .filter((it) => (it.item_name || "").trim() || Number(it.unit_price) > 0)
          .map((it) => {
            const q = Math.max(0.01, Number(it.qty) || 1);
            const up = Number(it.unit_price) || 0;
            const assignees = Array.isArray(it.assignments) && it.assignments.length ? it.assignments : ["Saya"];
            return {
              item_name: (it.item_name || "Item").trim(),
              qty: q,
              unit_price: up,
              subtotal: Math.round(q * up * 100) / 100,
              assignments: assignees.map((a) =>
                typeof a === "string"
                  ? { participant: a, qty: 1 }
                  : { participant: a.participant, qty: Number(a.qty || 1) }
              ),
            };
          });
        const payerType = sbPayerTypeSel?.value || "self";
        const payerName = payerType === "self" ? "Saya" : (sbPayerNameSel?.value || "Teman");
        return {
          merchant: (sbMerchantIn?.value || "").trim() || "Split Bill",
          transaction_date: sbDateIn?.value || defaultDate,
          participants: sbState.participants,
          items: normalizedItems,
          tax_amount: parseNominal(sbTaxIn?.value) ?? 0,
          service_amount: parseNominal(sbServiceIn?.value) ?? 0,
          fee_amount: parseNominal(sbFeeIn?.value) ?? 0,
          discount_amount: parseNominal(sbDiscountIn?.value) ?? 0,
          distribution_mode: sbDistSel?.value || "proportional",
          payer_type: payerType,
          payer_name: payerName,
          destination_account_info: (sbDestIn?.value || "").trim(),
          notes: (sbNotesIn?.value || "").trim(),
        };
      }

      let calcSeq = 0;
      async function refreshSplitSummary() {
        const base = buildSplitBillPayloadBase();
        if (!base.items.length) {
          sbState.calcResult = null;
          sbSummaryBox.innerHTML = `<div class="text-muted" style="font-size:var(--fs-subhead);">Tambahkan minimal 1 item untuk melihat pembagian per orang.</div>`;
          return;
        }
        calcSeq += 1;
        const mySeq = calcSeq;
        try {
          const calc = await api.calculateSplitBill(base);
          if (mySeq !== calcSeq) return;
          sbState.calcResult = calc;
          const payerNote =
            base.payer_type === "self"
              ? `Dompet berkurang penuh <b>${escapeHtml(formatRupiah(calc.grand_total))}</b>. Budget harian hanya terpotong porsi Saya <b>${escapeHtml(formatRupiah(calc.personal_share))}</b>. Sisanya masuk Buku Piutang.`
              : `Budget harian terpotong porsi Saya <b>${escapeHtml(formatRupiah(calc.personal_share))}</b> dan masuk Buku Utang ke ${escapeHtml(base.payer_name)}.`;
          sbSummaryBox.innerHTML = `
            <div style="font-weight:800;font-size:var(--fs-body);margin-bottom:4px;">Ringkasan Tagihan (Total: ${escapeHtml(formatRupiah(calc.grand_total))})</div>
            ${(calc.shares || [])
              .map(
                (s) => `
              <div class="sb-summary-row">
                <span><strong>${escapeHtml(s.participant)}</strong> <span class="text-muted">(Item ${escapeHtml(formatRupiah(s.items_subtotal))})</span></span>
                <strong>${escapeHtml(formatRupiah(s.total))}</strong>
              </div>
            `
              )
              .join("")}
            <div class="text-muted" style="font-size:var(--fs-caption);margin-top:4px;border-top:1px solid var(--border-subtle);padding-top:6px;">
              ${payerNote}
            </div>
          `;
          if (isPrivacyMode()) applyPrivacyMask(sbSummaryBox);
        } catch (err) {
          if (mySeq === calcSeq) {
            sbSummaryBox.innerHTML = `<div class="text-neg" style="font-size:var(--fs-subhead);">${escapeHtml(err.message)}</div>`;
          }
        }
      }

      function renderParticipantsBar() {
        sbPartBar.innerHTML = sbState.participants
          .map(
            (name) => `
          <span class="sb-person-chip">
            <span>${escapeHtml(name)}</span>
            ${
              name !== "Saya"
                ? `<button type="button" class="btn btn-ghost btn-xs" style="min-height:22px;padding:0 4px;" data-sb-rm-person="${escapeHtml(name)}" aria-label="Hapus ${escapeHtml(name)}">x</button>`
                : ""
            }
          </span>
        `
          )
          .join("");

        sbPartBar.querySelectorAll("[data-sb-rm-person]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const target = btn.dataset.sbRmPerson;
            sbState.participants = sbState.participants.filter((p) => p !== target);
            sbState.items.forEach((it) => {
              it.assignments = (it.assignments || []).filter((a) => (typeof a === "string" ? a : a.participant) !== target);
              if (!it.assignments.length) it.assignments = ["Saya"];
            });
            renderParticipantsBar();
            renderSplitItems();
            refreshSplitSummary();
          });
        });

        const availableSugs = sbState.knownSuggestions.filter(
          (n) => n && !sbState.participants.some((p) => p.toLowerCase() === n.toLowerCase())
        );
        sbSugBar.innerHTML = availableSugs.length
          ? `<span class="text-muted" style="font-size:var(--fs-caption);">Riwayat:</span>` +
            availableSugs
              .slice(0, 8)
              .map(
                (n) => `<button type="button" class="sb-assign-chip" data-sb-sug-person="${escapeHtml(n)}">+ ${escapeHtml(n)}</button>`
              )
              .join("")
          : "";
        sbSugBar.querySelectorAll("[data-sb-sug-person]").forEach((btn) => {
          btn.addEventListener("click", () => addParticipantName(btn.dataset.sbSugPerson));
        });

        const others = sbState.participants.filter((p) => p !== "Saya");
        const prevPayer = sbPayerNameSel.value;
        sbPayerNameSel.innerHTML = others.length
          ? others.map((o) => `<option value="${escapeHtml(o)}" ${o === prevPayer ? "selected" : ""}>${escapeHtml(o)}</option>`).join("")
          : `<option value="Teman">Teman</option>`;
      }

      function updateSbDatalistAndHint() {
        if (sbKnownDatalist) {
          sbKnownDatalist.innerHTML = buildKnownPeopleDatalistOptions(sbState.knownPeople);
        }
        if (sbAliasHintEl && sbNewPersonIn) {
          const hint = resolveAliasHint(sbNewPersonIn.value, sbState.knownPeople);
          if (hint.matched && hint.viaAlias) {
            sbAliasHintEl.textContent = `Alias dari ${hint.canonicalName} (otomatis menyatu saat disimpan).`;
          } else if (hint.matched) {
            sbAliasHintEl.textContent = `Cocok dengan profil ${hint.canonicalName}.`;
          } else {
            sbAliasHintEl.textContent = "";
          }
        }
      }

      function addParticipantName(rawName) {
        const clean = String(rawName || "").trim();
        if (!clean) return;
        const resolved = resolveAliasHint(clean, sbState.knownPeople);
        const targetName = resolved.matched ? resolved.canonicalName : clean;
        if (!sbState.participants.some((p) => p.toLowerCase() === targetName.toLowerCase())) {
          sbState.participants.push(targetName);
          renderParticipantsBar();
          renderSplitItems();
          refreshSplitSummary();
        }
      }

      sbNewPersonIn?.addEventListener("input", updateSbDatalistAndHint);
      bodyEl.querySelector("#sb-add-person-btn")?.addEventListener("click", () => {
        addParticipantName(sbNewPersonIn.value);
        sbNewPersonIn.value = "";
        updateSbDatalistAndHint();
      });
      sbNewPersonIn?.addEventListener("keydown", (ev) => {
        if (ev.isComposing) return;
        if (ev.key === "Enter") {
          ev.preventDefault();
          addParticipantName(sbNewPersonIn.value);
          sbNewPersonIn.value = "";
          updateSbDatalistAndHint();
        }
      });

      function renderSplitItems() {
        sbItemsList.innerHTML = sbState.items
          .map((it, idx) => {
            const sub = Math.round((Number(it.qty) || 1) * (Number(it.unit_price) || 0) * 100) / 100;
            const assignedNames = new Set(
              (it.assignments || []).map((a) => (typeof a === "string" ? a : a.participant))
            );
            return `
            <div class="sb-item-card" data-sb-item-idx="${idx}">
              <div class="form-grid" style="align-items:end;">
                <div class="field field-full">
                  <label>Nama Item #${idx + 1}</label>
                  <input type="text" class="input" data-sb-field="item_name" value="${escapeHtml(it.item_name || "")}" placeholder="Contoh: Ramen Curry" />
                </div>
                <div class="field">
                  <label>Qty</label>
                  <input type="number" step="0.5" min="0.5" class="input num" data-sb-field="qty" value="${escapeHtml(String(it.qty ?? 1))}" />
                </div>
                <div class="field">
                  <label>Harga Satuan (Rp)</label>
                  <input type="text" class="input num" inputmode="decimal" data-nominal data-sb-field="unit_price" value="${it.unit_price ? formatNominalInputValue(it.unit_price, { keepZero: false }) : ""}" placeholder="0" />
                </div>
              </div>
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <span class="text-muted" style="font-size:var(--fs-caption);">Subtotal: <strong class="num" data-sb-item-sub>${escapeHtml(formatRupiah(sub))}</strong></span>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-subtle btn-xs" data-sb-toggle-qtymode="${idx}">${it.customQty ? "Mode Bagi Rata" : "Atur Qty/Orang"}</button>
                  <button type="button" class="btn btn-danger-soft btn-xs" data-sb-del-item="${idx}">Hapus Item</button>
                </div>
              </div>
              <div class="sb-assign-chips">
                ${sbState.participants
                  .map(
                    (person) => `
                  <button type="button" class="sb-assign-chip ${assignedNames.has(person) ? "is-active" : ""}" data-sb-toggle-assign="${idx}:${escapeHtml(person)}">
                    ${escapeHtml(person)}
                  </button>
                `
                  )
                  .join("")}
              </div>
              ${
                it.customQty
                  ? `<div class="form-grid" style="margin-top:6px;">
                      ${(it.assignments || [])
                        .map((a) => {
                          const pName = typeof a === "string" ? a : a.participant;
                          const pQty = typeof a === "string" ? 1 : Number(a.qty || 1);
                          return `<div class="field">
                            <label>Porsi Qty ${escapeHtml(pName)}</label>
                            <input type="number" step="0.5" min="0.5" class="input num" data-sb-assign-qty="${idx}:${escapeHtml(pName)}" value="${escapeHtml(String(pQty))}" />
                          </div>`;
                        })
                        .join("")}
                    </div>`
                  : ""
              }
            </div>
          `;
          })
          .join("");

        sbItemsList.querySelectorAll("[data-sb-item-idx]").forEach((card) => {
          const idx = Number(card.dataset.sbItemIdx);
          card.querySelectorAll("[data-sb-field]").forEach((inp) => {
            inp.addEventListener("input", () => {
              const field = inp.dataset.sbField;
              if (field === "item_name") {
                sbState.items[idx].item_name = inp.value;
              } else if (field === "qty") {
                sbState.items[idx].qty = Math.max(0.01, Number(inp.value || 1));
              } else if (field === "unit_price") {
                sbState.items[idx].unit_price = parseNominal(inp.value) ?? 0;
              }
              const subEl = card.querySelector("[data-sb-item-sub]");
              const s = Math.round((sbState.items[idx].qty || 1) * (sbState.items[idx].unit_price || 0) * 100) / 100;
              if (subEl) subEl.textContent = formatRupiah(s);
              refreshSplitSummary();
            });
          });
        });

        sbItemsList.querySelectorAll("[data-sb-toggle-qtymode]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const idx = Number(btn.dataset.sbToggleQtymode);
            sbState.items[idx].customQty = !sbState.items[idx].customQty;
            renderSplitItems();
            refreshSplitSummary();
          });
        });

        sbItemsList.querySelectorAll("[data-sb-assign-qty]").forEach((inp) => {
          inp.addEventListener("input", () => {
            const raw = inp.dataset.sbAssignQty || "";
            const sep = raw.indexOf(":");
            const idx = Number(raw.slice(0, sep));
            const person = raw.slice(sep + 1);
            const qVal = Math.max(0.5, Number(inp.value || 1));
            sbState.items[idx].assignments = (sbState.items[idx].assignments || []).map((a) => {
              const name = typeof a === "string" ? a : a.participant;
              return name === person ? { participant: name, qty: qVal } : (typeof a === "string" ? { participant: a, qty: 1 } : a);
            });
            refreshSplitSummary();
          });
        });

        sbItemsList.querySelectorAll("[data-sb-del-item]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const idx = Number(btn.dataset.sbDelItem);
            if (sbState.items.length > 1) {
              sbState.items.splice(idx, 1);
            } else {
              sbState.items[0] = { item_name: "", qty: 1, unit_price: 0, assignments: ["Saya"] };
            }
            renderSplitItems();
            refreshSplitSummary();
          });
        });

        sbItemsList.querySelectorAll("[data-sb-toggle-assign]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const raw = btn.dataset.sbToggleAssign || "";
            const sep = raw.indexOf(":");
            const idx = Number(raw.slice(0, sep));
            const person = raw.slice(sep + 1);
            const cur = sbState.items[idx].assignments || [];
            const exists = cur.some((a) => (typeof a === "string" ? a : a.participant) === person);
            if (exists) {
              const next = cur.filter((a) => (typeof a === "string" ? a : a.participant) !== person);
              if (!next.length) {
                showToast("Minimal 1 orang harus dipilih untuk item ini.", { type: "error" });
                return;
              }
              sbState.items[idx].assignments = next;
            } else {
              sbState.items[idx].assignments = [...cur, { participant: person, qty: 1 }];
            }
            renderSplitItems();
            refreshSplitSummary();
          });
        });
      }

      bodyEl.querySelector("#sb-add-item-btn")?.addEventListener("click", () => {
        sbState.items.push({ item_name: "", qty: 1, unit_price: 0, assignments: [...sbState.participants] });
        renderSplitItems();
        refreshSplitSummary();
      });

      [sbTaxIn, sbServiceIn, sbFeeIn, sbDiscountIn, sbDistSel, sbPayerTypeSel, sbPayerNameSel, sbMerchantIn, sbDateIn, sbDestIn].forEach((el) => {
        el?.addEventListener("input", refreshSplitSummary);
        el?.addEventListener("change", () => {
          const isSelf = (sbPayerTypeSel?.value || "self") === "self";
          if (sbSelfAccWrap) sbSelfAccWrap.hidden = !isSelf;
          if (sbOtherPayerWrap) sbOtherPayerWrap.hidden = isSelf;
          refreshSplitSummary();
        });
      });

      async function processSplitBillFile(file) {
        if (!file.type || !file.type.startsWith("image/")) {
          showToast("Pilih file gambar struk (JPG, PNG, WEBP).", { type: "error" });
          return;
        }
        sbLastPickedFile = file;
        sbScanRequestSeq += 1;
        const reqId = sbScanRequestSeq;
        if (sbScanController) sbScanController.abort();
        sbScanController = new AbortController();

        setSbScanLock(true);
        revokeSbPreviewUrl();
        sbPreviewObjectUrl = URL.createObjectURL(file);
        sbPreviewImg.src = sbPreviewObjectUrl;
        sbDropIdle.hidden = true;
        sbDropPreview.hidden = false;
        sbDropzone.classList.add("is-scanning");
        sbDropzone.classList.remove("is-detected", "is-warn");
        sbStatusEl.innerHTML = `<span class="receipt-spinner" aria-hidden="true"></span><span>Membaca item struk untuk Split Bill...</span>`;
        sbWarnEl.innerHTML = "";

        try {
          const res = await api.parseSplitBillReceipt(file, sbDateIn?.value || defaultDate, {
            signal: sbScanController.signal,
          });
          if (reqId !== sbScanRequestSeq) return;
          setSbScanLock(false);
          sbDropzone.classList.remove("is-scanning");

          if (!res.configured || res.ok === false) {
            sbDropzone.classList.add("is-warn");
            sbStatusEl.innerHTML = `<strong>Gagal membaca struk otomatis</strong>`;
            sbWarnEl.innerHTML = `
              <div>${escapeHtml(res.message || "Scan Split Bill butuh GEMINI_API_KEY aktif.")}</div>
              <div style="margin-top:6px;"><button type="button" class="btn btn-subtle btn-xs" id="sb-btn-retry">Coba Lagi</button></div>
            `;
            sbWarnEl.querySelector("#sb-btn-retry")?.addEventListener("click", (e) => {
              e.stopPropagation();
              if (sbLastPickedFile) processSplitBillFile(sbLastPickedFile);
            });
            return;
          }

          sbDropzone.classList.add("is-detected");
          sbStatusEl.innerHTML = `<strong>${escapeHtml(res.merchant || "Struk Split Bill")}</strong> (${(res.items || []).length} item)`;
          sbWarnEl.innerHTML = (res.warnings || []).map((w) => `<div>${escapeHtml(w)}</div>`).join("");

          if (res.merchant && sbMerchantIn) sbMerchantIn.value = res.merchant;
          if (res.transaction_date && sbDateIn) sbDateIn.value = res.transaction_date;
          if (sbTaxIn) sbTaxIn.value = res.tax_amount ? formatNominalInputValue(res.tax_amount, { keepZero: false }) : "";
          if (sbServiceIn) sbServiceIn.value = res.service_amount ? formatNominalInputValue(res.service_amount, { keepZero: false }) : "";
          if (sbFeeIn) sbFeeIn.value = res.fee_amount ? formatNominalInputValue(res.fee_amount, { keepZero: false }) : "";
          if (sbDiscountIn) sbDiscountIn.value = res.discount_amount ? formatNominalInputValue(res.discount_amount, { keepZero: false }) : "";
          if (res.notes && sbNotesIn) sbNotesIn.value = res.notes;

          if (Array.isArray(res.items) && res.items.length) {
            sbState.items = res.items.map((it) => ({
              item_name: it.item_name || "Item Struk",
              qty: Number(it.qty || 1),
              unit_price: Number(it.unit_price || 0),
              assignments: [...sbState.participants],
            }));
          }
          renderSplitItems();
          await refreshSplitSummary();
          showToast("Daftar item Split Bill berhasil dibaca.", { type: "success" });
        } catch (err) {
          if (err?.name === "AbortError" || reqId !== sbScanRequestSeq) return;
          setSbScanLock(false);
          sbDropzone.classList.remove("is-scanning");
          sbDropzone.classList.add("is-warn");
          const friendly = err?.message || "Gagal membaca struk Split Bill. Coba lagi.";
          sbStatusEl.innerHTML = `<strong>Scan gagal</strong>`;
          sbWarnEl.innerHTML = `
            <div>${escapeHtml(friendly)}</div>
            <div style="margin-top:6px;"><button type="button" class="btn btn-subtle btn-xs" id="sb-btn-retry">Coba Lagi</button></div>
          `;
          sbWarnEl.querySelector("#sb-btn-retry")?.addEventListener("click", (e) => {
            e.stopPropagation();
            if (sbLastPickedFile) processSplitBillFile(sbLastPickedFile);
          });
          showToast(friendly, { type: "error" });
        }
      }

      sbCopyBtn?.addEventListener("click", async () => {
        await refreshSplitSummary();
        const text = sbState.calcResult?.share_text;
        if (!text) {
          showToast("Isi minimal 1 item dulu sebelum menyalin ringkasan tagihan.", { type: "error" });
          return;
        }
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
        showToast(
          copied ? "Ringkasan tagihan WhatsApp disalin ke clipboard." : "Gagal menyalin otomatis.",
          { type: copied ? "success" : "error" }
        );
      });

      bodyEl.querySelector("#sb-btn-cancel")?.addEventListener("click", closeDrawer);

      sbSubmitBtn?.addEventListener("click", async () => {
        const base = buildSplitBillPayloadBase();
        if (!base.items.length) {
          showToast("Tambahkan minimal 1 item dulu untuk menyimpan Split Bill.", { type: "error" });
          return;
        }
        sbSubmitBtn.disabled = true;
        try {
          const payload = {
            ...base,
            category_id: sbCatSel?.value ? Number(sbCatSel.value) : null,
            account_id: base.payer_type === "self" && sbAccountSel?.value ? Number(sbAccountSel.value) : null,
            due_date: (sbDueIn?.value || "").trim() || null,
          };
          const res = isEditingSplitBill
            ? await api.updateSplitBill(editSplitBill.id, payload)
            : await api.createSplitBill(payload);
          closeDrawer();
          showToast(res.message || (isEditingSplitBill ? "Split Bill diperbarui." : "Split Bill tersimpan."), {
            type: "success",
          });
          if (typeof onSaved === "function") {
            await onSaved(res);
          } else {
            await app.refreshAll();
          }
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          sbSubmitBtn.disabled = false;
        }
      });

      if (isEditingSplitBill) {
        if (sbMerchantIn) sbMerchantIn.value = editSplitBill.merchant || "";
        if (sbDateIn && editSplitBill.transaction_date) sbDateIn.value = editSplitBill.transaction_date;
        if (sbCatSel && editSplitBill.category_id) sbCatSel.value = String(editSplitBill.category_id);
        if (sbDistSel && editSplitBill.distribution_mode) sbDistSel.value = editSplitBill.distribution_mode;
        if (sbTaxIn) sbTaxIn.value = Number(editSplitBill.tax_amount) ? formatNominalInputValue(editSplitBill.tax_amount, { keepZero: false }) : "";
        if (sbServiceIn) sbServiceIn.value = Number(editSplitBill.service_amount) ? formatNominalInputValue(editSplitBill.service_amount, { keepZero: false }) : "";
        if (sbFeeIn) sbFeeIn.value = Number(editSplitBill.fee_amount) ? formatNominalInputValue(editSplitBill.fee_amount, { keepZero: false }) : "";
        if (sbDiscountIn) sbDiscountIn.value = Number(editSplitBill.discount_amount) ? formatNominalInputValue(editSplitBill.discount_amount, { keepZero: false }) : "";
        if (sbDestIn) sbDestIn.value = editSplitBill.destination_account_info || "";
        if (sbNotesIn) sbNotesIn.value = editSplitBill.notes || "";
        if (sbDueIn && editSplitBill.due_date) sbDueIn.value = editSplitBill.due_date;
        if (sbSubmitBtn) sbSubmitBtn.textContent = "Simpan Perubahan Split Bill";
      }

      renderParticipantsBar();
      renderSplitItems();
      updateSbDatalistAndHint();

      if (isEditingSplitBill) {
        const payerTypeVal = editSplitBill.payer_type === "other" ? "other" : "self";
        if (sbPayerTypeSel) sbPayerTypeSel.value = payerTypeVal;
        if (sbSelfAccWrap) sbSelfAccWrap.hidden = payerTypeVal !== "self";
        if (sbOtherPayerWrap) sbOtherPayerWrap.hidden = payerTypeVal === "self";
        if (sbAccountSel && editSplitBill.account_id) sbAccountSel.value = String(editSplitBill.account_id);
        if (sbPayerNameSel && editSplitBill.payer_name && payerTypeVal === "other") {
          if (!Array.from(sbPayerNameSel.options).some((o) => o.value === editSplitBill.payer_name)) {
            const opt = document.createElement("option");
            opt.value = editSplitBill.payer_name;
            opt.textContent = editSplitBill.payer_name;
            sbPayerNameSel.appendChild(opt);
          }
          sbPayerNameSel.value = editSplitBill.payer_name;
        }
        refreshSplitSummary();
      }

      api.listSplitBillParticipants()
        .then((res) => {
          sbState.knownSuggestions = res?.participants || sbState.knownSuggestions;
          if (Array.isArray(res?.known_people)) {
            sbState.knownPeople = res.known_people;
          }
          renderParticipantsBar();
          if (isEditingSplitBill && sbPayerNameSel && editSplitBill.payer_type === "other" && editSplitBill.payer_name) {
            sbPayerNameSel.value = editSplitBill.payer_name;
          }
          updateSbDatalistAndHint();
        })
        .catch(() => {});

      if (isEditingSplitBill) {
        setTimeout(() => sbMerchantIn?.focus(), 70);
      } else if (triggerFilePicker && activeTab !== "split_bill") {
        setTimeout(() => fileInput?.click(), 120);
      } else {
        setTimeout(() => bodyEl.querySelector("#qa-drawer-quick-input")?.focus(), 70);
      }

      /* ================== CATAT CEPAT 1 BARIS DI DALAM DRAWER ================== */
      function markFieldAutofilled(el) {
        if (!el) return;
        const prevTimer = autofillTimers.get(el);
        if (prevTimer) clearTimeout(prevTimer);
        el.classList.remove("is-autofilled");
        void el.offsetWidth;
        el.classList.add("is-autofilled");
        const timerId = setTimeout(() => {
          el.classList.remove("is-autofilled");
          autofillTimers.delete(el);
        }, 520);
        autofillTimers.set(el, timerId);
      }

      function setFieldValue(el, nextValue, { highlightWhenFilled = false } = {}) {
        if (!el) return;
        const nextStr = nextValue === null || nextValue === undefined ? "" : String(nextValue);
        const changed = el.value !== nextStr;
        el.value = nextStr;
        if (changed || (highlightWhenFilled && nextStr !== "")) {
          markFieldAutofilled(el);
        }
      }

      function applyParsedToDrawerForm(parsed) {
        if (!parsed) return;
        const isFirstParse = !lastDrawerQuickParsed;
        const targetTab = ["expense", "income", "transfer"].includes(parsed.kind) ? parsed.kind : "expense";
        lastCategorySuggestions =
          targetTab === "expense" && Array.isArray(parsed.category_suggestions)
            ? parsed.category_suggestions
            : [];
        switchTab(targetTab, { skipPreviewSync: true });

        const dateIn = bodyEl.querySelector("#qa-date");
        setFieldValue(dateIn, parsed.entry_date || defaultDate, { highlightWhenFilled: false });

        const amtIn = bodyEl.querySelector("#qa-amount");
        const amtStr = Number(parsed.amount) > 0 ? formatNominalInputValue(parsed.amount, { keepZero: false }) : "";
        setFieldValue(amtIn, amtStr, { highlightWhenFilled: isFirstParse });

        if (targetTab === "expense") {
          const cSel = bodyEl.querySelector("#qa-category");
          if (cSel && parsed.category_id && Array.from(cSel.options).some((o) => o.value === String(parsed.category_id))) {
            setFieldValue(cSel, String(parsed.category_id), { highlightWhenFilled: isFirstParse });
          }
          const aSel = bodyEl.querySelector("#qa-exp-account");
          if (aSel) {
            const accVal =
              parsed.account_id && Array.from(aSel.options).some((o) => o.value === String(parsed.account_id))
                ? String(parsed.account_id)
                : "";
            setFieldValue(aSel, accVal, { highlightWhenFilled: isFirstParse && accVal !== "" });
          }
          const dIn = bodyEl.querySelector("#qa-exp-desc");
          setFieldValue(dIn, parsed.description || "", { highlightWhenFilled: isFirstParse });
          const rChk = bodyEl.querySelector("#qa-exp-reward");
          if (rChk) {
            const nextReward = Boolean(parsed.is_reward);
            const rewardChanged = rChk.checked !== nextReward;
            rChk.checked = nextReward;
            if (rewardChanged || (isFirstParse && nextReward)) {
              markFieldAutofilled(rChk.closest(".inline-check") || rChk);
            }
          }
          renderCategorySuggestions(lastCategorySuggestions);
          updateCategoryScopeHint();
        } else if (targetTab === "income") {
          const sSel = bodyEl.querySelector("#qa-inc-source");
          if (sSel) {
            if (parsed.income_source && Array.from(sSel.options).some((o) => o.value === parsed.income_source)) {
              setFieldValue(sSel, parsed.income_source, { highlightWhenFilled: isFirstParse });
            } else if (Array.from(sSel.options).some((o) => o.value === "Lainnya")) {
              setFieldValue(sSel, "Lainnya", { highlightWhenFilled: false });
            }
          }
          const aSel = bodyEl.querySelector("#qa-inc-account");
          if (aSel && parsed.account_id && Array.from(aSel.options).some((o) => o.value === String(parsed.account_id))) {
            setFieldValue(aSel, String(parsed.account_id), { highlightWhenFilled: isFirstParse });
          }
          const nIn = bodyEl.querySelector("#qa-inc-notes");
          setFieldValue(nIn, parsed.description || "", { highlightWhenFilled: isFirstParse });
        } else if (targetTab === "transfer") {
          if (trFrom && parsed.from_account_id && Array.from(trFrom.options).some((o) => o.value === String(parsed.from_account_id))) {
            setFieldValue(trFrom, String(parsed.from_account_id), { highlightWhenFilled: isFirstParse });
          }
          if (trTo && parsed.to_account_id && Array.from(trTo.options).some((o) => o.value === String(parsed.to_account_id))) {
            setFieldValue(trTo, String(parsed.to_account_id), { highlightWhenFilled: isFirstParse });
          }
          const fIn = bodyEl.querySelector("#qa-tr-fee");
          const feeStr = Number(parsed.fee_amount) > 0 ? formatNominalInputValue(parsed.fee_amount, { keepZero: false }) : "";
          setFieldValue(fIn, feeStr, { highlightWhenFilled: isFirstParse && feeStr !== "" });
          const nIn = bodyEl.querySelector("#qa-tr-notes");
          setFieldValue(nIn, parsed.description || "", { highlightWhenFilled: isFirstParse });
        }
      }

      function ensureDrawerPreviewNodes() {
        if (!dqPreview) return null;
        let rowEl = dqPreview.querySelector(".qa-quickbar-preview-row");
        if (!rowEl) {
          dqPreview.innerHTML = `
            <div class="qa-quickbar-preview-row">
              <div class="qa-quickbar-preview-info">
                <span class="badge badge-teal" data-dq-badge></span>
                <strong class="qa-quickbar-preview-amt num" data-dq-amt></strong>
                <span class="qa-quickbar-preview-meta" data-dq-meta hidden></span>
              </div>
              <button type="button" class="btn btn-primary btn-xs qa-quickbar-save-btn" id="qa-dq-commit">Simpan</button>
            </div>
            <div class="qa-quickbar-preview-warn" data-dq-warn hidden></div>
            <div data-dq-status hidden></div>
          `;
          rowEl = dqPreview.querySelector(".qa-quickbar-preview-row");
          dqPreview.querySelector("#qa-dq-commit")?.addEventListener("click", () => {
            qaForm?.requestSubmit();
          });
        }
        return {
          rowEl,
          badgeEl: dqPreview.querySelector("[data-dq-badge]"),
          amtEl: dqPreview.querySelector("[data-dq-amt]"),
          metaEl: dqPreview.querySelector("[data-dq-meta]"),
          commitBtn: dqPreview.querySelector("#qa-dq-commit"),
          warnEl: dqPreview.querySelector("[data-dq-warn]"),
          statusEl: dqPreview.querySelector("[data-dq-status]"),
        };
      }

      function renderDrawerQuickPreviewFromForm() {
        if (!dqPreview || activeTab === "split_bill") return;
        const nodes = ensureDrawerPreviewNodes();
        if (!nodes) return;

        const amountVal = parseNominal(bodyEl.querySelector("#qa-amount")?.value);
        const amountValid = amountVal !== null && amountVal > 0;
        const amountText = amountValid ? formatRupiah(amountVal) : "Nominal belum diisi";

        let kindLabel = "Pengeluaran";
        let kindBadgeClass = "badge badge-teal";
        let metaText = "";
        let canSubmit = false;
        let categoryId = "";
        let accountId = "";
        let fromId = "";
        let toId = "";

        if (activeTab === "expense") {
          const isReward = Boolean(bodyEl.querySelector("#qa-exp-reward")?.checked);
          categoryId = bodyEl.querySelector("#qa-category")?.value || "";
          const isSpecialCat = categoryScopeById.get(String(categoryId)) === "special";
          kindLabel = isReward || isSpecialCat ? "Non-Harian" : "Pengeluaran";
          kindBadgeClass = isReward || isSpecialCat ? "badge badge-terracotta" : "badge badge-teal";
          accountId = bodyEl.querySelector("#qa-exp-account")?.value || "";
          const categoryName = categoryNameById.get(categoryId) || "";
          const accountName = accountId ? accountNameById.get(accountId) || "" : "";
          metaText = [categoryName, accountName].filter(Boolean).join(" · ");
          canSubmit = amountValid && Boolean(categoryId);
        } else if (activeTab === "income") {
          kindLabel = "Pemasukan";
          kindBadgeClass = "badge badge-green";
          const source = bodyEl.querySelector("#qa-inc-source")?.value || "";
          accountId = bodyEl.querySelector("#qa-inc-account")?.value || "";
          const accountName = accountId ? accountNameById.get(accountId) || "" : "";
          metaText = [source, accountName].filter(Boolean).join(" · ");
          canSubmit = amountValid && Boolean(accountId);
        } else if (activeTab === "transfer") {
          kindLabel = "Transfer";
          kindBadgeClass = "badge badge-neutral";
          fromId = trFrom?.value || "";
          toId = trTo?.value || "";
          const fromName = fromId ? accountNameById.get(fromId) || "?" : "?";
          const toName = toId ? accountNameById.get(toId) || "?" : "?";
          const feeVal = parseNominal(bodyEl.querySelector("#qa-tr-fee")?.value);
          const feeText = feeVal !== null && feeVal > 0 ? `biaya ${formatRupiah(feeVal)}` : "";
          metaText = [`${fromName} ke ${toName}`, feeText].filter(Boolean).join(" · ");
          canSubmit = amountValid && Boolean(fromId) && Boolean(toId) && fromId !== toId;
        }

        const rawWarnings =
          lastDrawerQuickParsed &&
          lastDrawerQuickParsed.kind === activeTab &&
          Array.isArray(lastDrawerQuickParsed.warnings)
            ? lastDrawerQuickParsed.warnings
            : [];
        const activeWarnings = rawWarnings.filter((msg) => {
          const text = String(msg || "");
          if (amountValid && /nominal.*belum terdeteksi/i.test(text)) return false;
          if (activeTab === "expense" && categoryId && /kategori belum terdeteksi/i.test(text)) return false;
          if (activeTab !== "transfer" && accountId && /akun.*(?:belum terdeteksi|belum disebut)/i.test(text)) {
            return false;
          }
          if (activeTab === "transfer") {
            if (fromId && /akun asal.*belum terdeteksi/i.test(text)) return false;
            if (toId && /akun tujuan.*belum terdeteksi/i.test(text)) return false;
            if (fromId && toId && fromId !== toId && /asal dan tujuan transfer harus berbeda/i.test(text)) {
              return false;
            }
          }
          return true;
        });

        if (
          activeTab === "transfer" &&
          fromId &&
          toId &&
          fromId === toId &&
          !activeWarnings.some((w) => /asal dan tujuan.*harus berbeda/i.test(String(w)))
        ) {
          activeWarnings.push("Rekening asal dan tujuan harus berbeda.");
        }

        dqPreview.hidden = false;
        dqPreview.removeAttribute("aria-busy");
        if (nodes.statusEl) {
          nodes.statusEl.hidden = true;
          nodes.statusEl.className = "";
          nodes.statusEl.textContent = "";
        }
        nodes.rowEl.hidden = false;
        if (nodes.badgeEl) {
          nodes.badgeEl.className = kindBadgeClass;
          nodes.badgeEl.textContent = kindLabel;
        }
        if (nodes.amtEl) {
          nodes.amtEl.textContent = amountText;
        }
        if (nodes.metaEl) {
          nodes.metaEl.hidden = !metaText;
          nodes.metaEl.textContent = metaText;
        }
        if (nodes.commitBtn) {
          nodes.commitBtn.disabled = !(canSubmit && !isSubmittingForm);
        }
        if (nodes.warnEl) {
          nodes.warnEl.hidden = !activeWarnings.length;
          nodes.warnEl.textContent = activeWarnings.join(" ");
        }
        if (isPrivacyMode()) applyPrivacyMask(dqPreview);
      }

      const syncPreviewFromForm = (ev) => {
        if (ev?.target?.id === "qa-category") {
          renderCategorySuggestions(lastCategorySuggestions);
          updateCategoryScopeHint();
        }
        if (dqPreview && !dqPreview.hidden && activeTab !== "split_bill") {
          renderDrawerQuickPreviewFromForm();
        }
      };
      qaForm?.addEventListener("input", syncPreviewFromForm);
      qaForm?.addEventListener("change", syncPreviewFromForm);

      function showDrawerPreviewStatus(className, message) {
        const nodes = ensureDrawerPreviewNodes();
        if (!nodes || !dqPreview) return;
        dqPreview.hidden = false;
        nodes.rowEl.hidden = true;
        if (nodes.warnEl) nodes.warnEl.hidden = true;
        if (nodes.statusEl) {
          nodes.statusEl.hidden = false;
          nodes.statusEl.className = className;
          nodes.statusEl.textContent = message;
        }
      }

      async function runDrawerQuickParse({ showErrorToast = false } = {}) {
        const raw = (dqInput?.value || "").trim();
        if (!raw) {
          lastDrawerQuickParsed = null;
          lastCategorySuggestions = [];
          renderCategorySuggestions([]);
          updateCategoryScopeHint();
          if (dqPreview) {
            dqPreview.hidden = true;
            dqPreview.innerHTML = "";
            dqPreview.removeAttribute("aria-busy");
          }
          return null;
        }

        const mySeq = ++quickParseSeq;
        if (quickLoadingTimer) clearTimeout(quickLoadingTimer);
        dqPreview?.setAttribute("aria-busy", "true");
        if (dqPreview && dqPreview.hidden) {
          quickLoadingTimer = setTimeout(() => {
            if (mySeq !== quickParseSeq || !dqPreview.hidden) return;
            showDrawerPreviewStatus("qa-quickbar-preview-loading", "Mengurai catatan...");
          }, 160);
        }

        try {
          const parsed = await api.parseQuickInput({
            text: raw,
            reference_date: app.state.asOfDate || meta.today,
          });
          if (quickLoadingTimer) {
            clearTimeout(quickLoadingTimer);
            quickLoadingTimer = null;
          }
          if (mySeq !== quickParseSeq) return null;
          applyParsedToDrawerForm(parsed);
          lastDrawerQuickParsed = parsed;
          if (dqPreview) dqPreview.hidden = false;
          renderDrawerQuickPreviewFromForm();
          return parsed;
        } catch (err) {
          if (quickLoadingTimer) {
            clearTimeout(quickLoadingTimer);
            quickLoadingTimer = null;
          }
          if (mySeq !== quickParseSeq) return null;
          if (dqPreview) {
            dqPreview.removeAttribute("aria-busy");
            showDrawerPreviewStatus(
              "qa-quickbar-preview-error",
              "Gagal mengurai teks cepat. Coba lagi atau isi form di bawah."
            );
          }
          if (showErrorToast) {
            showToast(err.message || "Gagal mengurai teks cepat.", { type: "error" });
          }
          return null;
        }
      }

      const debouncedQuickParse = debounce((gen) => {
        if (gen !== quickDebounceGen) return;
        runDrawerQuickParse({ showErrorToast: false });
      }, 220);

      dqInput?.addEventListener("input", () => {
        const raw = (dqInput.value || "").trim();
        const gen = ++quickDebounceGen;
        if (quickLoadingTimer) {
          clearTimeout(quickLoadingTimer);
          quickLoadingTimer = null;
        }
        if (!raw) {
          quickParseSeq += 1;
          lastDrawerQuickParsed = null;
          lastCategorySuggestions = [];
          renderCategorySuggestions([]);
          updateCategoryScopeHint();
          if (dqPreview) {
            dqPreview.hidden = true;
            dqPreview.innerHTML = "";
            dqPreview.removeAttribute("aria-busy");
          }
          return;
        }
        debouncedQuickParse(gen);
      });

      dqInput?.addEventListener("keydown", async (ev) => {
        if (ev.isComposing) return;
        if (ev.key !== "Enter") return;
        ev.preventDefault();
        const raw = (dqInput.value || "").trim();
        if (!raw) return;

        // Batalkan debounce agar Enter tidak memicu parse ganda.
        quickDebounceGen += 1;
        if (quickLoadingTimer) {
          clearTimeout(quickLoadingTimer);
          quickLoadingTimer = null;
        }

        if (!lastDrawerQuickParsed || lastDrawerQuickParsed.raw_text !== raw || qaForm?.hidden) {
          await runDrawerQuickParse({ showErrorToast: true });
          return;
        }

        const currentAmount = parseNominal(bodyEl.querySelector("#qa-amount")?.value);
        if (currentAmount !== null && currentAmount > 0) {
          qaForm?.requestSubmit();
        } else {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          bodyEl.querySelector("#qa-amount")?.focus();
        }
      });
    },
  });
}

export async function openSplitBillEditor(sbOrId, { app, onSaved = null } = {}) {
  let sb = sbOrId;
  if (typeof sbOrId === "number" || typeof sbOrId === "string") {
    try {
      const res = await api.getSplitBill(Number(sbOrId));
      sb = res?.item || null;
    } catch (err) {
      showToast(err.message || "Gagal memuat detail Split Bill.", { type: "error" });
      return;
    }
  }
  if (!sb || !sb.id) {
    showToast("Data Split Bill tidak ditemukan.", { type: "error" });
    return;
  }
  openQuickAddModal(app, { initialTab: "split_bill", editSplitBill: sb, onSaved });
}
