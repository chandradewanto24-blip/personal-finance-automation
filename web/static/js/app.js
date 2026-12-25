/* Orkestrator SPA Catatan Keuangan: Mode Harian vs Kekayaan, PIN Lock, Navigasi & Tema */

import { api } from "./api.js";
import { openStartNewPeriodDrawer } from "./components/editors.js";
import { hidePinLockOverlay, showPinLockOverlay } from "./components/pinLock.js";
import { openQuickAddModal } from "./components/quickAddModal.js";
import {
  applyTheme,
  closeDrawer,
  confirmDialog,
  escapeHtml,
  initGlobalNominalFormatter,
  initTheme,
  isDrawerOpen,
  showToast,
  toggleTheme,
} from "./utils.js";
import { renderBudgetView } from "./views/budget.js";
import { renderDashboardView } from "./views/dashboard.js";
import { renderSettingsView } from "./views/settings.js";
import { renderTransactionsView } from "./views/transactions.js";
import { renderWalletsView } from "./views/wallets.js";
import { renderWealthView } from "./views/wealth.js";

const MENU_TITLES = {
  dashboard: "Dashboard",
  budget: "Budget",
  transactions: "Transaksi",
  wallets: "Dompet",
  settings: "Pengaturan",
};

const WEALTH_TITLES = {
  networth: "Kekayaan Bersih",
  cashflow: "Arus Kas",
  progress: "Progress Bulanan",
};

const MENU_ORDER = ["dashboard", "budget", "transactions", "wallets", "settings"];

const state = {
  appMode: "daily", // "daily" | "wealth"
  activeMenu: "dashboard",
  wealthTab: "networth", // "networth" | "cashflow" | "progress"
  dashboardTab: "summary",
  budgetSubTab: "calendar", // "calendar" | "planner"
  categorySort: "spent", // "spent" | "allocated"
  walletFilter: "all", // "all" | "liquid" | "savings"
  txSubTab: "history", // "history" | "talangan" | "split_bills"
  talanganFilter: "open",
  debtDirection: "all", // "all" | "receivable" | "payable"
  debtStatus: "open", // "open" | "partial" | "settled" | "all"
  debtViewMode: "person", // "person" | "item"
  debtSearch: "",
  debtExpandedKeys: [],
  txFilters: { search: "", category_id: "", kind: "all", include_deleted: false },
  walletSubTab: "accounts", // "accounts" | "reconcile"
  reconcileAccountId: null,
  settingsSubTab: "categories", // "categories" | "accounts" | "recurring" | "sheets_export"
  selectedCalDate: null,
  year: null,
  month: null,
  asOfDate: null,
  serverToday: null,
  meta: null,
  pinEnabled: false,
};

let renderToken = 0;
let syncPollTimer = null;
let syncHideTimer = null;
let syncPollCount = 0;
let syncUiState = "idle"; // "idle" | "syncing" | "done" | "error"

function stopSyncPolling() {
  if (syncPollTimer !== null) {
    clearTimeout(syncPollTimer);
    syncPollTimer = null;
  }
}

