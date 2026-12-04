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
    const detail = isJson && payload && payload.detail ? payload.detail : "Permintaan gagal diproses.";
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    err.payload = payload;
    throw err;
  }

  if (
    method !== "GET" &&
    !path.startsWith("/api/sync/") &&
    !path.endsWith("/parse") &&
    !path.endsWith("/preview") &&
    typeof window !== "undefined"
  ) {
    window.dispatchEvent(new CustomEvent("pfa:write-completed", { detail: { method, path } }));
  }

  return payload;
}

export const api = {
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

  getCalendar(params) {
    return request("GET", `/api/calendar${buildQuery(params)}`);
  },
  getCalendarDay(params) {
    return request("GET", `/api/calendar/day${buildQuery(params)}`);
  },

  parseQuickInput(body) {
    return request("POST", "/api/quick-input/parse", body);
  },
  commitQuickInput(body) {
    return request("POST", "/api/quick-input/commit", body);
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
