/* Utilitas UI: Escape HTML, Format Rupiah, Tema, Toast + Undo, Drawer & Dialog Konfirmasi */

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatRupiah(amount) {
  const num = Number(amount) || 0;
  const abs = Math.abs(Math.round(num));
  const formatted = abs.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return num < 0 ? `-Rp${formatted}` : `Rp${formatted}`;
}

export function formatSignedRupiah(amount) {
  const num = Number(amount) || 0;
  if (num > 0) return `+${formatRupiah(num)}`;
  return formatRupiah(num);
}

export function formatCompactAxis(amount) {
  const abs = Math.abs(Number(amount) || 0);
  const sign = amount < 0 ? "-" : "";
  if (abs >= 1_000_000) {
    const jt = (abs / 1_000_000).toFixed(abs % 1_000_000 === 0 ? 0 : 1).replace(".", ",");
    return `${sign}${jt}jt`;
  }
  if (abs >= 1_000) {
    return `${sign}${Math.round(abs / 1_000)}rb`;
  }
  return `${sign}${abs}`;
}

export function debounce(fn, waitMs = 220) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), waitMs);
  };
}

export function badgeClass(tone) {
  const map = {
    green: "badge-green",
    teal: "badge-teal",
    yellow: "badge-yellow",
    amber: "badge-amber",
    red: "badge-red",
    neutral: "badge-neutral",
  };
  return `badge ${map[tone] || "badge-neutral"}`;
}

/* Tema BI Light (Default) <-> TradingView Dark */
const THEME_KEY = "pfa_theme";

export function initTheme() {
  const saved = localStorage.getItem(THEME_KEY);
  const theme = saved === "dark" ? "dark" : "light";
  applyTheme(theme);
  return theme;
}

export function applyTheme(theme) {
  const normalized = theme === "dark" ? "dark" : "light";
  const root = document.documentElement;
  root.classList.add("theme-switching");
  root.setAttribute("data-theme", normalized);
  void root.offsetHeight;
  requestAnimationFrame(() => root.classList.remove("theme-switching"));
  localStorage.setItem(THEME_KEY, normalized);
  const icon = document.getElementById("theme-icon");
  const label = document.getElementById("theme-label");
  if (icon) icon.textContent = normalized === "dark" ? "☀️" : "🌙";
  if (label) label.textContent = normalized === "dark" ? "Terang" : "Gelap";
}

export function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "light";
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  return next;
}

/* Toast Notification + Undo */
export function showToast(message, { type = "success", actionLabel = null, onAction = null, duration = 3600 } = {}) {
  const container = document.getElementById("toast-container");
  if (!container) return;

  while (container.children.length >= 2) {
    container.firstElementChild.remove();
  }

  const toast = document.createElement("div");
  toast.className = `toast is-${type}`;
  toast.innerHTML = `<span>${escapeHtml(message)}</span>`;

  if (actionLabel && typeof onAction === "function") {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "toast-action";
    btn.textContent = actionLabel;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      toast.remove();
      await onAction();
    });
    toast.appendChild(btn);
  }

  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, duration);
}

/* Slide-Over Panel (Desktop) / Bottom Sheet (Mobile) */
let drawerOnClose = null;
let drawerCloseTimer = null;

export function openDrawer({ title, subtitle = "", html = "", onMount = null, onClose = null }) {
  const backdrop = document.getElementById("drawer-backdrop");
  const panel = document.getElementById("drawer-panel");
  const titleEl = document.getElementById("drawer-title");
  const subEl = document.getElementById("drawer-subtitle");
  const bodyEl = document.getElementById("drawer-body");

  if (!backdrop || !panel || !bodyEl) return;

  if (drawerCloseTimer) {
    clearTimeout(drawerCloseTimer);
    drawerCloseTimer = null;
  }

  titleEl.textContent = title || "Detail";
  subEl.textContent = subtitle || "";
  subEl.hidden = !subtitle;
  bodyEl.innerHTML = html;
  drawerOnClose = onClose;

  backdrop.hidden = false;
  panel.hidden = false;
  requestAnimationFrame(() => {
    backdrop.classList.add("is-open");
    panel.classList.add("is-open");
  });

  if (typeof onMount === "function") {
    onMount(bodyEl);
  }
}

export function closeDrawer() {
  const backdrop = document.getElementById("drawer-backdrop");
  const panel = document.getElementById("drawer-panel");
  if (!backdrop || !panel || panel.hidden) return;

  backdrop.classList.remove("is-open");
  panel.classList.remove("is-open");

  if (drawerCloseTimer) {
    clearTimeout(drawerCloseTimer);
  }
  drawerCloseTimer = setTimeout(() => {
    drawerCloseTimer = null;
    backdrop.hidden = true;
    panel.hidden = true;
    if (typeof drawerOnClose === "function") {
      const cb = drawerOnClose;
      drawerOnClose = null;
      cb();
    }
  }, 200);
}

export function isDrawerOpen() {
  const panel = document.getElementById("drawer-panel");
  return Boolean(panel && !panel.hidden);
}

/* Dialog Konfirmasi */
export function confirmDialog({ title = "Konfirmasi", message = "", okLabel = "Lanjutkan", danger = true }) {
  return new Promise((resolve) => {
    const backdrop = document.getElementById("confirm-backdrop");
    const titleEl = document.getElementById("confirm-title");
    const msgEl = document.getElementById("confirm-message");
    const cancelBtn = document.getElementById("confirm-cancel");
    const okBtn = document.getElementById("confirm-ok");

    titleEl.textContent = title;
    msgEl.textContent = message;
    okBtn.textContent = okLabel;
    okBtn.className = danger ? "btn btn-danger" : "btn btn-primary";
    backdrop.hidden = false;

    const cleanup = (result) => {
      backdrop.hidden = true;
      cancelBtn.removeEventListener("click", onCancel);
      okBtn.removeEventListener("click", onOk);
      backdrop.removeEventListener("click", onBackdrop);
      resolve(result);
    };
    const onCancel = () => cleanup(false);
    const onOk = () => cleanup(true);
    const onBackdrop = (ev) => {
      if (ev.target === backdrop) cleanup(false);
    };

    cancelBtn.addEventListener("click", onCancel);
    okBtn.addEventListener("click", onOk);
    backdrop.addEventListener("click", onBackdrop);
  });
}