function updateStorageVisuals({
  configured = false,
  syncing = false,
  badgeLabel = "SQLite Lokal",
  modeLabel = "Mode Bersih (Mulai dari 0)",
  hasError = false,
  lastSyncAt = null,
  lastSyncMessage = null,
  pillPhase = null,
} = {}) {
  const sbCard = document.getElementById("sidebar-storage-card");
  const sbDot = document.getElementById("sidebar-storage-dot");
  const sbLabel = document.getElementById("sidebar-storage-label");
  const sbMode = document.getElementById("sidebar-storage-mode");
  const tbBadge = document.getElementById("topbar-storage-badge");

  const activeLabel = configured && syncing ? "Menyimpan ke Sheets..." : badgeLabel;
  const activeMode = configured && syncing ? "Mengirim perubahan di latar belakang..." : modeLabel;

  if (sbCard) sbCard.classList.toggle("is-syncing", Boolean(configured && syncing));
  if (sbDot) {
    sbDot.classList.toggle("is-syncing", Boolean(configured && syncing));
    sbDot.classList.toggle("is-error", Boolean(configured && !syncing && hasError));
  }
  if (sbLabel) sbLabel.textContent = activeLabel;
  if (sbMode) sbMode.textContent = activeMode;
  if (tbBadge) {
    tbBadge.textContent = activeLabel;
    tbBadge.classList.toggle("is-syncing", Boolean(configured && syncing));
  }

  const settingsBadge = document.getElementById("settings-storage-badge");
  const syncPill = document.getElementById("sync-connection-pill");
  const syncLastInfo = document.getElementById("sync-last-info");
  [settingsBadge, syncPill].forEach((el) => {
    if (!el || !configured) return;
    el.textContent = activeLabel;
    el.classList.remove("badge-green", "badge-yellow", "badge-teal", "is-syncing");
    if (syncing) {
      el.classList.add("is-syncing");
    } else if (hasError) {
      el.classList.add("badge-yellow");
    } else {
      el.classList.add("badge-green");
    }
  });
  if (syncLastInfo && configured && !syncing && lastSyncAt) {
    syncLastInfo.innerHTML = `Sinkron terakhir: <strong>${escapeHtml(lastSyncAt)}</strong>${lastSyncMessage ? ` (${escapeHtml(lastSyncMessage)})` : ""}`;
  }

  const pillEl = document.getElementById("sync-indicator-pill");
  const pillText = document.getElementById("sync-indicator-text");
  if (!pillEl || !pillText) return;

  if (!configured) {
    clearTimeout(syncHideTimer);
    pillEl.hidden = true;
    return;
  }

  if (syncing) {
    clearTimeout(syncHideTimer);
    pillEl.className = "sync-indicator-pill is-syncing";
    pillText.textContent = "Menyimpan ke Sheets...";
    pillEl.hidden = false;
  } else if (pillPhase === "done") {
    clearTimeout(syncHideTimer);
    pillEl.className = "sync-indicator-pill is-done";
    pillText.textContent = "Google Sheets Terhubung";
    pillEl.hidden = false;
    syncHideTimer = setTimeout(() => {
      pillEl.hidden = true;
      syncUiState = "idle";
    }, 1800);
  } else if (pillPhase === "error") {
    clearTimeout(syncHideTimer);
    pillEl.className = "sync-indicator-pill is-error";
    pillText.textContent = "Sinkron ke Sheets tertunda";
    pillEl.hidden = false;
    syncHideTimer = setTimeout(() => {
      pillEl.hidden = true;
      syncUiState = "idle";
    }, 3200);
  }
}

function startSyncStatusWatcher() {
  const st = state.meta?.storage;
  if (!st || !st.sheets_configured) return;

  syncUiState = "syncing";
  syncPollCount = 0;
  st.sheets_syncing = true;

  updateStorageVisuals({
    configured: true,
    syncing: true,
    badgeLabel: "Menyimpan ke Sheets...",
    modeLabel: st.mode_label,
  });

  stopSyncPolling();

  const poll = async () => {
    syncPollCount += 1;
    try {
      const status = await api.getSyncStatus();
      if (!status.configured) {
        stopSyncPolling();
        syncUiState = "idle";
        updateStorageVisuals({ configured: false });
        return;
      }

      if (status.syncing && syncPollCount < 45) {
        syncPollTimer = setTimeout(poll, 550);
        return;
      }

      stopSyncPolling();
      const hasError = status.last_sync_status === "error";
      const resolvedMode =
        st.sandbox_mode === "clean"
          ? "Google Sheets (Mode Bersih)"
          : "Google Sheets (Sinkron 2 Arah)";

      st.sheets_syncing = false;
      st.sheets_connected = Boolean(status.connected);
      st.badge_label = status.badge_label || "Google Sheets Terhubung";
      st.mode_label = resolvedMode;
      syncUiState = hasError ? "error" : "done";

      updateStorageVisuals({
        configured: true,
        syncing: false,
        badgeLabel: st.badge_label,
        modeLabel: resolvedMode,
        hasError,
        lastSyncAt: status.last_sync_at,
        lastSyncMessage: status.last_sync_message,
        pillPhase: hasError ? "error" : "done",
      });
    } catch (_err) {
      if (syncPollCount < 10) {
        syncPollTimer = setTimeout(poll, 1000);
      } else {
        stopSyncPolling();
        syncUiState = "idle";
      }
    }
  };

  syncPollTimer = setTimeout(poll, 600);
}

