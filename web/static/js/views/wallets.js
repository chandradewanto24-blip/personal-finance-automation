/* Menu 4: Dompet (Kartu Akun Berwarna + Edit/Hapus Langsung, Pemasukan, Transfer, Cocokkan Saldo) */

import { api } from "../api.js";
import { openAccountEditor } from "../components/editors.js";
import { confirmDialog, escapeHtml, parseNominal, showToast } from "../utils.js";

export async function renderWalletsView(container, app) {
  const { state } = app;
  const data = await api.getWallets({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ledger = data.ledger_summary;
  const subTab = state.walletSubTab || "incomes";
  const activeAccounts = data.accounts.filter((a) => a.is_active);
  const incomeSources = state.meta?.income_sources || ["Gaji Bulanan", "Lainnya"];

  const accountCardsHtml = data.accounts.length
    ? `
      <div class="grid-auto-wallets">
        ${data.accounts
          .map(
            (acc) => `
          <article class="wallet-card type-${escapeHtml(acc.account_type)} ${acc.is_active ? "" : "is-inactive"}" data-account-card="${acc.id}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div style="min-width:0;">
                <h3 style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(acc.name)}</h3>
                <span class="text-muted" style="font-size:0.75rem;">${escapeHtml(acc.account_type_label)}</span>
              </div>
              <span class="badge ${acc.is_active ? "badge-green" : "badge-neutral"}">${acc.is_active ? "Aktif" : "Nonaktif"}</span>
            </div>
            <div>
              <div class="metric-label">Saldo Saat Ini</div>
              <div class="wallet-balance">${escapeHtml(acc.current_balance_formatted)}</div>
              <div class="text-muted" style="font-size:0.74rem;margin-top:2px;">
                Saldo awal ${escapeHtml(acc.initial_balance_formatted)}
                ${acc.reference_count > 0 ? ` | ${acc.reference_count} catatan` : ""}
              </div>
            </div>
            <div class="wallet-actions">
              <button type="button" class="btn btn-subtle btn-xs" data-edit-acc="${acc.id}">Edit</button>
              <button type="button" class="btn btn-danger-soft btn-xs" data-del-acc="${acc.id}">Hapus</button>
            </div>
          </article>
        `
          )
          .join("")}
      </div>
    `
    : `
      <div class="empty-state">
        <h3>Belum ada akun dompet</h3>
        <p>Tambahkan rekening bank, e-wallet, dompet tunai, tabungan, atau dompet reward pertamamu.</p>
        <button type="button" class="btn btn-primary btn-sm" id="btn-empty-add-acc">+ Tambah Akun Baru</button>
      </div>
    `;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Dompet & Rekening</h1>
        <p class="page-header-sub">Pantau semua saldo akun, catat pemasukan, transfer antar akun, dan cocokkan saldo asli.</p>
      </div>
      <button type="button" class="btn btn-primary btn-sm" id="btn-add-account">+ Tambah Akun</button>
    </div>

    <!-- 4 Kartu Ringkasan Saldo -->
    <section class="grid-4">
      <div class="metric-card">
        <div class="metric-label">Total Kekayaan Bersih</div>
        <div class="kpi-value">${escapeHtml(ledger.total_net_worth_formatted)}</div>
        <div class="metric-sub">${ledger.active_account_count} akun aktif</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Dana Cair</div>
        <div class="kpi-value">${escapeHtml(ledger.liquid_balance_formatted)}</div>
        <div class="metric-sub">Bank, E-Wallet & Tunai</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Saldo Tabungan</div>
        <div class="kpi-value">${escapeHtml(ledger.savings_balance_formatted)}</div>
        <div class="metric-sub">Simpanan terpisah</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Dompet Reward</div>
        <div class="kpi-value text-amber">${escapeHtml(ledger.reward_wallet_balance_formatted)}</div>
        <div class="metric-sub">Dana hadiah pribadi</div>
      </div>
    </section>

    <!-- Daftar Kartu Akun -->
    <section class="section-block">
      <div class="section-head">
        <h2>Daftar Akun (${data.accounts.length})</h2>
      </div>
      ${accountCardsHtml}
    </section>

    <!-- Aktivitas Ledger: Pemasukan | Transfer | Cocokkan Saldo -->
    <section class="section-block card">
      <div class="card-title-row" style="margin-bottom:16px;">
        <div class="tabs-bar" role="tablist" aria-label="Aksi Dompet">
          <button type="button" class="tab-btn ${subTab === "incomes" ? "is-active" : ""}" data-wtab="incomes" id="tab-wallet-incomes">Pemasukan</button>
          <button type="button" class="tab-btn ${subTab === "transfers" ? "is-active" : ""}" data-wtab="transfers" id="tab-wallet-transfers">Transfer Antar Akun</button>
          <button type="button" class="tab-btn ${subTab === "reconcile" ? "is-active" : ""}" data-wtab="reconcile" id="tab-wallet-reconcile">Cocokkan Saldo</button>
        </div>
      </div>
      <div id="wallet-sub-slot"></div>
    </section>
  `;

  // Handler Tambah / Edit / Hapus Akun
  const openNewAcc = () => openAccountEditor(null, { state, onSaved: () => app.refreshAll() });
  container.querySelector("#btn-add-account")?.addEventListener("click", openNewAcc);
  container.querySelector("#btn-empty-add-acc")?.addEventListener("click", openNewAcc);

  container.querySelectorAll("[data-edit-acc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const acc = data.accounts.find((a) => a.id === Number(btn.dataset.editAcc));
      if (acc) openAccountEditor(acc, { state, onSaved: () => app.refreshAll() });
    });
  });

  container.querySelectorAll("[data-del-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const acc = data.accounts.find((a) => a.id === Number(btn.dataset.delAcc));
      if (!acc) return;
      const ok = await confirmDialog({
        title: `Hapus akun "${acc.name}"?`,
        message:
          acc.reference_count > 0
            ? `Akun ini masih terhubung ke ${acc.reference_count} catatan. Sistem akan menolak penghapusan permanen; kamu bisa nonaktifkan lewat tombol Edit.`
            : "Akun yang belum punya riwayat transaksi akan dihapus permanen.",
        okLabel: "Hapus Akun",
        danger: true,
      });
      if (!ok) return;
      try {
        const res = await api.deleteAccount(acc.id);
        showToast(res.message, { type: "success" });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });

  container.querySelectorAll("[data-wtab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.walletSubTab = btn.dataset.wtab;
      renderWalletsView(container, app);
    });
  });

  const subSlot = container.querySelector("#wallet-sub-slot");
  if (subTab === "transfers") {
    renderTransfersSubTab(subSlot, data, activeAccounts, app);
  } else if (subTab === "reconcile") {
    renderReconcileSubTab(subSlot, data, activeAccounts, app);
  } else {
    renderIncomesSubTab(subSlot, data, activeAccounts, incomeSources, app);
  }
}

function renderIncomesSubTab(slot, data, activeAccounts, incomeSources, app) {
  const { state } = app;
  const noAcc = activeAccounts.length === 0;

  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Catat Pemasukan</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Pemasukan menambah saldo akun pilihan tanpa mengubah target budget bulananmu.
        </p>
        ${
          noAcc
            ? '<div class="callout">Buat minimal satu akun aktif dulu untuk mencatat pemasukan.</div>'
            : data.period_closed
              ? '<div class="callout">Bulan ini sudah ditutup. Buka periode dulu bila ingin menambah pemasukan.</div>'
              : `
          <form id="wallet-income-form">
            <div class="form-grid">
              <div class="field">
                <label for="inc-date">Tanggal</label>
                <input id="inc-date" name="entry_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="inc-amount">Nominal (Rp)</label>
                <input id="inc-amount" name="amount" type="text" class="input num" placeholder="Contoh: 8.500.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="inc-acc">Masuk ke Akun</label>
                <select id="inc-acc" name="account_id" class="select">
                  ${activeAccounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="inc-source">Sumber Pemasukan</label>
                <select id="inc-source" name="source" class="select">
                  ${incomeSources.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("")}
                </select>
              </div>
              <div class="field field-full">
                <label for="inc-notes">Catatan (Opsional)</label>
                <input id="inc-notes" name="notes" type="text" class="input" placeholder="Contoh: Gaji bulan ini" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Simpan Pemasukan</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <div class="card-title-row">
          <h3>Pemasukan ${escapeHtml(data.month_label)}</h3>
          <strong class="num text-pos">${escapeHtml(data.incomes_total_formatted)}</strong>
        </div>
        ${
          data.incomes.length
            ? `<div class="list-stack">
                ${data.incomes
                  .map(
                    (inc) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(inc.source)}</div>
                      <div class="list-row-sub">${escapeHtml(inc.date_label)} | ${escapeHtml(inc.account_name)} ${inc.notes ? `| ${escapeHtml(inc.notes)}` : ""}</div>
                    </div>
                    <div class="list-row-right">
                      <span class="tx-amount text-pos">+${escapeHtml(inc.amount_formatted)}</span>
                      ${
                        data.period_closed
                          ? ""
                          : `<button type="button" class="btn btn-danger-soft btn-xs" data-del-inc="${inc.id}">Hapus</button>`
                      }
                    </div>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada pemasukan tercatat di bulan ini.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelector("#wallet-income-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createIncome({
        account_id: Number(fd.get("account_id")),
        entry_date: String(fd.get("entry_date") || ""),
        amount: String(fd.get("amount") || ""),
        source: String(fd.get("source") || "Lainnya"),
        notes: String(fd.get("notes") || ""),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });

  slot.querySelectorAll("[data-del-inc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const incId = Number(btn.dataset.delInc);
      try {
        const res = await api.deleteIncome(incId);
        showToast(res.message, {
          type: "success",
          actionLabel: "Urungkan",
          onAction: async () => {
            await api.restoreIncome(incId);
            await app.refreshAll();
            showToast("Catatan pemasukan dipulihkan.", { type: "success" });
          },
        });
        await app.refreshAll();
      } catch (err) {
        showToast(err.message, { type: "error" });
      }
    });
  });
}

function renderTransfersSubTab(slot, data, activeAccounts, app) {
  const { state } = app;
  const needTwo = activeAccounts.length < 2;

  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Catat Transfer Antar Akun</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Pokok transfer hanya memindahkan saldo antar akun. Bila ada biaya admin, hanya biaya admin yang masuk hitungan budget.
        </p>
        ${
          needTwo
            ? '<div class="callout">Tambahkan minimal 2 akun aktif dulu untuk melakukan transfer antar akun.</div>'
            : `
          <form id="wallet-transfer-form">
            <div class="form-grid">
              <div class="field">
                <label for="tr-from">Dari Akun</label>
                <select id="tr-from" name="from_account_id" class="select">
                  ${activeAccounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="tr-to">Ke Akun</label>
                <select id="tr-to" name="to_account_id" class="select">
                  ${activeAccounts.map((a, idx) => `<option value="${a.id}" ${idx === 1 ? "selected" : ""}>${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label for="tr-date">Tanggal</label>
                <input id="tr-date" name="transfer_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="tr-amount">Nominal Transfer (Rp)</label>
                <input id="tr-amount" name="amount" type="text" class="input num" placeholder="Contoh: 250.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="tr-fee">Biaya Admin (Rp)</label>
                <input id="tr-fee" name="fee_amount" type="text" class="input num" value="" placeholder="Contoh: 2.500 (opsional)" inputmode="decimal" data-nominal />
              </div>
              <div class="field">
                <label for="tr-notes">Catatan</label>
                <input id="tr-notes" name="notes" type="text" class="input" placeholder="Contoh: Top up GoPay" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Catat Transfer</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <h3 style="margin-bottom:10px;">Riwayat Transfer</h3>
        ${
          data.transfers.length
            ? `<div class="list-stack">
                ${data.transfers
                  .map(
                    (tr) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(tr.from_account_name)} → ${escapeHtml(tr.to_account_name)}</div>
                      <div class="list-row-sub">
                        ${escapeHtml(tr.date_label)}
                        ${tr.fee_amount > 0 ? ` | Admin ${escapeHtml(tr.fee_amount_formatted)}` : ""}
                        ${tr.notes ? ` | ${escapeHtml(tr.notes)}` : ""}
                      </div>
                    </div>
                    <span class="tx-amount">${escapeHtml(tr.amount_formatted)}</span>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada riwayat transfer.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelector("#wallet-transfer-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createTransfer({
        from_account_id: Number(fd.get("from_account_id")),
        to_account_id: Number(fd.get("to_account_id")),
        transfer_date: String(fd.get("transfer_date") || ""),
        amount: String(fd.get("amount") || ""),
        fee_amount: String(fd.get("fee_amount") || "0"),
        notes: String(fd.get("notes") || ""),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}

function renderReconcileSubTab(slot, data, activeAccounts, app) {
  const { state } = app;
  slot.innerHTML = `
    <div class="grid-2">
      <div>
        <h3 style="margin-bottom:4px;">Cocokkan Saldo Asli</h3>
        <p class="text-muted" style="font-size:0.78rem;margin-bottom:12px;">
          Masukkan saldo asli di aplikasi bank atau dompetmu agar selisih otomatis tercatat dan saldo kembali pas.
        </p>
        ${
          activeAccounts.length === 0
            ? '<div class="callout">Tambahkan minimal satu akun aktif dulu untuk mencocokkan saldo.</div>'
            : `
          <form id="wallet-recon-form">
            <div class="form-grid">
              <div class="field field-full">
                <label for="rec-acc">Pilih Akun</label>
                <select id="rec-acc" name="account_id" class="select">
                  ${activeAccounts
                    .map(
                      (a) =>
                        `<option value="${a.id}">${escapeHtml(a.name)} (Catatan: ${escapeHtml(a.current_balance_formatted)})</option>`
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label for="rec-date">Tanggal</label>
                <input id="rec-date" name="reconciliation_date" type="date" class="input" value="${escapeHtml(state.asOfDate)}" required />
              </div>
              <div class="field">
                <label for="rec-actual">Saldo Asli Sekarang (Rp)</label>
                <input id="rec-actual" name="actual_balance" type="text" class="input num" placeholder="Contoh: 1.250.000,50" inputmode="decimal" data-nominal data-allow-negative="true" required />
              </div>
              <div class="field field-full">
                <label for="rec-notes">Catatan (Opsional)</label>
                <input id="rec-notes" name="notes" type="text" class="input" placeholder="Contoh: Cek saldo akhir minggu" />
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-sm">Simpan Pencocokan</button>
            </div>
          </form>
        `
        }
      </div>

      <div>
        <h3 style="margin-bottom:10px;">Riwayat Cocokkan Saldo</h3>
        ${
          data.reconciliations.length
            ? `<div class="list-stack">
                ${data.reconciliations
                  .map(
                    (rec) => `
                  <div class="list-row" style="padding:10px 12px;">
                    <div class="list-row-main">
                      <div class="list-row-title">${escapeHtml(rec.account_name)}</div>
                      <div class="list-row-sub">
                        ${escapeHtml(rec.date_label)} | Catatan ${escapeHtml(rec.system_balance_formatted)} → Asli ${escapeHtml(rec.actual_balance_formatted)}
                        ${rec.notes ? ` | ${escapeHtml(rec.notes)}` : ""}
                      </div>
                    </div>
                    <span class="tx-amount ${rec.discrepancy_amount < 0 ? "text-neg" : rec.discrepancy_amount > 0 ? "text-pos" : ""}">
                      ${escapeHtml(rec.discrepancy_formatted)}
                    </span>
                  </div>
                `
                  )
                  .join("")}
              </div>`
            : `<p class="text-muted" style="font-size:0.84rem;">Belum ada riwayat pencocokan saldo.</p>`
        }
      </div>
    </div>
  `;

  slot.querySelector("#wallet-recon-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const btn = ev.currentTarget.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const res = await api.createReconciliation({
        account_id: Number(fd.get("account_id")),
        reconciliation_date: String(fd.get("reconciliation_date") || ""),
        actual_balance: String(fd.get("actual_balance") || "0"),
        notes: String(fd.get("notes") || ""),
      });
      showToast(res.message, { type: "success" });
      await app.refreshAll();
    } catch (err) {
      showToast(err.message, { type: "error" });
    } finally {
      btn.disabled = false;
    }
  });
}
