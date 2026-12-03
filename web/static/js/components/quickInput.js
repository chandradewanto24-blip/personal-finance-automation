/* Komponen Catat Cepat 1 Baris (dipakai di Dashboard dan Transaksi) */

import { api } from "../api.js";
import { debounce, escapeHtml, formatRupiah, showToast } from "../utils.js";

export function renderQuickInputWidget(container, { state, onSaved, inputId = "quick-input-box" }) {
  if (!container) return;
  const meta = state.meta;
  const samples = meta?.quick_samples || [];
  const categories = meta?.categories || [];
  const accounts = meta?.accounts || [];
  const incomeSources = meta?.income_sources || ["Gaji Bulanan", "Lainnya"];

  container.innerHTML = `
    <div class="quick-bar">
      <div class="card-title-row" style="margin-bottom:10px;">
        <div>
          <h3>Catat Cepat 1 Baris</h3>
          <p class="text-muted" style="font-size:0.78rem;margin-top:2px;">Ketik santai seperti di chat: pengeluaran, reward, pemasukan, atau transfer antar akun.</p>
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
        <button type="button" class="btn btn-primary" data-action="parse">Pratinjau</button>
      </div>
      <div class="chip-row">
        <span class="text-muted" style="font-size:0.74rem;font-weight:600;">Coba cepat:</span>
        ${samples
          .map(
            (s) =>
              `<button type="button" class="chip" data-sample="${escapeHtml(s.text)}">${escapeHtml(s.label)}</button>`
          )
          .join("")}
      </div>
      <div class="quick-preview-box" data-role="preview" hidden></div>
    </div>
  `;

  const inputEl = container.querySelector(`#${inputId}`);
  const parseBtn = container.querySelector('[data-action="parse"]');
  const previewEl = container.querySelector('[data-role="preview"]');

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
            ? '<span class="badge badge-amber">★ Pengeluaran Reward</span>'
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
        <div class="field field-full">
          <label class="checkbox-row">
            <input type="checkbox" name="is_reward" ${parsed.is_reward ? "checked" : ""} />
            <span>Pakai dana Reward (tidak memotong jatah budget harian)</span>
          </label>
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
          <label>Biaya Admin (Rp)</label>
          <input type="text" class="input num" name="fee_amount" value="${parsed.fee_amount || 0}" inputmode="numeric" />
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
            <input type="text" class="input num" name="amount" value="${parsed.amount || ""}" placeholder="Contoh: 35000" inputmode="numeric" required />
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

    previewEl.querySelector('[data-role="commit-form"]').addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      const submitBtn = ev.currentTarget.querySelector('button[type="submit"]');
      submitBtn.disabled = true;
      try {
        const body = {
          kind: lastParsed.kind,
          entry_date: String(fd.get("entry_date") || ""),
          amount: String(fd.get("amount") || ""),
          description: String(fd.get("description") || ""),
          category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
          account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
          is_reward: fd.get("is_reward") === "on",
          income_source: fd.get("income_source") ? String(fd.get("income_source")) : null,
          from_account_id: fd.get("from_account_id") ? Number(fd.get("from_account_id")) : null,
          to_account_id: fd.get("to_account_id") ? Number(fd.get("to_account_id")) : null,
          fee_amount: fd.get("fee_amount") ? String(fd.get("fee_amount")) : 0,
        };
        const res = await api.commitQuickInput(body);
        showToast(res.message || "Berhasil disimpan.", { type: "success" });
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
    if (ev.key === "Enter") {
      ev.preventDefault();
      runParse();
    }
  });
  parseBtn.addEventListener("click", runParse);

  container.querySelectorAll(".chip[data-sample]").forEach((chip) => {
    chip.addEventListener("click", () => {
      inputEl.value = chip.dataset.sample || "";
      inputEl.focus();
      runParse();
    });
  });
}
