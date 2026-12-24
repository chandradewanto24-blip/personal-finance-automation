/* Panel Samping Geser / Bottom Sheet untuk Edit Instan (Transaksi, Akun, Budget, Kategori) */

import { api } from "../api.js";
import { closeDrawer, escapeHtml, formatNominalInputValue, formatRupiah, openDrawer, parseNominal, showToast } from "../utils.js";

export function openTransactionEditor(tx, { state, onSaved }) {
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];

  const txCategoryId =
    tx.category_id !== null && tx.category_id !== undefined && tx.category_id !== ""
      ? Number(tx.category_id)
      : null;
  const txAccountId =
    tx.account_id !== null && tx.account_id !== undefined && tx.account_id !== ""
      ? Number(tx.account_id)
      : null;
  const txPocketId =
    tx.locked_pocket_id !== null && tx.locked_pocket_id !== undefined && tx.locked_pocket_id !== ""
      ? Number(tx.locked_pocket_id)
      : null;

  const hasTxAccountInList =
    txAccountId !== null && accounts.some((a) => Number(a.id) === txAccountId);
  const fallbackAccountLabel = tx.account_name || `Akun #${txAccountId}`;

  openDrawer({
    title: "Edit Pengeluaran",
    subtitle: `${tx.date_label || tx.transaction_date || ""} (${tx.amount_formatted || ""})`,
    html: `
      ${
        tx.split_bill_id
          ? '<div class="callout" style="margin-bottom:12px;">Transaksi ini terhubung ke <strong>Split Bill</strong>. Perubahan dompet, tanggal, atau kategori akan otomatis disinkronkan ke seluruh catatan Utang & Piutang tertaut.</div>'
          : ""
      }
      <form id="drawer-edit-tx-form">
        <div class="form-grid">
          <div class="field">
            <label for="edit-tx-date">Tanggal</label>
            <input id="edit-tx-date" name="transaction_date" type="date" class="input" value="${escapeHtml(tx.transaction_date)}" required />
          </div>
          <div class="field">
            <label for="edit-tx-amount">Nominal (Rp)</label>
            <input id="edit-tx-amount" name="amount" type="text" class="input num" value="${formatNominalInputValue(tx.amount)}" placeholder="Contoh: 45.000 atau 745.142,89" inputmode="decimal" data-nominal required />
          </div>
          <div class="field field-full">
            <label for="edit-tx-cat">Kategori</label>
            <select id="edit-tx-cat" name="category_id" class="select">
              ${categories
                .map(
                  (c) =>
                    `<option value="${c.id}" ${txCategoryId !== null && Number(c.id) === txCategoryId ? "selected" : ""}>${escapeHtml(c.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field field-full">
            <label for="edit-tx-acc">Akun Sumber Dana</label>
            <select id="edit-tx-acc" name="account_id" class="select">
              <option value="" ${txAccountId === null ? "selected" : ""}>(Tanpa Akun)</option>
              ${
                txAccountId !== null && !hasTxAccountInList
                  ? `<option value="${txAccountId}" selected>${escapeHtml(fallbackAccountLabel)} (Nonaktif)</option>`
                  : ""
              }
              ${accounts
                .map(
                  (a) =>
                    `<option value="${a.id}" ${txAccountId !== null && Number(a.id) === txAccountId ? "selected" : ""}>${escapeHtml(a.name)}</option>`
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
              <span>Budget Khusus (di luar jatah harian)</span>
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
        const parsedAmount = parseNominal(fd.get("amount"));
        if (!parsedAmount || parsedAmount <= 0) {
          showToast("Isi nominal lebih dari Rp0 dulu ya.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const res = await api.updateTransaction(tx.id, {
            transaction_date: String(fd.get("transaction_date") || ""),
            amount: parsedAmount,
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            locked_pocket_id: txPocketId,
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
            <input id="acc-init-bal" name="initial_balance" type="text" class="input num" value="${account ? formatNominalInputValue(account.initial_balance) : ""}" placeholder="Contoh: 0 atau 1.500.000,50" inputmode="decimal" data-nominal />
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
        const rawInit = String(fd.get("initial_balance") || "").trim();
        const initBal = rawInit ? parseNominal(rawInit) : 0;
        if (initBal === null) {
          showToast("Format saldo awal tidak valid.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const payload = {
            name: String(fd.get("name") || "").trim(),
            account_type: String(fd.get("account_type") || "bank"),
            initial_balance: initBal,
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
  const isExisting = Boolean(period.exists ?? period.id ?? period.monthly_budget > 0);
  const mm = String(period.month).padStart(2, "0");
  const lastDay = new Date(period.year, period.month, 0).getDate();
  const minDate = `${period.year}-${mm}-01`;
  const maxDate = `${period.year}-${mm}-${String(lastDay).padStart(2, "0")}`;
  openDrawer({
    title: `Atur Target Budget ${period.label}`,
    subtitle: "Menentukan jatah harian, cutoff tanggal mulai, rollover, dan pembagian sisa akhir bulan.",
    html: `
      <form id="drawer-period-form">
        <div class="form-grid">
          <div class="field">
            <label for="bp-monthly">Target Budget Bulanan (Rp)</label>
            <input id="bp-monthly" name="monthly_budget" type="text" class="input num" value="${isExisting ? formatNominalInputValue(period.monthly_budget, { keepZero: false }) : ""}" placeholder="Contoh: 3.000.000" inputmode="decimal" data-nominal required />
          </div>
          <div class="field">
            <label for="bp-daily">Budget Dasar Harian (Rp)</label>
            <input id="bp-daily" name="default_daily_budget" type="text" class="input num" value="${isExisting ? formatNominalInputValue(period.default_daily_budget, { keepZero: false }) : ""}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal required />
          </div>
          <div class="field">
            <label for="bp-eff-start">Cutoff Mulai (Opsional)</label>
            <input id="bp-eff-start" name="effective_start_date" type="date" class="input" min="${minDate}" max="${maxDate}" value="${escapeHtml(period.effective_start_date || "")}" />
          </div>
          <div class="field">
            <label for="bp-eff-end">Cutoff Akhir (Opsional)</label>
            <input id="bp-eff-end" name="effective_end_date" type="date" class="input" min="${escapeHtml(period.effective_start_date || minDate)}" max="${maxDate}" value="${escapeHtml(period.effective_end_date || "")}" />
          </div>
          <div class="field field-full" style="margin-top:-6px;">
            <div class="form-hint" id="bp-active-days-hint">Tanggal di luar rentang aktif tidak menghasilkan rollover semu dan tidak masuk burn rate.</div>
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
            <input id="bp-maxrew" name="maximum_reward" type="text" class="input num" value="${isExisting ? formatNominalInputValue(period.maximum_reward) : ""}" placeholder="Contoh: 100.000" inputmode="decimal" data-nominal />
          </div>
          <div class="field">
            <label for="bp-roll-pct">Pelepasan Rollover (%)</label>
            <input id="bp-roll-pct" name="rollover_release_percentage" type="number" class="input num" value="${period.rollover_release_percentage ?? 100}" min="0" max="100" required />
          </div>
          <div class="field">
            <label for="bp-roll-cap">Batas Tambahan Harian (Rp, kosong=bebas)</label>
            <input id="bp-roll-cap" name="max_daily_rollover_cap" type="text" class="input num" value="${isExisting && period.max_daily_rollover_cap ? formatNominalInputValue(period.max_daily_rollover_cap, { keepZero: false }) : ""}" placeholder="Contoh: 150.000 (opsional)" inputmode="decimal" data-nominal />
          </div>
          <div class="field field-full">
            <label for="bp-prot">Dana Tabungan Dikunci (Rp)</label>
            <input id="bp-prot" name="protected_savings_buffer" type="text" class="input num" value="${isExisting && period.protected_savings_buffer ? formatNominalInputValue(period.protected_savings_buffer, { keepZero: false }) : ""}" placeholder="Contoh: 500.000 (opsional)" inputmode="decimal" data-nominal />
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Simpan Target Budget</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const startEl = bodyEl.querySelector("#bp-eff-start");
      const endEl = bodyEl.querySelector("#bp-eff-end");
      const monthlyEl = bodyEl.querySelector("#bp-monthly");
      const dailyEl = bodyEl.querySelector("#bp-daily");
      const hintEl = bodyEl.querySelector("#bp-active-days-hint");

      function calcDays() {
        const sDay = startEl?.value ? Number(startEl.value.split("-")[2] || 1) : 1;
        const eDay = endEl?.value ? Number(endEl.value.split("-")[2] || lastDay) : lastDay;
        return Math.max(1, eDay - sDay + 1);
      }

      function updateCutoffPreview({ recalcDaily = false } = {}) {
        const sVal = startEl?.value || "";
        if (endEl) {
          endEl.min = sVal || minDate;
        }
        const days = calcDays();
        const monthlyNum = parseNominal(monthlyEl?.value || "") || 0;
        const autoDaily = monthlyNum > 0 ? Math.round((monthlyNum / days) * 100) / 100 : 0;
        if (recalcDaily && dailyEl && !dailyEl.dataset.touched && autoDaily > 0) {
          dailyEl.value = formatNominalInputValue(autoDaily, { keepZero: false });
        }
        if (hintEl) {
          hintEl.textContent =
            autoDaily > 0
              ? `${days} hari aktif dari ${lastDay} hari (rata-rata ${formatRupiah(autoDaily)}/hari). Kosong = tanggal 1 sampai akhir bulan.`
              : `${days} hari aktif dari ${lastDay} hari. Kosong = tanggal 1 sampai akhir bulan.`;
        }
      }

      startEl?.addEventListener("change", () => updateCutoffPreview({ recalcDaily: true }));
      endEl?.addEventListener("change", () => updateCutoffPreview({ recalcDaily: true }));
      monthlyEl?.addEventListener("input", () => updateCutoffPreview({ recalcDaily: true }));
      dailyEl?.addEventListener("input", () => {
        dailyEl.dataset.touched = "1";
      });
      updateCutoffPreview({ recalcDaily: false });

      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-period-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        const monthlyVal = parseNominal(fd.get("monthly_budget"));
        const dailyVal = parseNominal(fd.get("default_daily_budget"));
        if (!monthlyVal || monthlyVal <= 0 || !dailyVal || dailyVal <= 0) {
          showToast("Target bulanan dan budget harian wajib lebih dari Rp0.", { type: "error" });
          return;
        }
        const maxRewRaw = String(fd.get("maximum_reward") || "").trim();
        const rollCapRaw = String(fd.get("max_daily_rollover_cap") || "").trim();
        const protRaw = String(fd.get("protected_savings_buffer") || "").trim();
        const effStartRaw = String(fd.get("effective_start_date") || "").trim();
        const effEndRaw = String(fd.get("effective_end_date") || "").trim();
        if (effStartRaw && effEndRaw && effEndRaw < effStartRaw) {
          showToast("Cutoff Akhir tidak boleh lebih awal dari Cutoff Mulai.", { type: "error" });
          return;
        }
        btn.disabled = true;
        try {
          const res = await api.saveBudgetPeriod(period.year, period.month, {
            monthly_budget: monthlyVal,
            default_daily_budget: dailyVal,
            savings_percentage: Number(fd.get("savings_percentage") || 80),
            reward_percentage: Number(fd.get("reward_percentage") || 10),
            next_month_buffer_percentage: Number(fd.get("next_month_buffer_percentage") || 10),
            maximum_reward: maxRewRaw ? (parseNominal(maxRewRaw) ?? 0) : 100000,
            rollover_release_percentage: Number(fd.get("rollover_release_percentage") || 100),
            max_daily_rollover_cap: rollCapRaw ? (parseNominal(rollCapRaw) ?? 0) : 0,
            protected_savings_buffer: protRaw ? (parseNominal(protRaw) ?? 0) : 0,
            effective_start_date: effStartRaw || null,
            update_effective_start_date: true,
            effective_end_date: effEndRaw || null,
            update_effective_end_date: true,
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
            <label for="cat-scope-select">Tipe Budget</label>
            <select id="cat-scope-select" name="budget_scope" class="select">
              <option value="daily" ${category.budget_scope !== "special" ? "selected" : ""}>Harian (memotong jatah harian Kalender)</option>
              <option value="special" ${category.budget_scope === "special" ? "selected" : ""}>Budget Khusus (di luar jatah harian Kalender)</option>
            </select>
            <div class="form-hint">Pengeluaran Budget Khusus tetap memotong saldo dompet dan dihitung pada alokasi kategorinya.</div>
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
            budget_scope: String(fd.get("budget_scope") || "daily"),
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