function updateShellChrome() {
  const meta = state.meta;
  const isWealth = state.appMode === "wealth";

  // Judul bar mobile & subjudul sidebar
  const titleEl = document.getElementById("topbar-page-title");
  if (titleEl) {
    titleEl.textContent = isWealth
      ? WEALTH_TITLES[state.wealthTab] || "Kekayaan"
      : MENU_TITLES[state.activeMenu] || "Dashboard";
  }
  const subEl = document.getElementById("sidebar-mode-sub");
  if (subEl) {
    subEl.textContent = isWealth ? "Kekayaan Bersih" : "Kontrol Budget Harian";
  }

  // Mode Switcher active state
  document.querySelectorAll("[data-app-mode]").forEach((btn) => {
    if (btn.classList.contains("mode-btn")) {
      btn.classList.toggle("is-active", btn.dataset.appMode === state.appMode);
    }
  });

  // Tampilkan nav sesuai Mode Harian vs Kekayaan
  const desktopDaily = document.getElementById("desktop-nav");
  const desktopWealth = document.getElementById("desktop-nav-wealth");
  const mobileDaily = document.getElementById("mobile-nav");
  const mobileWealth = document.getElementById("mobile-nav-wealth");
  if (desktopDaily) desktopDaily.hidden = isWealth;
  if (desktopWealth) desktopWealth.hidden = !isWealth;
  if (mobileDaily) mobileDaily.hidden = isWealth;
  if (mobileWealth) mobileWealth.hidden = !isWealth;

  document.querySelectorAll("[data-menu]").forEach((btn) => {
    btn.classList.toggle("is-active", !isWealth && btn.dataset.menu === state.activeMenu);
  });
  document.querySelectorAll("[data-wealth-tab]").forEach((btn) => {
    btn.classList.toggle("is-active", isWealth && btn.dataset.wealthTab === state.wealthTab);
  });

  // Tombol kunci PIN di topbar
  const lockBtn = document.getElementById("btn-lock-app");
  if (lockBtn) lockBtn.hidden = !state.pinEnabled;

  if (!meta) return;

  // Badge Talangan Belum Lunas pada menu Transaksi
  const openReimb = Number(meta.open_reimbursements_count || 0);
  const deskBadge = document.getElementById("nav-tx-badge");
  const mobBadge = document.getElementById("mnav-tx-badge");
  if (deskBadge) {
    deskBadge.hidden = openReimb <= 0;
    deskBadge.textContent = String(openReimb);
  }
  if (mobBadge) {
    mobBadge.hidden = openReimb <= 0;
    mobBadge.textContent = String(openReimb);
  }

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
      .map((p) => `<option value="${escapeHtml(p.value)}" ${p.value === currentValue ? "selected" : ""}>${escapeHtml(p.label)}</option>`)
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

  // Info penyimpanan
  const st = meta.storage;
  if (st) {
    const isSyncingNow = Boolean(st.sheets_configured && (st.sheets_syncing || syncUiState === "syncing"));

    updateStorageVisuals({
      configured: Boolean(st.sheets_configured),
      syncing: isSyncingNow,
      badgeLabel: st.badge_label,
      modeLabel: st.mode_label,
      hasError: Boolean(st.sheets_configured && !st.sheets_connected),
    });

    if (st.sheets_configured && st.sheets_syncing && syncPollTimer === null) {
      startSyncStatusWatcher();
    }
  }
}

