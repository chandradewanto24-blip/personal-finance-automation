/* Panel Samping Geser / Bottom Sheet untuk Edit Instan (Transaksi, Akun, Budget, Kategori) */

import { api } from "../api.js";
import {
  applyPrivacyMask,
  closeDrawer,
  escapeHtml,
  formatNominalInputValue,
  formatRupiah,
  isPrivacyMode,
  openDrawer,
  parseNominal,
  showToast,
} from "../utils.js";

const INDO_MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];

function parseIsoToUtcDate(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(String(iso))) return null;
  const dt = new Date(`${iso}T12:00:00Z`);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

function formatUtcDateIso(dt) {
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function addDaysIso(iso, deltaDays) {
  const dt = parseIsoToUtcDate(iso);
  if (!dt) return "";
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return formatUtcDateIso(dt);
}

function computeDefaultCycleEndIso(startIso) {
  const dt = parseIsoToUtcDate(startIso);
  if (!dt) return "";
  const y = dt.getUTCFullYear();
  const m = dt.getUTCMonth(); // 0..11
  const d = dt.getUTCDate();
  if (d === 1) {
    const lastDay = new Date(Date.UTC(y, m + 1, 0, 12, 0, 0));
    return formatUtcDateIso(lastDay);
  }
  const nextMonthLast = new Date(Date.UTC(y, m + 2, 0, 12, 0, 0)).getUTCDate();
  const targetYear = m === 11 ? y + 1 : y;
  const targetMonth = (m + 1) % 12;
  const sameDayNext = new Date(Date.UTC(targetYear, targetMonth, Math.min(d, nextMonthLast), 12, 0, 0));
  sameDayNext.setUTCDate(sameDayNext.getUTCDate() - 1);
  return sameDayNext < dt ? startIso : formatUtcDateIso(sameDayNext);
}

function diffDaysInclusive(startIso, endIso) {
  const s = parseIsoToUtcDate(startIso);
  const e = parseIsoToUtcDate(endIso);
  if (!s || !e || e < s) return 1;
  return Math.max(1, Math.floor((e.getTime() - s.getTime()) / 86400000) + 1);
}

function formatShortIndoRange(startIso, endIso) {
  const s = parseIsoToUtcDate(startIso);
  const e = parseIsoToUtcDate(endIso);
  if (!s || !e) return "";
  const sd = s.getUTCDate();
  const sm = INDO_MONTHS_SHORT[s.getUTCMonth()];
  const sy = s.getUTCFullYear();
  const ed = e.getUTCDate();
  const em = INDO_MONTHS_SHORT[e.getUTCMonth()];
  const ey = e.getUTCFullYear();
  if (startIso === endIso) return `${sd} ${sm} ${sy}`;
  if (sy !== ey) return `${sd} ${sm} ${sy} - ${ed} ${em} ${ey}`;
  return `${sd} ${sm} - ${ed} ${em} ${ey}`;
}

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
              <span>Jangan potong jatah hari ini</span>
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
      if (isPrivacyMode()) {
        applyPrivacyMask(bodyEl);
      }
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
        const selectedCatId = fd.get("category_id") ? Number(fd.get("category_id")) : null;
        const selectedCat = categories.find((c) => Number(c.id) === selectedCatId);
        const isRewardChecked = fd.get("is_reward") === "on";
        const shouldClearLockedPocket =
          txPocketId !== null && selectedCat?.budget_scope !== "special" && !isRewardChecked;
        btn.disabled = true;
        try {
          const res = await api.updateTransaction(tx.id, {
            transaction_date: String(fd.get("transaction_date") || ""),
            amount: parsedAmount,
            category_id: selectedCatId,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            locked_pocket_id: shouldClearLockedPocket ? null : txPocketId,
            clear_locked_pocket: shouldClearLockedPocket,
            description: String(fd.get("description") || ""),
            is_reward: isRewardChecked,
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
    subtitle: "Menentukan jatah harian, rentang periode bebas tanggal, sisa hari sebelumnya, dan pembagian sisa akhir periode.",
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
            <label for="bp-eff-start">Mulai Periode (Opsional)</label>
            <input id="bp-eff-start" name="effective_start_date" type="date" class="input" value="${escapeHtml(period.effective_start_date || "")}" />
          </div>
          <div class="field">
            <label for="bp-eff-end">Akhir Periode (Opsional)</label>
            <input id="bp-eff-end" name="effective_end_date" type="date" class="input" ${period.effective_start_date ? `min="${escapeHtml(period.effective_start_date)}"` : ""} value="${escapeHtml(period.effective_end_date || "")}" />
          </div>
          <div class="field field-full" style="margin-top:-6px;">
            <div class="form-hint" id="bp-active-days-hint">Rentang tanggal bebas lintas bulan (1 sampai 62 hari) dan tidak boleh bertumpuk dengan periode lain.</div>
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
            <label for="bp-roll-pct">Porsi Sisa Kemarin Dibawa (%)</label>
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
        const sIso = startEl?.value || minDate;
        const eIso = endEl?.value || maxDate;
        return diffDaysInclusive(sIso, eIso);
      }

      function updateRangePreview({ recalcDaily = false } = {}) {
        const sVal = startEl?.value || "";
        if (endEl) {
          if (sVal) endEl.min = sVal;
          else endEl.removeAttribute("min");
        }
        const days = calcDays();
        const monthlyNum = parseNominal(monthlyEl?.value || "") || 0;
        const autoDaily = monthlyNum > 0 ? Math.round((monthlyNum / days) * 100) / 100 : 0;
        if (recalcDaily && dailyEl && !dailyEl.dataset.touched && autoDaily > 0) {
          dailyEl.value = formatNominalInputValue(autoDaily, { keepZero: false });
        }
        if (hintEl) {
          const rangeText = formatShortIndoRange(startEl?.value || minDate, endEl?.value || maxDate);
          hintEl.textContent =
            autoDaily > 0
              ? `${days} hari aktif (${rangeText}, rata-rata ${formatRupiah(autoDaily)}/hari). Kosong = tanggal 1 sampai akhir bulan; bebas lintas bulan.`
              : `${days} hari aktif (${rangeText}). Kosong = tanggal 1 sampai akhir bulan; bebas lintas bulan.`;
        }
        if (isPrivacyMode()) {
          applyPrivacyMask(bodyEl);
        }
      }

      startEl?.addEventListener("change", () => updateRangePreview({ recalcDaily: true }));
      endEl?.addEventListener("change", () => updateRangePreview({ recalcDaily: true }));
      monthlyEl?.addEventListener("input", () => updateRangePreview({ recalcDaily: true }));
      dailyEl?.addEventListener("input", () => {
        dailyEl.dataset.touched = "1";
      });
      updateRangePreview({ recalcDaily: false });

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
          showToast("Akhir Periode tidak boleh lebih awal dari Mulai Periode.", { type: "error" });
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

export function openStartNewPeriodDrawer({ app, onCreated } = {}) {
  const periods = (app?.state?.meta?.periods || []).filter((p) => p.exists && p.end_date);
  periods.sort((a, b) => String(a.end_date).localeCompare(String(b.end_date)));
  const latestSaved = periods.length ? periods[periods.length - 1] : null;
  const fallbackToday = app?.state?.asOfDate || app?.state?.meta?.today || formatUtcDateIso(new Date());
  const defaultStart = latestSaved?.end_date ? addDaysIso(latestSaved.end_date, 1) : fallbackToday;
  const defaultEnd = computeDefaultCycleEndIso(defaultStart);
  const defaultBudget = latestSaved && Number(latestSaved.monthly_budget || 0) > 0
    ? Number(latestSaved.monthly_budget)
    : null;

  openDrawer({
    title: "Mulai Periode Baru",
    subtitle: "Sambung periode bebas tanggal atau lintas bulan tanpa celah.",
    html: `
      <div class="live-free-banner" id="snp-preview" style="margin-bottom:14px;">
        <div>
          <div class="live-free-label">Ringkasan Periode Baru</div>
          <div class="live-free-value" id="snp-preview-range">-</div>
        </div>
        <div class="live-free-hint num" id="snp-preview-meta">-</div>
      </div>

      <div id="snp-trim-note" class="callout callout-warn" style="margin-bottom:12px;" hidden></div>

      <form id="drawer-start-new-period-form">
        <div class="form-grid">
          <div class="field">
            <label for="snp-start">Tanggal Mulai</label>
            <input id="snp-start" name="start_date" type="date" class="input" value="${escapeHtml(defaultStart)}" required />
          </div>
          <div class="field">
            <label for="snp-end">Tanggal Selesai (Perkiraan)</label>
            <input id="snp-end" name="end_date" type="date" class="input" min="${escapeHtml(defaultStart)}" value="${escapeHtml(defaultEnd)}" />
            <div class="form-hint">Bisa digeser kapan saja (1 sampai 62 hari).</div>
          </div>
          <div class="field field-full">
            <label for="snp-budget">Budget Harian Periode Ini (Rp)</label>
            <input id="snp-budget" name="monthly_budget" type="text" class="input num" inputmode="decimal" data-nominal value="${defaultBudget ? escapeHtml(formatNominalInputValue(defaultBudget, { keepZero: false })) : ""}" placeholder="Contoh: 3.000.000" ${defaultBudget ? "" : "required"} />
            <div class="form-hint">${defaultBudget ? "Otomatis terisi dari periode sebelumnya. Bisa diubah sesuai kebutuhan." : "Total budget operasional untuk periode baru ini."}</div>
          </div>
          <div class="field field-full">
            <label class="checkbox-row" for="snp-copy-plan" style="display:flex;align-items:center;gap:8px;cursor:pointer;">
              <input id="snp-copy-plan" name="copy_previous_plan" type="checkbox" checked />
              <span>Salin pembagian kategori dari periode sebelumnya</span>
            </label>
          </div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-subtle" data-action="cancel">Batal</button>
          <button type="submit" class="btn btn-primary">Mulai Periode Baru</button>
        </div>
      </form>
    `,
    onMount(bodyEl) {
      const startEl = bodyEl.querySelector("#snp-start");
      const endEl = bodyEl.querySelector("#snp-end");
      const budgetEl = bodyEl.querySelector("#snp-budget");
      const copyEl = bodyEl.querySelector("#snp-copy-plan");
      const previewRange = bodyEl.querySelector("#snp-preview-range");
      const previewMeta = bodyEl.querySelector("#snp-preview-meta");
      const trimNote = bodyEl.querySelector("#snp-trim-note");

      let endTouched = false;

      function updatePreview() {
        const sVal = startEl?.value || "";
        if (!endTouched && sVal && endEl) {
          endEl.value = computeDefaultCycleEndIso(sVal);
        }
        if (endEl) {
          if (sVal) endEl.min = sVal;
          else endEl.removeAttribute("min");
        }
        const eVal = endEl?.value || (sVal ? computeDefaultCycleEndIso(sVal) : "");
        if (!sVal || !eVal) return;

        const days = eVal < sVal ? 0 : diffDaysInclusive(sVal, eVal);
        const budgetVal = parseNominal(budgetEl?.value || "") || 0;
        const perDay = days > 0 && budgetVal > 0 ? Math.round((budgetVal / days) * 100) / 100 : 0;
        if (previewRange) {
          previewRange.textContent = days > 0 ? formatShortIndoRange(sVal, eVal) : "Rentang tidak valid";
        }
        if (previewMeta) {
          previewMeta.textContent =
            days > 0
              ? perDay > 0
                ? `${days} hari aktif | ${formatRupiah(perDay)}/hari`
                : `${days} hari aktif`
              : "Tanggal selesai harus sesudah tanggal mulai";
        }
        if (trimNote) {
          if (latestSaved?.end_date && latestSaved?.start_date && sVal > latestSaved.start_date && sVal <= latestSaved.end_date) {
            const newPrevEnd = addDaysIso(sVal, -1);
            trimNote.hidden = false;
            trimNote.textContent = `Periode sebelumnya (${latestSaved.range_label || latestSaved.month_label}) akan otomatis berakhir pada ${formatShortIndoRange(newPrevEnd, newPrevEnd)} agar tidak tumpang tindih.`;
          } else {
            trimNote.hidden = true;
            trimNote.textContent = "";
          }
        }
        if (isPrivacyMode()) {
          applyPrivacyMask(bodyEl);
        }
      }

      startEl?.addEventListener("change", updatePreview);
      endEl?.addEventListener("change", () => {
        endTouched = true;
        updatePreview();
      });
      budgetEl?.addEventListener("input", updatePreview);
      updatePreview();

      bodyEl.querySelector('[data-action="cancel"]').addEventListener("click", closeDrawer);
      bodyEl.querySelector("#drawer-start-new-period-form").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const sVal = String(startEl?.value || "").trim();
        const eVal = String(endEl?.value || "").trim();
        const bRaw = String(budgetEl?.value || "").trim();
        const bVal = bRaw ? parseNominal(bRaw) : null;
        if (!sVal) {
          showToast("Tanggal mulai periode wajib diisi.", { type: "error" });
          return;
        }
        const effectiveEnd = eVal || computeDefaultCycleEndIso(sVal);
        if (effectiveEnd < sVal) {
          showToast("Tanggal selesai tidak boleh lebih awal dari tanggal mulai.", { type: "error" });
          return;
        }
        const days = diffDaysInclusive(sVal, effectiveEnd);
        if (days < 1 || days > 62) {
          showToast(`Durasi periode harus antara 1 sampai 62 hari (saat ini ${days} hari).`, { type: "error" });
          return;
        }
        if (bVal !== null && bVal <= 0) {
          showToast("Budget harian periode wajib lebih dari Rp0.", { type: "error" });
          return;
        }
        if (!defaultBudget && (!bVal || bVal <= 0)) {
          showToast("Isi Budget Harian Periode Ini terlebih dahulu.", { type: "error" });
          return;
        }
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.startNewPeriod({
            start_date: sVal,
            end_date: eVal || null,
            monthly_budget: bVal,
            copy_previous_plan: Boolean(copyEl?.checked),
          });
          showToast(res.message || "Periode baru berhasil dibuat.", { type: "success" });
          closeDrawer();
          if (typeof onCreated === "function") await onCreated(res);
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
              <option value="special" ${category.budget_scope === "special" ? "selected" : ""}>Non-Harian (tidak memotong jatah harian Kalender)</option>
            </select>
            <div class="form-hint">Pengeluaran Non-Harian tetap memotong saldo dompet dan dicatat di rencana kategorinya.</div>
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
