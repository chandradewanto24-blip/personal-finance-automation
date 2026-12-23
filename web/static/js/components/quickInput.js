/* Komponen Catat Cepat 1 Baris (dipakai di Dashboard dan Transaksi) */

import { api } from "../api.js";
import {
  debounce,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  parseNominal,
  showToast,
} from "../utils.js";
import { openQuickAddModal } from "./quickAddModal.js";

export function renderQuickInputWidget(container, { state, onSaved, inputId = "quick-input-box" }) {
  if (!container) return;
  const meta = state.meta;
  const categories = meta?.categories || [];
  const accounts = meta?.accounts || [];
  const pockets = meta?.locked_pockets || [];
  const incomeSources = meta?.income_sources || ["Gaji Bulanan", "Lainnya"];

  container.innerHTML = `
    <div class="quick-bar">
      <div class="card-title-row" style="margin-bottom:8px;">
        <div>
          <h3>Catat Cepat 1 Baris</h3>
          <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Ketik nominal dan keterangan, atau pakai Scan Struk / Split Bill.</p>
        </div>
        <span class="badge badge-teal">Shortcut /</span>
      </div>
      <div class="quick-input-row">
        <input
          type="text"
          id="${escapeHtml(inputId)}"
          class="quick-input-field"
          placeholder="Contoh: makan siang 35rb bca  atau  kopi 45k reward  atau  tf bca ke gopay 200rb"
          autocomplete="off"
        />
        <div class="quick-input-actions">
          <button type="button" class="btn btn-subtle btn-sm" data-action="scan-receipt" title="Scan foto struk atau screenshot m-Banking">
            Scan Struk
          </button>
          <button type="button" class="btn btn-subtle btn-sm" data-action="open-split-bill" title="Bagi tagihan struk per item ala GoPay">
            Split Bill
          </button>
          <button type="button" class="btn btn-primary btn-sm" data-action="parse">Pratinjau</button>
        </div>
      </div>
      <div class="quick-preview-box" data-role="preview" hidden></div>
    </div>
  `;

  const inputEl = container.querySelector(`#${inputId}`);
  const parseBtn = container.querySelector('[data-action="parse"]');
  const scanBtn = container.querySelector('[data-action="scan-receipt"]');
  const splitBtn = container.querySelector('[data-action="open-split-bill"]');
  const previewEl = container.querySelector('[data-role="preview"]');

  scanBtn?.addEventListener("click", () => {
    openQuickAddModal(
      {
        state,
        refreshAll: typeof onSaved === "function" ? onSaved : async () => {},
      },
      { initialTab: "expense", triggerFilePicker: false }
    );
  });

  splitBtn?.addEventListener("click", () => {
    openQuickAddModal(
      {
        state,
        refreshAll: typeof onSaved === "function" ? onSaved : async () => {},
      },
      { initialTab: "split_bill", triggerFilePicker: false }
    );
  });

  let lastParsed = null;

  const renderPreview = (parsed) => {
    lastParsed = parsed;
    if (!parsed || !parsed.raw_text) {
      previewEl.hidden = true;
      return;
    }

    const kindBadge =
      parsed.kind === "income"
        ? '<span class="badge badge-green">Pemasukan</span>'
        : parsed.kind === "transfer"
          ? '<span class="badge badge-teal">Transfer Antar Akun</span>'
          : parsed.is_reward
            ? '<span class="badge badge-amber">Pengeluaran Reward</span>'
            : '<span class="badge badge-neutral">Pengeluaran Harian</span>';

    const warningsHtml =
      parsed.warnings && parsed.warnings.length
        ? `<div class="callout callout-warn" style="margin-bottom:10px;">${parsed.warnings.map(escapeHtml).join(" ")}</div>`
        : "";

    let extraFields = "";
    if (parsed.kind === "expense") {
      extraFields = `
        <div class="field">
          <label>Kategori</label>
          <select class="select" name="category_id">
            ${categories
              .map(
                (c) =>
                  `<option value="${c.id}" ${c.id === parsed.category_id ? "selected" : ""}>${escapeHtml(c.name)}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label>Akun (Opsional)</label>
          <select class="select" name="account_id">
            <option value="">(Tanpa Akun)</option>
            ${accounts
              .map(
                (a) =>
                  `<option value="${a.id}" ${a.id === parsed.account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
              )
              .join("")}
          </select>
        </div>
        ${
          pockets.length
            ? `
          <div class="field field-full">
            <label>Ambil dari Pos Terkunci (Opsional)</label>
            <select class="select" name="locked_pocket_id">
              <option value="">Tidak (pakai budget harian)</option>
              ${pockets
                .map(
                  (p) =>
                    `<option value="${p.id}">${escapeHtml(p.name)} (Sisa ${escapeHtml(p.remaining_amount_formatted)})</option>`
                )
                .join("")}
            </select>
          </div>
        `
            : ""
        }
        <div class="field field-full">
          <label class="checkbox-row">
            <input type="checkbox" name="is_reward" ${parsed.is_reward ? "checked" : ""} />
            <span>Pakai dana Reward (tidak memotong jatah budget harian)</span>
          </label>
        </div>
        <div class="field field-full">
          <label class="checkbox-row">
            <input type="checkbox" name="is_split" data-role="qi-split-toggle" />
            <span>Ini transaksi Talangan / Reimburse / Split Bill</span>
          </label>
        </div>
        <div class="field field-full" data-role="qi-split-box" hidden>
          <div class="form-grid" style="padding:10px;border-radius:9px;border:1px solid var(--border-subtle);background:var(--bg-surface);">
            <div class="field">
              <label>Arah Talangan</label>
              <select class="select" name="split_direction">
                <option value="receivable">Saya Talangin (Piutang)</option>
                <option value="payable">Ditalangin Teman (Utang)</option>
              </select>
            </div>
            <div class="field">
              <label>Nama Teman / Kantor</label>
              <input type="text" class="input" name="split_counterparty" placeholder="Misal: Budi atau Kantor" />
            </div>
            <div class="field">
              <label>Bagi Rata (Jumlah Orang)</label>
              <input type="number" class="input num" name="split_count" min="1" max="50" value="1" />
            </div>
            <div class="field">
              <label>Porsi Pribadi (Rp, kosong = murni talangan)</label>
              <input type="text" class="input num" name="personal_share" value="" placeholder="Contoh: 0 atau 50.000" inputmode="decimal" data-nominal />
            </div>
          </div>
        </div>
      `;
    } else if (parsed.kind === "income") {
      extraFields = `
        <div class="field">
          <label>Sumber Pemasukan</label>
          <select class="select" name="income_source">
            ${incomeSources
              .map(
                (src) =>
                  `<option value="${escapeHtml(src)}" ${src === parsed.income_source ? "selected" : ""}>${escapeHtml(src)}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label>Akun Tujuan</label>
          <select class="select" name="account_id">
            ${
              accounts.length === 0
                ? '<option value="">Belum ada akun (buat dulu di Dompet)</option>'
                : accounts
                    .map(
                      (a) =>
                        `<option value="${a.id}" ${a.id === parsed.account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
                    )
                    .join("")
            }
          </select>
        </div>
      `;
    } else if (parsed.kind === "transfer") {
      extraFields = `
        <div class="field">
          <label>Dari Akun</label>
          <select class="select" name="from_account_id">
            ${accounts
              .map(
                (a) =>
                  `<option value="${a.id}" ${a.id === parsed.from_account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label>Ke Akun</label>
          <select class="select" name="to_account_id">
            ${accounts
              .map(
                (a) =>
                  `<option value="${a.id}" ${a.id === parsed.to_account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label>Biaya Admin (Rp, opsional)</label>
          <input type="text" class="input num" name="fee_amount" value="${parsed.fee_amount ? formatNominalInputValue(parsed.fee_amount, { keepZero: false }) : ""}" placeholder="Contoh: 2.500" inputmode="decimal" data-nominal />
        </div>
      `;
    }

    previewEl.hidden = false;
    previewEl.innerHTML = `
      <div class="card-title-row" style="margin-bottom:10px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          ${kindBadge}
          <span class="num" style="font-weight:800;font-size:0.95rem;">${parsed.amount ? formatRupiah(parsed.amount) : "Nominal belum terdeteksi"}</span>
        </div>
        <button type="button" class="btn btn-ghost btn-xs" data-action="clear-preview">Tutup</button>
      </div>
      ${warningsHtml}
      <form data-role="commit-form">
        <div class="form-grid">
          <div class="field">
            <label>Tanggal</label>
            <input type="date" class="input" name="entry_date" value="${escapeHtml(parsed.entry_date)}" required />
          </div>
          <div class="field">
            <label>Nominal (Rp)</label>
            <input type="text" class="input num" name="amount" value="${parsed.amount ? formatNominalInputValue(parsed.amount, { keepZero: false }) : ""}" placeholder="Contoh: 35.000 atau 745.142,89" inputmode="decimal" data-nominal required />
          </div>
          <div class="field field-full">
            <label>Catatan</label>
            <input type="text" class="input" name="description" value="${escapeHtml(parsed.description)}" />
          </div>
          ${extraFields}
        </div>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary btn-sm">Simpan Sekarang</button>
        </div>
      </form>
    `;

    previewEl.querySelector('[data-action="clear-preview"]').addEventListener("click", () => {
      previewEl.hidden = true;
      lastParsed = null;
    });

    const splitToggle = previewEl.querySelector('[data-role="qi-split-toggle"]');
    const splitBox = previewEl.querySelector('[data-role="qi-split-box"]');
    const formRef = previewEl.querySelector('[data-role="commit-form"]');
    if (splitToggle && splitBox && formRef) {
      splitToggle.addEventListener("change", () => {
        splitBox.hidden = !splitToggle.checked;
      });
      const splitCountInp = formRef.querySelector('input[name="split_count"]');
      const amountInp = formRef.querySelector('input[name="amount"]');
      const shareInp = formRef.querySelector('input[name="personal_share"]');
      splitCountInp?.addEventListener("input", () => {
        const n = Math.max(1, Number(splitCountInp.value || 1));
        const total = parseNominal(amountInp?.value) || 0;
        if (n >= 2 && total > 0 && shareInp) {
          shareInp.value = formatNominalInputValue(Math.round((total / n) * 100) / 100);
        }
      });
    }

    previewEl.querySelector('[data-role="commit-form"]').addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const submitBtn = ev.currentTarget.querySelector('button[type="submit"]');
      submitBtn.disabled = true;
      try {
        const parsedAmount = parseNominal(fd.get("amount"));
        if (!parsedAmount || parsedAmount <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          return;
        }
        if (lastParsed.kind === "expense" && fd.get("is_split") === "on") {
          const splitDir = String(fd.get("split_direction") || "receivable");
          const counterparty = String(fd.get("split_counterparty") || "").trim() || "Teman";
          const personalVal = parseNominal(fd.get("personal_share")) ?? 0;
          const res = await api.createReimbursement({
            direction: splitDir,
            transaction_date: String(fd.get("entry_date") || ""),
            counterparty,
            description: String(fd.get("description") || ""),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            total_amount: parsedAmount,
            personal_share: personalVal,
            split_count: Math.max(1, Number(fd.get("split_count") || 1)),
            account_id: splitDir === "receivable" && fd.get("account_id") ? Number(fd.get("account_id")) : null,
          });
          showToast(res.message || "Talangan tersimpan.", { type: "success" });
        } else {
          const feeVal = parseNominal(fd.get("fee_amount")) ?? 0;
          const res = await api.commitQuickInput({
            kind: lastParsed.kind,
            entry_date: String(fd.get("entry_date") || ""),
            amount: parsedAmount,
            description: String(fd.get("description") || ""),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            locked_pocket_id: fd.get("locked_pocket_id") ? Number(fd.get("locked_pocket_id")) : null,
            is_reward: fd.get("is_reward") === "on",
            income_source: fd.get("income_source") ? String(fd.get("income_source")) : null,
            from_account_id: fd.get("from_account_id") ? Number(fd.get("from_account_id")) : null,
            to_account_id: fd.get("to_account_id") ? Number(fd.get("to_account_id")) : null,
            fee_amount: feeVal,
          });
          showToast(res.message || "Berhasil disimpan.", { type: "success" });
        }
        inputEl.value = "";
        previewEl.hidden = true;
        if (typeof onSaved === "function") await onSaved();
      } catch (err) {
        showToast(err.message, { type: "error" });
      } finally {
        submitBtn.disabled = false;
      }
    });
  };

  const runParse = async () => {
    const text = inputEl.value.trim();
    if (!text) {
      previewEl.hidden = true;
      return;
    }
    try {
      const parsed = await api.parseQuickInput({
        text,
        reference_date: state.asOfDate,
      });
      renderPreview(parsed);
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  };

  const debouncedParse = debounce(runParse, 280);
  inputEl.addEventListener("input", debouncedParse);
  inputEl.addEventListener("keydown", (ev) => {
    if (ev.isComposing) return;
    if (ev.key === "Enter") {
      ev.preventDefault();
      runParse();
    }
  });
  parseBtn.addEventListener("click", runParse);
}
