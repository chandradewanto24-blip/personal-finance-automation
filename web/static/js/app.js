/* Orkestrator SPA Catatan Keuangan: Navigasi Instan 5 Menu, State, Shortcut Keyboard & Tema */

import { api } from "./api.js";
import { closeDrawer, confirmDialog, initTheme, isDrawerOpen, showToast, toggleTheme } from "./utils.js";
import { renderCalendarView } from "./views/calendar.js";
import { renderDashboardView } from "./views/dashboard.js";
import { renderSettingsView } from "./views/settings.js";
import { renderTransactionsView } from "./views/transactions.js";
import { renderWalletsView } from "./views/wallets.js";

const MENU_TITLES = {
  dashboard: "Dashboard",
  calendar: "Kalender",
  transactions: "Transaksi",
  wallets: "Dompet",
  settings: "Pengaturan",
};

const MENU_ORDER = ["dashboard", "calendar", "transactions", "wallets", "settings"];

const state = {
  activeMenu: "dashboard",
  dashboardTab: "summary",
  txSubTab: "history",
  txFilters: { search: "", category_id: "", kind: "all", include_deleted: false },
  walletSubTab: "incomes",
  selectedCalDate: null,
  year: null,
  month: null,
  asOfDate: null,
  serverToday: null,
  meta: null,
};

let renderToken = 0;

function updateShellChrome() {
  const meta = state.meta;
  if (!meta) return;

  // Judul bar mobile & navigasi aktif
  const titleEl = document.getElementById("topbar-page-title");
  if (titleEl) titleEl.textContent = MENU_TITLES[state.activeMenu] || "Dashboard";

  document.querySelectorAll("[data-menu]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.menu === state.activeMenu);
  });

  // Dropdown periode
  const periodSelect = document.getElementById("period-select");
  if (periodSelect) {
    const currentValue = `${state.year}-${String(state.month).padStart(2, "0")}`;
    const hasCurrent = meta.periods.some((p) => p.value === currentValue);
    const options = [...meta.periods];
    if (!hasCurrent && state.year && state.month) {
      options.unshift({
        year: state.year,
        month: state.month,
        value: currentValue,
        label: `${state.month}/${state.year} (Belum Diatur)`,
      });
    }
    periodSelect.innerHTML = options
      .map((p) => `<option value="${p.value}" ${p.value === currentValue ? "selected" : ""}>${p.label}</option>`)
      .join("");
  }

  // Input tanggal simulasi
  const dateInput = document.getElementById("as-of-date-input");
  const resetTodayBtn = document.getElementById("btn-reset-today");
  if (dateInput && state.asOfDate) {
    dateInput.value = state.asOfDate;
  }
  if (resetTodayBtn) {
    resetTodayBtn.hidden = !state.serverToday || state.asOfDate === state.serverToday;
  }

  // Info penyimpanan & tombol sandbox sidebar
  const st = meta.storage;
  if (st) {
    const sbLabel = document.getElementById("sidebar-storage-label");
    const sbMode = document.getElementById("sidebar-storage-mode");
    const tbBadge = document.getElementById("topbar-storage-badge");
    const sbActions = document.getElementById("sidebar-sandbox-actions");

    if (sbLabel) sbLabel.textContent = st.badge_label;
    if (sbMode) sbMode.textContent = st.mode_label;
    if (tbBadge) tbBadge.textContent = st.badge_label;
    if (sbActions) sbActions.hidden = !st.can_reset_sandbox;
  }
}

async function renderCurrentView() {
  const myToken = ++renderToken;
  const mainEl = document.getElementById("main-content");
  if (!mainEl) return;

  updateShellChrome();

  try {
    if (state.activeMenu === "calendar") {
      await renderCalendarView(mainEl, app);
    } else if (state.activeMenu === "transactions") {
      await renderTransactionsView(mainEl, app);
    } else if (state.activeMenu === "wallets") {
      await renderWalletsView(mainEl, app);
    } else if (state.activeMenu === "settings") {
      await renderSettingsView(mainEl, app);
    } else {
      await renderDashboardView(mainEl, app);
    }
  } catch (err) {
    if (myToken !== renderToken) return;
    mainEl.innerHTML = `
      <div class="card">
        <h2>Gagal memuat tampilan</h2>
        <p class="text-secondary" style="margin:8px 0 14px;">${err.message || "Terjadi gangguan sementara."}</p>
        <button type="button" class="btn btn-primary btn-sm" id="btn-retry-view">Muat Ulang</button>
      </div>
    `;
    mainEl.querySelector("#btn-retry-view")?.addEventListener("click", () => app.refreshAll());
  }
}

