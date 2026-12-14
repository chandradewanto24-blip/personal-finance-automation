/* Menu 3: Transaksi (Riwayat & Cepat, Talangan & Split Bill, Catat Manual, Impor CSV 3 Langkah) */

import { api } from "../api.js";
import {
  buildKnownPeopleDatalistOptions,
  renderDebtLedgerSection,
  resolveAliasHint,
} from "../components/debtLedger.js";
import { openTransactionEditor } from "../components/editors.js";
import { renderQuickInputWidget } from "../components/quickInput.js";
import {
  closeDrawer,
  confirmDialog,
  debounce,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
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
  const subTab = state.txSubTab || "history";
  const openReimbCount = Number(state.meta?.open_reimbursements_count || 0);
  const recPendingCount = Number(state.meta?.recurring_reminders_count || 0);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Transaksi</h1>
        <p class="page-header-sub">Catat cepat 1 baris, Split Bill ala GoPay, Buku Utang & Piutang, transaksi rutin, atau impor CSV.</p>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn btn-primary btn-sm" id="btn-tx-open-split-bill">Split Bill</button>
        <div class="tabs-bar" role="tablist" aria-label="Submenu Transaksi">
          <button type="button" class="tab-btn ${subTab === "history" ? "is-active" : ""}" data-sub="history" id="tab-tx-history">Riwayat & Cepat</button>
          <button type="button" class="tab-btn ${subTab === "talangan" ? "is-active" : ""}" data-sub="talangan" id="tab-tx-talangan">
            Utang & Piutang${openReimbCount > 0 ? ` (${openReimbCount})` : ""}
          </button>
          <button type="button" class="tab-btn ${subTab === "recurring" ? "is-active" : ""}" data-sub="recurring" id="tab-tx-recurring">
            Transaksi Rutin${recPendingCount > 0 ? ` (${recPendingCount})` : ""}
          </button>
          <button type="button" class="tab-btn ${subTab === "manual" ? "is-active" : ""}" data-sub="manual" id="tab-tx-manual">Catat Manual</button>
          <button type="button" class="tab-btn ${subTab === "csv" ? "is-active" : ""}" data-sub="csv" id="tab-tx-csv">Impor CSV</button>
        </div>
      </div>
    </div>

    <div id="tx-sub-body"></div>
  `;

  container.querySelector("#btn-tx-open-split-bill")?.addEventListener("click", () => {
    app.openQuickAdd({ initialTab: "split_bill" });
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
  } else if (subTab === "recurring") {
    await renderRecurringTab(subBody, app);
  } else if (subTab === "manual") {
    renderManualTab(subBody, app);
  } else if (subTab === "csv") {
    renderCsvTab(subBody, app);
  } else {
    await renderHistoryTab(subBody, app);
  }
}

async function renderHistoryTab(subBody, app) {
  const { state } = app;
  const categories = state.meta?.categories || [];
  const filters = state.txFilters || { search: "", category_id: "", kind: "all", include_deleted: false };
  state.txFilters = filters;

  subBody.innerHTML = `
    <div id="tx-quick-slot"></div>

    <section class="section-block grid-4" id="tx-totals-cards"></section>

    <section class="section-block card">
      <div class="filter-bar">
        <input type="search" id="tx-search-input" class="input" placeholder="Cari deskripsi, kategori, atau akun..." value="${escapeHtml(filters.search)}" />
        <select id="tx-cat-filter" class="select" aria-label="Filter kategori">
          <option value="">Semua Kategori</option>
          ${categories
            .map(
              (c) =>
                `<option value="${c.id}" ${String(c.id) === String(filters.category_id) ? "selected" : ""}>${escapeHtml(c.name)}</option>`
            )
            .join("")}
        </select>
        <select id="tx-kind-filter" class="select" aria-label="Filter jenis">
          <option value="all" ${filters.kind === "all" ? "selected" : ""}>Semua Jenis</option>
          <option value="budget" ${filters.kind === "budget" ? "selected" : ""}>Budget Harian</option>
          <option value="reward" ${filters.kind === "reward" ? "selected" : ""}>Reward</option>
        </select>
        <label class="checkbox-row" style="white-space:nowrap;">
          <input type="checkbox" id="tx-deleted-toggle" ${filters.include_deleted ? "checked" : ""} />
          <span>Yang dihapus</span>
        </label>
      </div>

      <div id="tx-list-slot"></div>
    </section>
  `;

  const loadList = async () => {
    const res = await api.listTransactions({
      year: state.year,
      month: state.month,
      as_of_date: state.asOfDate,
      category_id: filters.category_id || undefined,
      kind: filters.kind,
      search: filters.search,
      include_deleted: filters.include_deleted ? "true" : "false",
    });

    const totalsEl = subBody.querySelector("#tx-totals-cards");
    totalsEl.innerHTML = `
      <div class="metric-card">
        <div class="metric-label">Jumlah Transaksi</div>
        <div class="kpi-value">${res.totals.count}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Dari Budget Harian</div>
        <div class="kpi-value">${escapeHtml(res.totals.core_budget_expense_formatted)}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Dari Dana Reward</div>
        <div class="kpi-value text-amber">${escapeHtml(res.totals.reward_expense_formatted)}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Total Uang Keluar</div>
        <div class="kpi-value">${escapeHtml(res.totals.total_cash_outflow_formatted)}</div>
      </div>
    `;

    const listEl = subBody.querySelector("#tx-list-slot");
    if (!res.items.length) {
      listEl.innerHTML = `
        <div class="empty-state">
          <h3>Belum ada transaksi yang cocok</h3>
          <p>Catat pengeluaran baru lewat Catat Cepat di atas atau ubah filter pencarian.</p>
        </div>
      `;
      return;
    }

    listEl.innerHTML = `
      ${res.period_closed ? '<div class="callout" style="margin-bottom:10px;">Periode bulan ini sudah ditutup. Buka lagi di Dashboard (Analitik & Reward) jika perlu mengubah transaksi.</div>' : ""}
      <div class="list-stack">
        ${res.items
          .map(
            (tx) => `
          <div class="list-row ${tx.is_deleted ? "is-deleted" : ""}" data-tx-row="${tx.id}">
            <div class="list-row-main">
              <div class="list-row-title">
                <span>${escapeHtml(tx.description || tx.category_name)}</span>
                ${tx.is_reward ? '<span class="badge badge-amber">Reward</span>' : tx.locked_pocket_name ? `<span class="badge badge-neutral">Pos: ${escapeHtml(tx.locked_pocket_name)}</span>` : '<span class="badge badge-teal">Budget</span>'}
                ${tx.split_bill_id ? '<span class="badge badge-teal">Split Bill</span>' : ""}
                ${tx.is_deleted ? '<span class="badge badge-red">Dihapus</span>' : ""}
              </div>
              <div class="list-row-sub">
                ${escapeHtml(tx.date_label)} | ${escapeHtml(tx.category_name)} | ${escapeHtml(tx.account_name)}
              </div>
            </div>
            <div class="list-row-right">
              <span class="tx-amount">${escapeHtml(tx.amount_formatted)}</span>
              ${
                res.period_closed
                  ? ""
                  : tx.is_deleted
                    ? `<button type="button" class="btn btn-subtle btn-xs" data-restore-tx="${tx.id}">Pulihkan</button>`
                    : `<div class="row-actions">
                        <button type="button" class="btn btn-subtle btn-xs" data-edit-tx="${tx.id}">Edit</button>
                        <button type="button" class="btn btn-danger-soft btn-xs" data-del-tx="${tx.id}">Hapus</button>
                      </div>`
              }
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    `;

    listEl.querySelectorAll("[data-edit-tx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tx = res.items.find((t) => t.id === Number(btn.dataset.editTx));
        if (tx) {
          openTransactionEditor(tx, {
            state,
            onSaved: async () => {
              await app.refreshMeta();
              await loadList();
            },
          });
        }
      });
    });

    listEl.querySelectorAll("[data-del-tx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const txId = Number(btn.dataset.delTx);
        const ok = await confirmDialog({
          title: "Hapus transaksi ini?",
          message: "Saldo dompet dan sisa budget harian akan dikembalikan otomatis.",
          okLabel: "Hapus",
          danger: true,
        });
        if (!ok) return;
        try {
          const delRes = await api.deleteTransaction(txId);
          showToast(delRes.message, {
            type: "success",
            actionLabel: "Urungkan",
            onAction: async () => {
              await api.restoreTransaction(txId);
              await app.refreshMeta();
              await loadList();
              showToast("Transaksi dipulihkan kembali.", { type: "success" });
            },
          });
          await app.refreshMeta();
          await loadList();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });

    listEl.querySelectorAll("[data-restore-tx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const txId = Number(btn.dataset.restoreTx);
        try {
          const restRes = await api.restoreTransaction(txId);
          showToast(restRes.message, { type: "success" });
          await app.refreshMeta();
          await loadList();
        } catch (err) {
          showToast(err.message, { type: "error" });
        }
      });
    });
  };

  renderQuickInputWidget(subBody.querySelector("#tx-quick-slot"), {
    state,
    inputId: "quick-input-box",
    onSaved: async () => {
      await app.refreshMeta();
      await loadList();
    },
  });

  const debouncedReload = debounce(loadList, 200);
  subBody.querySelector("#tx-search-input").addEventListener("input", (ev) => {
    filters.search = ev.target.value;
    debouncedReload();
  });
  subBody.querySelector("#tx-cat-filter").addEventListener("change", (ev) => {
    filters.category_id = ev.target.value;
    loadList();
  });
  subBody.querySelector("#tx-kind-filter").addEventListener("change", (ev) => {
    filters.kind = ev.target.value;
    loadList();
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

function renderManualTab(subBody, app) {
  const { state } = app;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];
  const pockets = state.meta?.locked_pockets || [];

  subBody.innerHTML = `
    <section class="card" style="max-width:680px;">
      <h2 style="margin-bottom:4px;">Catat Pengeluaran Manual</h2>
      <p class="text-muted" style="font-size:0.82rem;margin-top:0;margin-bottom:14px;">Isi tanggal, nominal rupiah (mendukung hingga 2 angka sen), kategori, akun, Pos Terkunci, atau opsi Talangan / Split Bill.</p>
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
          ${
            pockets.length
              ? `
            <div class="field field-full">
              <label for="man-pocket">Ambil dari Pos Terkunci (Opsional)</label>
              <select id="man-pocket" name="locked_pocket_id" class="select">
                <option value="">Tidak (pakai budget harian)</option>
                ${pockets
                  .map(
                    (p) =>
                      `<option value="${p.id}">${escapeHtml(p.name)} (Sisa ${escapeHtml(p.remaining_amount_formatted)})</option>`
                  )
                  .join("")}
              </select>
              <div class="form-hint">Jika dipilih, memotong saldo dompet dan Pos Terkunci tanpa mengurangi jatah budget harian.</div>
            </div>
          `
              : ""
          }
          <div class="field field-full">
            <label for="man-desc">Catatan</label>
            <input id="man-desc" name="description" type="text" class="input" placeholder="Contoh: Belanja dapur mingguan" />
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_reward" id="man-reward-chk" />
              <span>Pakai dana Reward (dicatat terpisah dari jatah budget harian)</span>
            </label>
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_split" id="man-split-chk" />
              <span>Ini transaksi Talangan / Reimburse / Split Bill</span>
            </label>
          </div>
        </div>

        <div id="man-split-panel" style="margin-top:12px;padding:12px;border-radius:10px;border:1px solid var(--border-subtle);background:var(--bg-surface-soft);" hidden>
          <div class="form-grid">
            <div class="field">
              <label for="man-split-dir">Arah Talangan</label>
              <select id="man-split-dir" name="split_direction" class="select">
                <option value="receivable">Saya Talangin (Piutang)</option>
                <option value="payable">Ditalangin Teman (Utang)</option>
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
              <label for="man-split-personal">Porsi Pribadi (Rp, 0 = murni talangan)</label>
              <input id="man-split-personal" name="personal_share" type="text" class="input num" inputmode="decimal" data-nominal value="" placeholder="Contoh: 0 (murni talangan)" />
            </div>
          </div>
          <div class="split-preview-box" id="man-split-preview" style="margin-top:10px;">
            Budget harian hanya terpotong sebesar porsi pribadi.
          </div>
        </div>

        <div class="form-actions">
          <button type="submit" class="btn btn-primary" id="btn-man-submit">Simpan Pengeluaran</button>
        </div>
      </form>
    </section>
  `;

  const form = subBody.querySelector("#manual-expense-form");
  const splitChk = subBody.querySelector("#man-split-chk");
  const splitPanel = subBody.querySelector("#man-split-panel");
  const splitCpInp = subBody.querySelector("#man-split-cp");
  const splitCpHint = subBody.querySelector("#man-split-cp-hint");
  const splitN = subBody.querySelector("#man-split-n");
  const amtInp = subBody.querySelector("#man-amount");
  const personalInp = subBody.querySelector("#man-split-personal");
  const splitPrev = subBody.querySelector("#man-split-preview");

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
    const total = parseRpDigits(amtInp.value);
    const personal = parseRpDigits(personalInp.value);
    const reimb = Math.max(0, total - personal);
    splitPrev.innerHTML = `Total <strong class="num">${formatRupiah(total)}</strong> | Porsi pribadi masuk budget: <strong class="num">${formatRupiah(personal)}</strong> | Dicatat sebagai talangan: <strong class="num text-pos">${formatRupiah(reimb)}</strong>.`;
  };

  splitChk.addEventListener("change", () => {
    splitPanel.hidden = !splitChk.checked;
    refreshSplitPreview();
  });
  splitN.addEventListener("input", () => {
    const n = Math.max(1, Number(splitN.value || 1));
    const total = parseRpDigits(amtInp.value);
    if (n >= 2 && total > 0) personalInp.value = equalShareValue(total, n);
    else if (n === 1) personalInp.value = "";
    refreshSplitPreview();
  });
  amtInp.addEventListener("input", () => {
    if (splitChk.checked) {
      const n = Math.max(1, Number(splitN.value || 1));
      const total = parseRpDigits(amtInp.value);
      if (n >= 2 && total > 0) personalInp.value = equalShareValue(total, n);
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
        const total = parseRpDigits(fd.get("amount"));
        const personal = parseRpDigits(fd.get("personal_share"));
        const res = await api.createReimbursement({
          direction: dir,
          transaction_date: String(fd.get("transaction_date") || ""),
          counterparty: String(fd.get("split_counterparty") || "").trim() || "Teman",
          description: String(fd.get("description") || ""),
          category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
          total_amount: total,
          personal_share: personal,
          reimbursable_amount: dir === "payable" && personal >= total ? total : Math.max(0, total - personal),
          split_count: Math.max(1, Number(fd.get("split_count") || 1)),
          account_id: dir === "receivable" && fd.get("account_id") ? Number(fd.get("account_id")) : null,
        });
        showToast(res.message, { type: "success" });
      } else {
        const res = await api.createTransaction({
          transaction_date: String(fd.get("transaction_date") || ""),
          amount: String(fd.get("amount") || ""),
          category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
          account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
          locked_pocket_id: fd.get("locked_pocket_id") ? Number(fd.get("locked_pocket_id")) : null,
          description: String(fd.get("description") || ""),
          is_reward: fd.get("is_reward") === "on",
          is_complete: true,
        });
        showToast(res.message, { type: "success" });
      }
      form.reset();
      splitPanel.hidden = true;
      form.querySelector("#man-date").value = state.asOfDate;
      await app.refreshMeta();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}

function renderCsvTab(subBody, app) {
  const { state } = app;
  const accounts = state.meta?.accounts || [];
  let currentPreview = null;

  subBody.innerHTML = `
    <section class="card">
      <div class="card-title-row">
        <div>
          <h2>Impor Mutasi CSV (3 Langkah Aman)</h2>
          <p class="text-muted" style="font-size:0.82rem;margin-top:2px;">
            Pratinjau otomatis sebelum menyimpan, lengkap dengan kategori otomatis dan anti data ganda (SHA-256).
          </p>
        </div>
        <a class="btn btn-subtle btn-sm" href="${escapeHtml(api.csvSampleUrl(state.asOfDate))}" download>Unduh Contoh CSV</a>
      </div>

      <form id="csv-upload-form" style="margin-top:12px;">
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
    </section>
  `;

  const previewSlot = subBody.querySelector("#csv-preview-slot");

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
      <div class="grid-4" style="margin-bottom:14px;">
        <div class="metric-card"><div class="metric-label">Siap Disimpan</div><div class="kpi-value text-pos">${pv.summary.ready_count}</div></div>
        <div class="metric-card"><div class="metric-label">Data Ganda</div><div class="kpi-value">${pv.summary.duplicate_count}</div></div>
        <div class="metric-card"><div class="metric-label">Total Pengeluaran</div><div class="kpi-value">${escapeHtml(pv.summary.total_ready_expense_formatted)}</div></div>
        <div class="metric-card"><div class="metric-label">Total Pemasukan</div><div class="kpi-value text-pos">${escapeHtml(pv.summary.total_ready_income_formatted)}</div></div>
      </div>

      <details style="margin-bottom:14px;">
        <summary style="cursor:pointer;font-weight:700;font-size:0.84rem;color:var(--text-secondary);">
          2. Sesuaikan Pemetaan Kolom CSV (Opsional)
        </summary>
        <div class="form-grid-3" style="margin-top:10px;" id="csv-map-grid">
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
                <td>${r.kind === "income" ? "Pemasukan" : r.is_reward ? "★ Reward" : "Pengeluaran"}</td>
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
      const accVal = subBody.querySelector("#csv-account").value;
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
        await app.refreshMeta();
        const fd = new FormData();
        fd.append("csv_content", currentPreview.csv_content);
        if (currentPreview.account_id) fd.append("account_id", String(currentPreview.account_id));
        const refreshed = await api.previewCsv(fd);
        renderPreviewResult(refreshed);
      } catch (err) {
        showToast(err.message, { type: "error" });
      } finally {
        btn.disabled = false;
      }
    });
  };

  subBody.querySelector("#csv-upload-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fileInput = subBody.querySelector("#csv-file");
    if (!fileInput.files || !fileInput.files[0]) {
      showToast("Pilih file CSV dulu, atau klik 'Coba Pakai Contoh CSV'.", { type: "error" });
      return;
    }
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    const accVal = subBody.querySelector("#csv-account").value;
    if (accVal) fd.append("account_id", accVal);
    try {
      const pv = await api.previewCsv(fd);
      renderPreviewResult(pv);
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });

  subBody.querySelector("#btn-csv-use-sample").addEventListener("click", async () => {
    const fd = new FormData();
    fd.append("use_sample", "true");
    fd.append("reference_date", state.asOfDate);
    const accVal = subBody.querySelector("#csv-account").value;
    if (accVal) fd.append("account_id", accVal);
    try {
      const pv = await api.previewCsv(fd);
      renderPreviewResult(pv);
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  });
}

async function renderRecurringTab(subBody, app) {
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
          <h3 style="margin-bottom:2px;">Template & Pengingat Transaksi Rutin (${escapeHtml(res.month_label || "")})</h3>
          <p class="text-muted" style="font-size:0.8rem;">
            Catat tagihan kos, internet, langganan, gaji, atau setoran pos terkunci secara konsisten tanpa dobel catat.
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
      onSaved: async () => {
        await app.refreshAll();
      },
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
          onSaved: async () => {
            await app.refreshAll();
          },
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