async function renderCurrentView() {
  const myToken = ++renderToken;
  const mainEl = document.getElementById("main-content");
  if (!mainEl) return;

  updateShellChrome();

  try {
    if (state.appMode === "wealth") {
      await renderWealthView(mainEl, app);
    } else if (state.activeMenu === "budget" || state.activeMenu === "calendar") {
      state.activeMenu = "budget";
      await renderBudgetView(mainEl, app);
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
    if (err.status === 401 && err.payload?.code === "PIN_REQUIRED") return;
    mainEl.innerHTML = `
      <div class="card">
        <h2>Gagal memuat tampilan</h2>
        <p class="text-secondary" style="margin:8px 0 14px;">${escapeHtml(err.message || "Terjadi gangguan sementara.")}</p>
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
    state.pinEnabled = Boolean(meta.pin_enabled);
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

  async setAppMode(mode, targetMenu = null) {
    state.appMode = mode === "wealth" ? "wealth" : "daily";
    const resolvedMenu = targetMenu === "calendar" ? "budget" : targetMenu;
    if (state.appMode === "daily" && resolvedMenu && MENU_ORDER.includes(resolvedMenu)) {
      state.activeMenu = resolvedMenu;
    }
    closeDrawer();
    await renderCurrentView();
    window.scrollTo({ top: 0, behavior: "instant" });
  },

  async setWealthTab(tab) {
    const nextTab = ["networth", "cashflow", "progress"].includes(tab) ? tab : "networth";
    state.appMode = "wealth";
    state.wealthTab = nextTab;
    closeDrawer();
    await renderCurrentView();
    window.scrollTo({ top: 0, behavior: "instant" });
  },

  async navigate(menu, options = {}) {
    let targetMenu = menu === "calendar" ? "budget" : menu;
    if (!MENU_ORDER.includes(targetMenu)) return;
    if (menu === "calendar" && !options.budgetSubTab) {
      state.budgetSubTab = "calendar";
    }
    state.appMode = "daily";
    state.activeMenu = targetMenu;
    if (options.dashboardTab) state.dashboardTab = options.dashboardTab;
    if (options.budgetSubTab) {
      state.budgetSubTab = options.budgetSubTab === "pockets" ? "planner" : options.budgetSubTab;
    }
    if (options.txSubTab) {
      if (options.txSubTab === "recurring") {
        state.activeMenu = "settings";
        state.settingsSubTab = "recurring";
      } else {
        state.txSubTab = options.txSubTab;
      }
    }
    if (options.txKind !== undefined) {
      state.txFilters = {
        ...state.txFilters,
        kind: options.txKind,
        category_id: "",
        search: "",
      };
    }
    if (options.txFilters && typeof options.txFilters === "object") {
      state.txFilters = { ...state.txFilters, ...options.txFilters };
    }
    if (options.settingsSubTab) state.settingsSubTab = options.settingsSubTab;
    if (options.reconcileAccountId !== undefined) state.reconcileAccountId = options.reconcileAccountId;
    const targetWalletSubtab = options.walletSubTab || (targetMenu === "wallets" ? options.subtab : null);
    if (targetWalletSubtab) {
      if (targetWalletSubtab === "pockets") {
        state.activeMenu = "budget";
        state.budgetSubTab = "planner";
      } else if (targetWalletSubtab === "debts") {
        state.activeMenu = "transactions";
        state.txSubTab = "talangan";
      } else if (targetWalletSubtab === "split_bills") {
        state.activeMenu = "transactions";
        state.txSubTab = "split_bills";
      } else {
        state.walletSubTab = targetWalletSubtab;
      }
    }
    if (options.walletFilter) {
      state.walletFilter = options.walletFilter === "reward" ? "all" : options.walletFilter;
    }
    if (options.debtDirection) state.debtDirection = options.debtDirection;
    if (options.debtStatus) state.debtStatus = options.debtStatus;
    if (options.debtViewMode) state.debtViewMode = options.debtViewMode;
    closeDrawer();
    await renderCurrentView();
    window.scrollTo({ top: 0, behavior: "instant" });
  },

  setTheme(theme) {
    applyTheme(theme);
    showToast(theme === "dark" ? "Tema Gelap aktif." : "Tema Terang aktif.", {
      type: "success",
      duration: 2000,
    });
  },

  openStartNewPeriod() {
    openStartNewPeriodDrawer({
      app,
      onCreated: async (res) => {
        state.year = res.year;
        state.month = res.month;
        state.selectedCalDate = null;
        await app.refreshAll({ resetPeriodToDefault: false });
      },
    });
  },

  openQuickAdd(options = {}) {
    openQuickAddModal(app, options);
  },

  async focusQuickInput() {
    app.openQuickAdd();
  },

  async handleLockNow() {
    try {
      await api.lockPin();
      closeDrawer();
      showPinLockOverlay({
        onUnlocked: async () => {
          await app.refreshAll({ resetPeriodToDefault: !state.meta });
        },
      });
    } catch (err) {
      showToast(err.message, { type: "error" });
    }
  },

  async handleResetZero() {
    const ok = await confirmDialog({
      title: "Reset semua angka ke 0?",
      message:
        "Seluruh akun, saldo awal, transaksi, utang & piutang, aset kekayaan, target finansial, dan target budget akan dikosongkan ke 0. Halaman tetap kosong walau di-refresh.",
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
        "Database lokal akan diisi 4 bulan data contoh lengkap (budget, alokasi kategori, utang & piutang, dompet, aset kekayaan, utang, target finansial, dan snapshot Net Worth).",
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
  // Mode Switcher Desktop & Mobile
  document.querySelectorAll("[data-app-mode]").forEach((btn) => {
    btn.addEventListener("click", () => app.setAppMode(btn.dataset.appMode));
  });

  // Navigasi Mode Harian Desktop & Mobile
  document.querySelectorAll("[data-menu]").forEach((btn) => {
    btn.addEventListener("click", () => app.navigate(btn.dataset.menu));
  });

  // Navigasi Mode Kekayaan Desktop & Mobile
  document.querySelectorAll("[data-wealth-tab]").forEach((btn) => {
    btn.addEventListener("click", () => app.setWealthTab(btn.dataset.wealthTab));
  });

  // Pemilih Periode
  document.getElementById("period-select")?.addEventListener("change", (ev) => {
    const [yStr, mStr] = ev.target.value.split("-");
    state.year = Number(yStr);
    state.month = Number(mStr);
    state.selectedCalDate = null;
    renderCurrentView();
  });

  document.getElementById("btn-start-new-period")?.addEventListener("click", () => {
    app.openStartNewPeriod();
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
    showToast(next === "dark" ? "Tema Gelap aktif." : "Tema Terang aktif.", {
      type: "success",
      duration: 2000,
    });
  });

  // Topbar Catat Cepat (Desktop & Mobile) & Kunci PIN
  document.getElementById("btn-topbar-quick")?.addEventListener("click", () => app.openQuickAdd());
  document.getElementById("btn-mobile-quick")?.addEventListener("click", () => app.openQuickAdd());
  document.getElementById("btn-lock-app")?.addEventListener("click", () => app.handleLockNow());
  document.getElementById("sidebar-storage-card")?.addEventListener("click", () => {
    app.navigate("settings", { settingsSubTab: "sheets_export" });
  });

  // Drawer Close
  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop")?.addEventListener("click", closeDrawer);

  // Pantau status kirim Google Sheets di latar belakang setiap ada aksi tulis
  window.addEventListener("pfa:write-completed", () => {
    startSyncStatusWatcher();
  });

  // Tangani 401 PIN_REQUIRED dari API
  window.addEventListener("pfa:pin-required", () => {
    state.pinEnabled = true;
    showPinLockOverlay({
      onUnlocked: async () => {
        await app.refreshAll({ resetPeriodToDefault: !state.meta });
      },
    });
  });

  // Keyboard Shortcuts Desktop (/, 1-5, Esc)
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (isDrawerOpen()) {
        ev.preventDefault();
        closeDrawer();
      }
      return;
    }

    const pinOverlay = document.getElementById("pin-lock-overlay");
    if (pinOverlay && !pinOverlay.hidden) return;

    const tag = (ev.target?.tagName || "").toLowerCase();
    const isTyping = tag === "input" || tag === "textarea" || tag === "select" || ev.target?.isContentEditable;
    if (isTyping || ev.ctrlKey || ev.metaKey || ev.altKey) return;

    if (ev.key === "/") {
      ev.preventDefault();
      app.openQuickAdd();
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
  initGlobalNominalFormatter();
  bindGlobalEvents();
  try {
    const authStatus = await api.getAuthStatus();
    state.pinEnabled = Boolean(authStatus.pin_enabled);
    updateShellChrome();

    if (authStatus.pin_enabled && !authStatus.unlocked) {
      showPinLockOverlay({
        onUnlocked: async () => {
          await app.refreshAll({ resetPeriodToDefault: true });
        },
      });
      return;
    }

    hidePinLockOverlay();
    await app.refreshAll({ resetPeriodToDefault: true });
  } catch (err) {
    const mainEl = document.getElementById("main-content");
    if (mainEl) {
      mainEl.innerHTML = `<div class="card"><h2>Tidak bisa terhubung ke server</h2><p class="text-muted">${escapeHtml(err.message)}</p></div>`;
    }
  }
}

bootstrap();
