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

async function request(method, path, body = null) {
  const options = {
    method,
    headers: {},
  };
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

  /* Visual Budget Planner */
  getBudgetPlanner(params) {
    return request("GET", `/api/budget-planner${buildQuery(params)}`);
  },
  saveBudgetPlanner(year, month, body) {
    return request("PUT", `/api/budget-planner/${year}/${month}`, body);
  },

  /* Kalender */
  getCalendar(params) {
    return request("GET", `/api/calendar${buildQuery(params)}`);
  },
  getCalendarDay(params) {
    return request("GET", `/api/calendar/day${buildQuery(params)}`);
  },

  /* Catat Cepat, Scan Struk & Transaksi */
  parseQuickInput(body) {
    return request("POST", "/api/quick-input/parse", body);
  },
  commitQuickInput(body) {
    return request("POST", "/api/quick-input/commit", body);
  },
  parseReceiptScreenshot(file, referenceDate = null) {
    const fd = new FormData();
    fd.append("file", file);
    if (referenceDate) {
      fd.append("reference_date", referenceDate);
    }
    return request("POST", "/api/transactions/parse-screenshot", fd);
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
  previewCsv(formData) {
    return request("POST", "/api/transactions/csv/preview", formData);
  },
  commitCsv(body) {
    return request("POST", "/api/transactions/csv/commit", body);
  },
  csvSampleUrl(asOfDate) {
    return `/api/transactions/csv/sample${buildQuery({ as_of_date: asOfDate })}`;
  },

  /* Talangan, Reimburse & Split Bill */
  listReimbursements(params) {
    return request("GET", `/api/reimbursements${buildQuery(params)}`);
  },
  createReimbursement(body) {
    return request("POST", "/api/reimbursements", body);
  },
  updateReimbursement(id, body) {
    return request("PUT", `/api/reimbursements/${id}`, body);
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

  /* Dompet & Rekening */
  getWallets(params) {
    return request("GET", `/api/wallets${buildQuery(params)}`);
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
  deleteIncome(id) {
    return request("DELETE", `/api/wallets/incomes/${id}`);
  },
  restoreIncome(id) {
    return request("POST", `/api/wallets/incomes/${id}/restore`, {});
  },
  createTransfer(body) {
    return request("POST", "/api/wallets/transfers", body);
  },
  createReconciliation(body) {
    return request("POST", "/api/wallets/reconciliations", body);
  },

  /* Mode Kekayaan, Arus Kas, Target Finansial & Financial Checkup */
  getWealthOverview(params) {
    return request("GET", `/api/wealth/overview${buildQuery(params)}`);
  },
  createWealthAsset(body) {
    return request("POST", "/api/wealth/assets", body);
  },
  updateWealthAsset(id, body) {
    return request("PUT", `/api/wealth/assets/${id}`, body);
  },
  deleteWealthAsset(id) {
    return request("DELETE", `/api/wealth/assets/${id}`);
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
  createFinancialGoal(body) {
    return request("POST", "/api/wealth/goals", body);
  },
  updateFinancialGoal(id, body) {
    return request("PUT", `/api/wealth/goals/${id}`, body);
  },
  deleteFinancialGoal(id) {
    return request("DELETE", `/api/wealth/goals/${id}`);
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
    return request("DELETE", `/api/settings/periods/${year}/${month}`);
  },
  saveDefaults(body) {
    return request("PUT", "/api/settings/defaults", body);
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