const app = {
  state,

  async refreshMeta({ resetPeriodToDefault = false } = {}) {
    const meta = await api.getMeta({ as_of_date: state.asOfDate || undefined });
    state.meta = meta;
    if (!state.serverToday) state.serverToday = meta.today;
    if (!state.asOfDate) state.asOfDate = meta.today;
    if (resetPeriodToDefault || !state.year || !state.month) {
      state.year = meta.default_period.year;
      state.month = meta.default_period.month;
    }
    updateShellChrome();
    return meta;
  },

  async refreshAll({ resetPeriodToDefault = false } = {}) {
    await app.refreshMeta({ resetPeriodToDefault });
    await renderCurrentView();
  },

  async navigate(menu) {
    if (!MENU_ORDER.includes(menu)) return;
    state.activeMenu = menu;
    closeDrawer();
    await renderCurrentView();
    window.scrollTo({ top: 0, behavior: "instant" });
  },

  async focusQuickInput() {
    if (state.activeMenu === "dashboard" && state.dashboardTab === "summary") {
      document.getElementById("quick-input-box")?.focus();
      return;
    }
    if (state.activeMenu === "transactions" && state.txSubTab === "history") {
      document.getElementById("quick-input-box")?.focus();
      return;
    }
    state.dashboardTab = "summary";
    await app.navigate("dashboard");
    setTimeout(() => document.getElementById("quick-input-box")?.focus(), 40);
  },

  async handleResetZero() {
    const ok = await confirmDialog({
      title: "Reset semua angka ke 0?",
      message:
        "Seluruh akun, saldo awal, transaksi, pemasukan, transfer, dan target budget akan dikosongkan ke 0. Halaman tetap kosong walau di-refresh.",
      okLabel: "Ya, Reset ke 0",
      danger: true,
    });
    if (!ok) return;
    try {
      const res = await api.resetZero();
      state.asOfDate = state.serverToday;
      showToast(res.message, { type: "success" });
      await app.refreshAll({ resetPeriodToDefault: true });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  },

  async handleLoadDemo() {
    const ok = await confirmDialog({
      title: "Isi data contoh simulasi?",
      message:
        "Database lokal akan diisi 4 bulan data contoh lengkap (termasuk bulan berjalan) beserta akun dompet, transaksi, pemasukan, dan contoh periode tertutup.",
      okLabel: "Isi Data Contoh",
      danger: false,
    });
    if (!ok) return;
    try {
      const refDate = state.asOfDate || state.serverToday || undefined;
      const res = await api.loadDemo({ reference_date: refDate });
      showToast(res.message, { type: "success" });
      await app.refreshAll({ resetPeriodToDefault: true });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  },
};

function bindGlobalEvents() {
  // Navigasi Desktop & Mobile
  document.querySelectorAll("[data-menu]").forEach((btn) => {
    btn.addEventListener("click", () => app.navigate(btn.dataset.menu));
  });

  // Pemilih Periode
  document.getElementById("period-select")?.addEventListener("change", (ev) => {
    const [yStr, mStr] = ev.target.value.split("-");
    state.year = Number(yStr);
    state.month = Number(mStr);
    state.selectedCalDate = null;
    renderCurrentView();
  });

  // Simulasi Tanggal
  document.getElementById("as-of-date-input")?.addEventListener("change", async (ev) => {
    if (!ev.target.value) return;
    state.asOfDate = ev.target.value;
    await app.refreshAll();
  });

  document.getElementById("btn-reset-today")?.addEventListener("click", async () => {
    state.asOfDate = state.serverToday;
    await app.refreshAll();
  });

  // Theme toggle
  document.getElementById("btn-theme-toggle")?.addEventListener("click", () => {
    const next = toggleTheme();
    showToast(next === "dark" ? "Tema TradingView Gelap aktif." : "Tema Bank Indonesia Terang aktif.", {
      type: "success",
      duration: 2000,
    });
  });

  // Topbar Catat Cepat & Sidebar Sandbox
  document.getElementById("btn-topbar-quick")?.addEventListener("click", () => app.focusQuickInput());
  document.getElementById("btn-sidebar-reset-zero")?.addEventListener("click", () => app.handleResetZero());
  document.getElementById("btn-sidebar-load-demo")?.addEventListener("click", () => app.handleLoadDemo());

  // Drawer Close
  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop")?.addEventListener("click", closeDrawer);

  // Keyboard Shortcuts Desktop (/, 1-5, Esc)
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (isDrawerOpen()) {
        ev.preventDefault();
        closeDrawer();
      }
      return;
    }

    const tag = (ev.target?.tagName || "").toLowerCase();
    const isTyping = tag === "input" || tag === "textarea" || tag === "select" || ev.target?.isContentEditable;
    if (isTyping || ev.ctrlKey || ev.metaKey || ev.altKey) return;

    if (ev.key === "/") {
      ev.preventDefault();
      app.focusQuickInput();
      return;
    }

    const num = Number(ev.key);
    if (num >= 1 && num <= 5) {
      ev.preventDefault();
      app.navigate(MENU_ORDER[num - 1]);
    }
  });
}

async function bootstrap() {
  initTheme();
  bindGlobalEvents();
  try {
    await app.refreshAll({ resetPeriodToDefault: true });
  } catch (err) {
    const mainEl = document.getElementById("main-content");
    if (mainEl) {
      mainEl.innerHTML = `<div class="card"><h2>Tidak bisa terhubung ke server</h2><p class="text-muted">${err.message}</p></div>`;
    }
  }
}

bootstrap();
