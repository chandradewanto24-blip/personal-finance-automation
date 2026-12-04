/* Modal + Catat Cepat dengan Scan Struk / Screenshot AI (Desktop & Mobile) */

import { api } from "../api.js";
import {
  closeDrawer,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

export function openQuickAddModal(app, { initialTab = "expense", initialDate = null, triggerFilePicker = false } = {}) {
  const meta = app.state.meta || {};
  const categories = meta.categories || [];
  const accounts = meta.accounts || [];
  const incomeSources = meta.income_sources || ["Gaji Bulanan", "Bonus", "Freelance", "Dividen / Bunga", "Lainnya"];
  const scannerConfigured = Boolean(meta.receipt_scanner?.configured);
  const defaultDate = initialDate || app.state.asOfDate || meta.today || new Date().toISOString().slice(0, 10);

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

  let activeTab = ["expense", "income", "transfer"].includes(initialTab) ? initialTab : "expense";
  let previewObjectUrl = null;
  let pasteHandler = null;

  function revokePreviewUrl() {
    if (previewObjectUrl) {
      URL.revokeObjectURL(previewObjectUrl);
      previewObjectUrl = null;
    }
  }

  openDrawer({
    title: "Catat Cepat",
    subtitle: "Scan struk atau screenshot m-Banking, atau isi cepat secara manual.",
    html: `
      <div class="qa-wrap">
        <!-- Area Scan Struk / Screenshot Pintar -->
        <div class="receipt-dropzone" id="qa-dropzone" tabindex="0" role="button" aria-label="Unggah atau tempel gambar struk atau screenshot transaksi">
          <input type="file" id="qa-receipt-file" accept="image/*" hidden />
          <div class="receipt-dropzone-idle" id="qa-drop-idle">
            <div class="receipt-drop-icon" aria-hidden="true">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
            </div>
            <div class="receipt-drop-text">
              <div class="receipt-drop-title">Scan Struk / Screenshot</div>
              <div class="receipt-drop-sub">Pilih foto/galeri HP, tarik gambar ke sini, atau tekan <kbd>Ctrl+V</kbd></div>
            </div>
            <button type="button" class="btn btn-subtle btn-xs" id="qa-btn-pick">Pilih Gambar</button>
          </div>

          <div class="receipt-dropzone-preview" id="qa-drop-preview" hidden>
            <img id="qa-preview-img" class="receipt-thumb" alt="Pratinjau struk" />
            <div class="receipt-preview-meta">
              <div id="qa-scan-status" class="receipt-scan-status"></div>
              <div id="qa-scan-warnings" class="receipt-scan-warnings"></div>
            </div>
            <button type="button" class="btn btn-ghost btn-xs" id="qa-btn-rescan">Ganti</button>
          </div>
        </div>

        <div id="qa-unconfigured-note" class="receipt-info-box" ${scannerConfigured ? "hidden" : ""}>
          Fitur Scan Struk otomatis butuh <strong>GEMINI_API_KEY</strong> di pengaturan server. Kamu tetap bisa unggah coba atau langsung isi form di bawah.
        </div>

        <!-- Tab Jenis Transaksi -->
        <div class="tabs-bar qa-tabs" role="tablist" aria-label="Jenis transaksi">
          <button type="button" class="tab-btn ${activeTab === "expense" ? "is-active" : ""}" data-qa-tab="expense" id="qa-tab-expense">Pengeluaran</button>
          <button type="button" class="tab-btn ${activeTab === "income" ? "is-active" : ""}" data-qa-tab="income" id="qa-tab-income">Pemasukan</button>
          <button type="button" class="tab-btn ${activeTab === "transfer" ? "is-active" : ""}" data-qa-tab="transfer" id="qa-tab-transfer">Transfer</button>
        </div>

        <!-- Form Utama -->
        <form id="qa-form" class="form-stack">
          <div class="form-grid">
            <div class="field">
              <label class="field-label" for="qa-date">Tanggal</label>
              <input id="qa-date" class="input" type="date" value="${escapeHtml(defaultDate)}" required />
            </div>
            <div class="field">
              <label class="field-label" for="qa-amount">Nominal (Rp)</label>
              <input id="qa-amount" class="input" type="text" inputmode="decimal" data-nominal placeholder="Contoh: 45.000 atau 745.142,89" required />
            </div>
          </div>

          <!-- Field Khusus Pengeluaran -->
          <div id="qa-fields-expense" class="form-stack" ${activeTab === "expense" ? "" : "hidden"}>
            <div class="form-grid">
              <div class="field">
                <label class="field-label" for="qa-category">Kategori</label>
                <select id="qa-category" class="select">${catOptions}</select>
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
              <span>Catat sebagai Pengeluaran Reward (di luar budget harian)</span>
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
                <input id="qa-tr-fee" class="input" type="text" inputmode="decimal" data-nominal placeholder="Contoh: 2.500" />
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
      </div>
    `,
    onClose: () => {
      revokePreviewUrl();
      if (pasteHandler) {
        window.removeEventListener("paste", pasteHandler);
        pasteHandler = null;
      }
    },
    onMount: (bodyEl) => {
      const dropzone = bodyEl.querySelector("#qa-dropzone");
      const fileInput = bodyEl.querySelector("#qa-receipt-file");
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

      const tabLabels = {
        expense: "Simpan Pengeluaran",
        income: "Simpan Pemasukan",
        transfer: "Simpan Transfer",
      };

      function switchTab(nextTab) {
        if (!["expense", "income", "transfer"].includes(nextTab)) return;
        activeTab = nextTab;
        bodyEl.querySelectorAll("[data-qa-tab]").forEach((btn) => {
          btn.classList.toggle("is-active", btn.dataset.qaTab === activeTab);
        });
        expFields.hidden = activeTab !== "expense";
        incFields.hidden = activeTab !== "income";
        trFields.hidden = activeTab !== "transfer";
        submitBtn.textContent = tabLabels[activeTab];
      }

      switchTab(activeTab);

      bodyEl.querySelectorAll("[data-qa-tab]").forEach((btn) => {
        btn.addEventListener("click", () => switchTab(btn.dataset.qaTab));
      });

      function openPicker(ev) {
        if (ev) ev.stopPropagation();
        fileInput?.click();
      }

      bodyEl.querySelector("#qa-btn-pick")?.addEventListener("click", openPicker);
      bodyEl.querySelector("#qa-btn-rescan")?.addEventListener("click", openPicker);
      dropzone?.addEventListener("click", (ev) => {
        if (ev.target.closest("button")) return;
        fileInput?.click();
      });
      dropzone?.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          fileInput?.click();
        }
      });

      // Drag and drop
      dropzone?.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        dropzone.classList.add("is-dragover");
      });
      dropzone?.addEventListener("dragleave", () => {
        dropzone.classList.remove("is-dragover");
      });
      dropzone?.addEventListener("drop", (ev) => {
        ev.preventDefault();
        dropzone.classList.remove("is-dragover");
        const dropped = ev.dataTransfer?.files?.[0];
        if (dropped) {
          processReceiptFile(dropped);
        }
      });

      // File picker change
      fileInput?.addEventListener("change", () => {
        const picked = fileInput.files?.[0];
        if (picked) {
          processReceiptFile(picked);
        }
        fileInput.value = "";
      });

      // Clipboard Ctrl+V paste gambar langsung di desktop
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
              processReceiptFile(file);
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

        revokePreviewUrl();
        previewObjectUrl = URL.createObjectURL(file);
        previewImg.src = previewObjectUrl;
        dropIdle.hidden = true;
        dropPreview.hidden = false;
        dropzone.classList.add("is-scanning");
        dropzone.classList.remove("is-detected", "is-warn");
        statusEl.innerHTML = `<span class="receipt-spinner" aria-hidden="true"></span><span>Menganalisis struk dengan AI...</span>`;
        warnEl.innerHTML = "";

        try {
          const refDate = bodyEl.querySelector("#qa-date")?.value || defaultDate;
          const res = await api.parseReceiptScreenshot(file, refDate);
          dropzone.classList.remove("is-scanning");

          if (!res.configured || res.ok === false) {
            dropzone.classList.add("is-warn");
            statusEl.innerHTML = `<strong>Scan otomatis belum aktif</strong>`;
            warnEl.innerHTML = `<div>${escapeHtml(res.message || "Fitur Scan Struk membutuhkan GEMINI_API_KEY di pengaturan server.")}</div>`;
            if (unconfEl) {
              unconfEl.hidden = false;
              unconfEl.textContent = res.message || unconfEl.textContent;
            }
            return;
          }

          if (unconfEl) unconfEl.hidden = true;
          dropzone.classList.add("is-detected");
          bodyEl.scrollTop = 0;
          statusEl.innerHTML = `<strong>Terdeteksi:</strong> ${escapeHtml(res.summary_text || "Data struk berhasil dibaca")}`;
          const warnings = Array.isArray(res.warnings) ? res.warnings : [];
          warnEl.innerHTML = warnings.length
            ? warnings.map((w) => `<div>Catatan: ${escapeHtml(w)}</div>`).join("")
            : `<div>Cek sekilas hasil di bawah, lalu tekan Simpan.</div>`;

          // Pindah tab otomatis
          switchTab(res.type || "expense");

          // Isi tanggal & nominal utama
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
              const combined = [res.description, res.notes].filter(Boolean).join(" - ").slice(0, 180);
              notesIn.value = combined;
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
              const combined = [res.description, res.notes].filter(Boolean).join(" - ").slice(0, 180);
              notesIn.value = combined;
            }
          }

          showToast("Struk berhasil dibaca. Cek sekilas lalu tekan Simpan.", { type: "success" });
        } catch (err) {
          dropzone.classList.remove("is-scanning");
          dropzone.classList.add("is-warn");
          statusEl.innerHTML = `<strong>Gagal membaca gambar</strong>`;
          warnEl.innerHTML = `<div>${escapeHtml(err.message || "Coba foto yang lebih jelas atau isi manual.")}</div>`;
          showToast(err.message || "Gagal membaca gambar struk.", { type: "error" });
        }
      }

      bodyEl.querySelector("#qa-btn-cancel")?.addEventListener("click", closeDrawer);

      bodyEl.querySelector("#qa-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const entryDate = bodyEl.querySelector("#qa-date")?.value;
        const amountVal = parseNominal(bodyEl.querySelector("#qa-amount")?.value);
        if (!amountVal || amountVal <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          bodyEl.querySelector("#qa-amount")?.focus();
          return;
        }

        submitBtn.disabled = true;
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
          } else {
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
          submitBtn.disabled = false;
        }
      });

      if (triggerFilePicker) {
        setTimeout(() => fileInput?.click(), 120);
      }
    },
  });
}
