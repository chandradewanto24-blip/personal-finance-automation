/* Panel Samping Geser / Bottom Sheet untuk Edit Instan (Transaksi, Akun, Budget, Kategori) */

import { api } from "../api.js";
import { closeDrawer, escapeHtml, openDrawer, showToast } from "../utils.js";

export function openTransactionEditor(tx, { state, onSaved }) {
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];

  openDrawer({
    title: "Edit Pengeluaran",
    subtitle: `${tx.date_label} (${tx.amount_formatted})`,
    html: `
      <form id="drawer-edit-tx-form">
        <div class="form-grid">
          <div class="field">
            <label for="edit-tx-date">Tanggal</label>
            <input id="edit-tx-date" name="transaction_date" type="date" class="input" value="${escapeHtml(tx.transaction_date)}" required />
          </div>
          <div class="field">
            <label for="edit-tx-amount">Nominal (Rp)</label>
            <input id="edit-tx-amount" name="amount" type="text" class="input num" value="${tx.amount}" inputmode="numeric" required />
          </div>
          <div class="field field-full">
            <label for="edit-tx-cat">Kategori</label>
            <select id="edit-tx-cat" name="category_id" class="select">
              ${categories
                .map(
                  (c) =>
                    `<option value="${c.id}" ${c.id === tx.category_id ? "selected" : ""}>${escapeHtml(c.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="edit-tx-acc">Akun Sumber Dana</label>
            <select id="edit-tx-acc" name="account_id" class="select">
              <option value="">(Tanpa Akun)</option>
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${a.id === tx.account_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="edit-tx-desc">Catatan</label>
            <input id="edit-tx-desc" name="description" type="text" class="input" value="${escapeHtml(tx.description)}" placeholder="Contoh: Makan siang" />
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_reward" ${tx.is_reward ? "checked" : ""} />
              <span>Pakai dana Reward (terpisah dari budget harian)</span>
            </label>
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Perubahan</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-edit-tx-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.updateTransaction(tx.id, {
            transaction_date: String(fd.get("transaction_date") || ""),
            amount: String(fd.get("amount") || ""),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            description: String(fd.get("description") || ""),
            is_reward: fd.get("is_reward") === "on",
            is_complete: true,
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

export function openAccountEditor(account, { state, onSaved }) {
  const isNew = !account;
  const types = state.meta?.account_types || [
    { value: "bank", label: "Rekening Bank" },
    { value: "ewallet", label: "E-Wallet" },
    { value: "cash", label: "Kas / Tunai" },
    { value: "savings", label: "Tabungan" },
    { value: "reward_wallet", label: "Dompet Reward" },
  ];

  openDrawer({
    title: isNew ? "Tambah Akun / Dompet" : `Edit Akun: ${account.name}`,
    subtitle: isNew
      ? "Saldo akan otomatis berubah mengikuti transaksi, pemasukan, dan transfer."
      : `Saldo saat ini: ${account.current_balance_formatted}`,
    html: `
      <form id="drawer-account-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="acc-name-input">Nama Akun</label>
            <input id="acc-name-input" name="name" type="text" class="input" value="${escapeHtml(account?.name || "")}" placeholder="Contoh: Bank BCA, GoPay, Dompet Tunai" required />
          </div>
          <div class="field field-full">
            <label for="acc-type-select">Jenis Akun</label>
            <select id="acc-type-select" name="account_type" class="select">
              ${types
                .map(
                  (t) =>
                    `<option value="${escapeHtml(t.value)}" ${t.value === (account?.account_type || "bank") ? "selected" : ""}>${escapeHtml(t.label)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="acc-init-bal">Saldo Awal (Rp)</label>
            <input id="acc-init-bal" name="initial_balance" type="text" class="input num" value="${account ? account.initial_balance : 0}" inputmode="numeric" required />
          </div>
          ${
            isNew
              ? ""
              : `
            <div class="field field-full">
              <label class="checkbox-row">
                <input type="checkbox" name="is_active" ${account.is_active ? "checked" : ""} />
                <span>Akun aktif dipakai untuk pencatatan</span>
              </label>
            </div>
          `
          }
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">${isNew ? "Simpan Akun" : "Simpan Perubahan"}</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-account-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const payload = {
            name: String(fd.get("name") || "").trim(),
            account_type: String(fd.get("account_type") || "bank"),
            initial_balance: String(fd.get("initial_balance") || "0"),
          };
          const res = isNew
            ? await api.createAccount(payload)
            : await api.updateAccount(account.id, {
                ...payload,
                is_active: fd.get("is_active") === "on",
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

export function openBudgetPeriodEditor(period, { onSaved }) {
  openDrawer({
    title: `Atur Target Budget ${period.label}`,
    subtitle: "Menentukan jatah harian, kontrol rollover, dan pembagian sisa akhir bulan.",
    html: `
      <form id="drawer-period-form">
        <div class="form-grid">
          <div class="field">
            <label for="bp-monthly">Target Budget Bulanan (Rp)</label>
            <input id="bp-monthly" name="monthly_budget" type="text" class="input num" value="${period.monthly_budget || 3000000}" inputmode="numeric" required />
          </div>
          <div class="field">
            <label for="bp-daily">Budget Dasar Harian (Rp)</label>
            <input id="bp-daily" name="default_daily_budget" type="text" class="input num" value="${period.default_daily_budget || 100000}" inputmode="numeric" required />
          </div>
          <div class="field">
            <label for="bp-sav">Porsi Tabungan (%)</label>
            <input id="bp-sav" name="savings_percentage" type="number" class="input num" value="${period.savings_percentage ?? 80}" min="0" max="100" required />
          </div>
          <div class="field">
            <label for="bp-rew">Porsi Reward (%)</label>
            <input id="bp-rew" name="reward_percentage" type="number" class="input num" value="${period.reward_percentage ?? 10}" min="0" max="100" required />
          </div>
          <div class="field">
            <label for="bp-buf">Cadangan Bulan Depan (%)</label>
            <input id="bp-buf" name="next_month_buffer_percentage" type="number" class="input num" value="${period.next_month_buffer_percentage ?? 10}" min="0" max="100" required />
          </div>
          <div class="field">
            <label for="bp-maxrew">Batas Maksimal Reward (Rp)</label>
            <input id="bp-maxrew" name="maximum_reward" type="text" class="input num" value="${period.maximum_reward ?? 100000}" inputmode="numeric" required />
          </div>
          <div class="field">
            <label for="bp-roll-pct">Pelepasan Rollover (%)</label>
            <input id="bp-roll-pct" name="rollover_release_percentage" type="number" class="input num" value="${period.rollover_release_percentage ?? 100}" min="0" max="100" required />
          </div>
          <div class="field">
            <label for="bp-roll-cap">Batas Tambahan Harian (Rp, 0=bebas)</label>
            <input id="bp-roll-cap" name="max_daily_rollover_cap" type="text" class="input num" value="${period.max_daily_rollover_cap ?? 0}" inputmode="numeric" />
          </div>
          <div class="field field-full">
            <label for="bp-prot">Dana Tabungan Dikunci (Rp)</label>
            <input id="bp-prot" name="protected_savings_buffer" type="text" class="input num" value="${period.protected_savings_buffer ?? 0}" inputmode="numeric" />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Target Budget</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-period-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.saveBudgetPeriod(period.year, period.month, {
            monthly_budget: String(fd.get("monthly_budget") || ""),
            default_daily_budget: String(fd.get("default_daily_budget") || ""),
            savings_percentage: Number(fd.get("savings_percentage") || 80),
            reward_percentage: Number(fd.get("reward_percentage") || 10),
            next_month_buffer_percentage: Number(fd.get("next_month_buffer_percentage") || 10),
            maximum_reward: String(fd.get("maximum_reward") || "100000"),
            rollover_release_percentage: Number(fd.get("rollover_release_percentage") || 100),
            max_daily_rollover_cap: String(fd.get("max_daily_rollover_cap") || "0"),
            protected_savings_buffer: String(fd.get("protected_savings_buffer") || "0"),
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

export function openCategoryEditor(category, { onSaved }) {
  openDrawer({
    title: `Edit Kategori: ${category.name}`,
    subtitle: category.usage_count > 0 ? `Dipakai pada ${category.usage_count} transaksi` : "Belum dipakai pada transaksi",
    html: `
      <form id="drawer-category-form">
        <div class="form-grid">
          <div class="field field-full">
            <label for="cat-name-input">Nama Kategori</label>
            <input id="cat-name-input" name="name" type="text" class="input" value="${escapeHtml(category.name)}" required />
          </div>
          <div class="field field-full">
            <label class="checkbox-row">
              <input type="checkbox" name="is_active" ${category.is_active ? "checked" : ""} />
              <span>Kategori aktif tampil di pilihan transaksi</span>
            </label>
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Perubahan</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-category-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.updateCategory(category.id, {
            name: String(fd.get("name") || "").trim(),
            is_active: fd.get("is_active") === "on",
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
