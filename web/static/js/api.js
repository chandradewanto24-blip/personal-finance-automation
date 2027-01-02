/* Klien HTTP REST API untuk backend FastAPI Catatan Keuangan */

function buildQuery(params = {}) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") {
      qs.set(k, String(v));
    }
  }
  const str = qs.toString();
  return str ? `?${str}` : "";
}

async function request(method, path, body = null, { signal = null } = {}) {
  const options = {
    method,
    headers: {},
  };
  if (signal) {
    options.signal = signal;
  }
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== null) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  const res = await fetch(path, options);
  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await res.json() : await res.text();

  if (!res.ok) {
    if (res.status === 401 && isJson && payload && payload.code === "PIN_REQUIRED" && typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("pfa:pin-required"));
    }
    const detail = isJson && payload && payload.detail ? payload.detail : "Permintaan gagal diproses.";
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    err.payload = payload;
    throw err;
  }

  if (
    method !== "GET" &&
    !path.startsWith("/api/sync/") &&
    !path.startsWith("/api/auth/") &&
    !path.endsWith("/parse") &&
    !path.endsWith("/parse-screenshot") &&
    !path.endsWith("/parse-receipt") &&
    !path.endsWith("/calculate") &&
    !path.endsWith("/preview") &&
    typeof window !== "undefined"
  ) {
    window.dispatchEvent(new CustomEvent("pfa:write-completed", { detail: { method, path } }));
  }

  return payload;
}

export const api = {
  /* Keamanan PIN Opsional */
  getAuthStatus() {
    return request("GET", "/api/auth/status");
  },
  unlockPin(pin) {
    return request("POST", "/api/auth/unlock", { pin });
  },
  lockPin() {
    return request("POST", "/api/auth/lock", {});
  },

  /* Metadata & Dashboard */
  getMeta(params) {
    return request("GET", `/api/meta${buildQuery(params)}`);
  },
  getDashboard(params) {
    return request("GET", `/api/dashboard${buildQuery(params)}`);
  },
  closePeriod(year, month, body) {
    return request("POST", `/api/periods/${year}/${month}/close`, body);
  },
  reopenPeriod(year, month) {
    return request("POST", `/api/periods/${year}/${month}/reopen`, {});
  },
  disbursePeriod(year, month, body) {
    return request("POST", `/api/periods/${year}/${month}/disburse`, body);
  },
  startNewPeriod(body) {
    return request("POST", "/api/periods/start-new", body);
  },

  /* Visual Budget Planner & Pos Terkunci */
  getBudgetPlanner(params) {
    return request("GET", `/api/budget-planner${buildQuery(params)}`);
  },
  saveBudgetPlanner(year, month, body) {
    return request("PUT", `/api/budget-planner/${year}/${month}`, body);
  },
  listLockedPockets(params = {}) {
    return request("GET", `/api/locked-pockets${buildQuery(params)}`);
  },
  createLockedPocket(body, params = {}) {
    return request("POST", `/api/locked-pockets${buildQuery(params)}`, body);
  },
  updateLockedPocket(id, body, params = {}) {
    return request("PUT", `/api/locked-pockets/${id}${buildQuery(params)}`, body);
  },
  useLockedPocket(id, body, params = {}) {
    return request("POST", `/api/locked-pockets/${id}/use${buildQuery(params)}`, body);
  },
  releaseLockedPocket(id, params = {}) {
    return request("POST", `/api/locked-pockets/${id}/release${buildQuery(params)}`, {});
  },
  deleteLockedPocket(id, params = {}) {
    return request("DELETE", `/api/locked-pockets/${id}${buildQuery(params)}`);
  },

  /* Kalender */
  getCalendar(params) {
    return request("GET", `/api/calendar${buildQuery(params)}`);
  },
  getCalendarDay(params) {
    return request("GET", `/api/calendar/day${buildQuery(params)}`);
  },
  saveCalendarOverrides(body) {
    return request("PUT", "/api/calendar/overrides", body);
  },
  applyCalendarPreset(body) {
    return request("POST", "/api/calendar/overrides/preset", body);
  },

  /* Catat Cepat, Scan Struk & Transaksi */
  parseQuickInput(body) {
    return request("POST", "/api/quick-input/parse", body);
  },
  commitQuickInput(body) {
    return request("POST", "/api/quick-input/commit", body);
  },
  parseReceiptScreenshot(file, referenceDate = null, { signal = null } = {}) {
    const fd = new FormData();
    fd.append("file", file);
    if (referenceDate) {
      fd.append("reference_date", referenceDate);
    }
    return request("POST", "/api/transactions/parse-screenshot", fd, { signal });
  },
  listTransactions(params) {
    return request("GET", `/api/transactions${buildQuery(params)}`);
  },
  createTransaction(body) {
    return request("POST", "/api/transactions", body);
  },
  updateTransaction(id, body) {
    return request("PUT", `/api/transactions/${id}`, body);
  },
  deleteTransaction(id) {
    return request("DELETE", `/api/transactions/${id}`);
  },
  restoreTransaction(id) {
    return request("POST", `/api/transactions/${id}/restore`, {});
  },
  markTransactionNonDaily(id) {
    return request("POST", `/api/transactions/${id}/mark-non-daily`, {});
  },
  previewCsv(formData) {
    return request("POST", "/api/transactions/csv/preview", formData);
  },
  commitCsv(body) {
    return request("POST", "/api/transactions/csv/commit", body);
  },
  csvSampleUrl(asOfDate) {
    return `/api/transactions/csv/sample${buildQuery({ as_of_date: asOfDate })}`;
  },

  /* Split Bill Ala GoPay */
  parseSplitBillReceipt(file, referenceDate = null, { signal = null } = {}) {
    const fd = new FormData();
    fd.append("file", file);
    if (referenceDate) {
      fd.append("reference_date", referenceDate);
    }
    return request("POST", "/api/split-bills/parse-receipt", fd, { signal });
  },
  calculateSplitBill(body) {
    return request("POST", "/api/split-bills/calculate", body);
  },
  listSplitBills() {
    return request("GET", "/api/split-bills");
  },
  getSplitBill(id) {
    return request("GET", `/api/split-bills/${id}`);
  },
  listSplitBillParticipants() {
    return request("GET", "/api/split-bills/participants");
  },
  createSplitBill(body) {
    return request("POST", "/api/split-bills", body);
  },
  updateSplitBill(id, body) {
    return request("PUT", `/api/split-bills/${id}`, body);
  },
  deleteSplitBill(id) {
    return request("DELETE", `/api/split-bills/${id}`);
  },

  /* Buku Utang & Piutang */
  listReimbursements(params) {
    return request("GET", `/api/reimbursements${buildQuery(params)}`);
  },
  getOrphanReimbursements(params) {
    return request("GET", `/api/reimbursements/orphans${buildQuery(params)}`);
  },
  cleanupOrphanReimbursements(body = {}) {
    return request("POST", "/api/reimbursements/cleanup-orphans", body);
  },
  createReimbursement(body) {
    return request("POST", "/api/reimbursements", body);
  },
  updateReimbursement(id, body) {
    return request("PUT", `/api/reimbursements/${id}`, body);
  },
  addReimbursementPayment(id, body) {
    return request("POST", `/api/reimbursements/${id}/payments`, body);
  },
  settleReimbursement(id, body) {
    return request("POST", `/api/reimbursements/${id}/settle`, body);
  },
  unsettleReimbursement(id) {
    return request("POST", `/api/reimbursements/${id}/unsettle`, {});
  },
  deleteReimbursement(id) {
    return request("DELETE", `/api/reimbursements/${id}`);
  },
  settlePerson(body) {
    return request("POST", "/api/reimbursements/settle-person", body);
  },
  mergePerson(body) {
    return request("POST", "/api/reimbursements/merge-person", body);
  },
  listPersonProfiles() {
    return request("GET", "/api/reimbursements/profiles");
  },
  createPersonProfile(body) {
    return request("POST", "/api/reimbursements/profiles", body);
  },
  updatePersonProfile(id, body) {
    return request("PUT", `/api/reimbursements/profiles/${id}`, body);
  },
  deletePersonProfile(id) {
    return request("DELETE", `/api/reimbursements/profiles/${id}`);
  },

  /* Dompet & Rekening */
  getWallets(params) {
    return request("GET", `/api/wallets${buildQuery(params)}`);
  },
  getAccountMutations(accountId, params = {}) {
    return request("GET", `/api/wallets/accounts/${accountId}/mutations${buildQuery(params)}`);
  },
  createAccount(body) {
    return request("POST", "/api/wallets/accounts", body);
  },
  updateAccount(id, body) {
    return request("PUT", `/api/wallets/accounts/${id}`, body);
  },
  deleteAccount(id) {
    return request("DELETE", `/api/wallets/accounts/${id}`);
  },
  createIncome(body) {
    return request("POST", "/api/wallets/incomes", body);
  },
  updateIncome(id, body) {
    return request("PUT", `/api/wallets/incomes/${id}`, body);
  },
  deleteIncome(id) {
    return request("DELETE", `/api/wallets/incomes/${id}`);
  },
  restoreIncome(id) {
    return request("POST", `/api/wallets/incomes/${id}/restore`, {});
  },
  createTransfer(body) {
    return request("POST", "/api/wallets/transfers", body);
  },
  updateTransfer(id, body) {
    return request("PUT", `/api/wallets/transfers/${id}`, body);
  },
  deleteTransfer(id) {
    return request("DELETE", `/api/wallets/transfers/${id}`);
  },
  createReconciliation(body) {
    return request("POST", "/api/wallets/reconciliations", body);
  },
  deleteReconciliation(id) {
    return request("DELETE", `/api/wallets/reconciliations/${id}`);
  },
  updateAccountAutomation(accountId, body) {
    return request("PUT", `/api/wallets/accounts/${accountId}/automation`, body);
  },
  runAccountAutomation(body = {}) {
    return request("POST", "/api/wallets/automation/run", body);
  },
  updateAutomationLog(logId, body) {
    return request("PUT", `/api/wallets/automation-logs/${logId}`, body);
  },
  deleteAutomationLog(logId) {
    return request("DELETE", `/api/wallets/automation-logs/${logId}`);
  },
  deleteReimbursementPayment(reimbId, paymentId) {
    return request("DELETE", `/api/reimbursements/${reimbId}/payments/${paymentId}`);
  },

  /* Transaksi Rutin Bulanan */
  getRecurring(params) {
    return request("GET", `/api/recurring${buildQuery(params)}`);
  },
  createRecurring(body) {
    return request("POST", "/api/recurring", body);
  },
  updateRecurring(id, body) {
    return request("PUT", `/api/recurring/${id}`, body);
  },
  deleteRecurring(id) {
    return request("DELETE", `/api/recurring/${id}`);
  },
  recordRecurring(id, body = {}) {
    return request("POST", `/api/recurring/${id}/record`, body);
  },
  skipRecurring(id, body = {}) {
    return request("POST", `/api/recurring/${id}/skip`, body);
  },

  /* Mode Kekayaan, Arus Kas, Target Finansial & Financial Checkup */
  getWealthOverview(params) {
    return request("GET", `/api/wealth/overview${buildQuery(params)}`);
  },
  listWealthCategories(params) {
    return request("GET", `/api/wealth/categories${buildQuery(params)}`);
  },
  createWealthCategory(body) {
    return request("POST", "/api/wealth/categories", body);
  },
  updateWealthCategory(id, body) {
    return request("PUT", `/api/wealth/categories/${id}`, body);
  },
  deleteWealthCategory(id) {
    return request("DELETE", `/api/wealth/categories/${id}`);
  },
  createWealthAsset(body) {
    return request("POST", "/api/wealth/assets", body);
  },
  updateWealthAsset(id, body) {
    return request("PUT", `/api/wealth/assets/${id}`, body);
  },
  topupWealthAsset(id, body) {
    return request("POST", `/api/wealth/assets/${id}/topup`, body);
  },
  withdrawWealthAsset(id, body) {
    return request("POST", `/api/wealth/assets/${id}/withdraw`, body);
  },
  revalueWealthAsset(id, body) {
    return request("POST", `/api/wealth/assets/${id}/revalue`, body);
  },
  deleteWealthAsset(id) {
    return request("DELETE", `/api/wealth/assets/${id}`);
  },
  deleteWealthAssetMovement(movementId) {
    return request("DELETE", `/api/wealth/asset-movements/${movementId}`);
  },
  createWealthLiability(body) {
    return request("POST", "/api/wealth/liabilities", body);
  },
  updateWealthLiability(id, body) {
    return request("PUT", `/api/wealth/liabilities/${id}`, body);
  },
  deleteWealthLiability(id) {
    return request("DELETE", `/api/wealth/liabilities/${id}`);
  },
  payWealthLiability(id, body) {
    return request("POST", `/api/wealth/liabilities/${id}/pay`, body);
  },
  deleteWealthLiabilityPayment(paymentId) {
    return request("DELETE", `/api/wealth/liability-payments/${paymentId}`);
  },
  createFinancialGoal(body) {
    return request("POST", "/api/wealth/goals", body);
  },
  updateFinancialGoal(id, body) {
    return request("PUT", `/api/wealth/goals/${id}`, body);
  },
  contributeFinancialGoal(id, body) {
    return request("POST", `/api/wealth/goals/${id}/contribute`, body);
  },
  deleteFinancialGoal(id) {
    return request("DELETE", `/api/wealth/goals/${id}`);
  },
  deleteGoalContribution(contributionId) {
    return request("DELETE", `/api/wealth/goal-contributions/${contributionId}`);
  },
  saveWealthSettings(body) {
    return request("PUT", "/api/wealth/settings", body);
  },
  captureNetWorthSnapshot(body = {}) {
    return request("POST", "/api/wealth/snapshots/capture", body);
  },
  saveNetWorthSnapshot(body) {
    return request("POST", "/api/wealth/snapshots", body);
  },
  deleteNetWorthSnapshot(year, month) {
    return request("DELETE", `/api/wealth/snapshots/${year}/${month}`);
  },
  saveCheckupAssumptions(body) {
    return request("PUT", "/api/wealth/checkup-assumptions", body);
  },

  /* Pengaturan & Google Sheets Sync */
  getSettings(params) {
    return request("GET", `/api/settings${buildQuery(params)}`);
  },
  saveBudgetPeriod(year, month, body) {
    return request("PUT", `/api/settings/periods/${year}/${month}`, body);
  },
  deleteBudgetPeriod(year, month) {
    return request("DELETE", `/api/settings/periods/${year}/${month}`, {});
  },
  saveDefaults(body) {
    return request("PUT", "/api/settings/defaults", body);
  },
  saveAiConfig(body) {
    return request("PUT", "/api/settings/ai-config", body);
  },
  createCategory(body) {
    return request("POST", "/api/settings/categories", body);
  },
  updateCategory(id, body) {
    return request("PUT", `/api/settings/categories/${id}`, body);
  },
  deleteCategory(id) {
    return request("DELETE", `/api/settings/categories/${id}`);
  },
  patchTransactionCategory(txId, categoryId) {
    return request("PATCH", `/api/transactions/${txId}/category`, { category_id: categoryId });
  },
  getCategoryAnalytics(params) {
    return request("GET", `/api/analytics/categories${buildQuery(params)}`);
  },
  getAllPeriodsAnalytics(params) {
    return request("GET", `/api/analytics/all-periods${buildQuery(params)}`);
  },
  dismissDataCheckHint(hintKey) {
    return request("POST", "/api/analytics/data-checks/dismiss", { hint_key: hintKey });
  },
  getCategoryDetail(categoryId, params) {
    return request("GET", `/api/categories/${categoryId}/detail${buildQuery(params)}`);
  },
  listCategoryKeywords() {
    return request("GET", "/api/settings/keywords");
  },
  saveCategoryKeyword(body) {
    return request("POST", "/api/settings/keywords", body);
  },
  deleteCategoryKeyword(id) {
    return request("DELETE", `/api/settings/keywords/${id}`);
  },
  resetZero() {
    return request("POST", "/api/settings/reset-zero", {});
  },
  loadDemo(body = {}) {
    return request("POST", "/api/settings/load-demo", body);
  },
  exportExcelUrl(params) {
    return `/api/settings/export/excel${buildQuery(params)}`;
  },
  getSyncStatus() {
    return request("GET", "/api/sync/status");
  },
  syncNow(body = { direction: "pull" }) {
    return request("POST", "/api/sync/now", body);
  },
};
