/* Utilitas UI: Escape HTML, Format Rupiah, Tema, Toast + Undo, Drawer & Dialog Konfirmasi */

export function getLocalTodayIso() {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Jakarta",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date());
    const map = {};
    for (const p of parts) map[p.type] = p.value;
    if (map.year && map.month && map.day) {
      return `${map.year}-${map.month}-${map.day}`;
    }
  } catch (_err) {
    // Fallback jika browser tidak mendukung zone Asia/Jakarta
  }
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/* Parser & Formatter Nominal Rupiah (Presisi 2 Desimal / Sen) */

function groupThousandsId(digits) {
  const cleaned = String(digits || "").replace(/^0+(?=\d)/, "");
  return cleaned.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

export function parseNominal(raw) {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === "number") {
    if (!Number.isFinite(raw)) return null;
    const rounded = Math.round(raw * 100) / 100;
    return Object.is(rounded, -0) ? 0 : rounded;
  }

  let text = String(raw).trim();
  if (!text) return null;

  let negative = false;
  text = text.replace(/\s+/g, "");
  if (text.startsWith("-")) {
    negative = true;
    text = text.slice(1);
  } else if (text.startsWith("+")) {
    text = text.slice(1);
  }

  text = text.replace(/^idr/i, "").replace(/^rp\.?/i, "");
  if (text.startsWith("-")) {
    negative = true;
    text = text.slice(1);
  } else if (text.startsWith("+")) {
    text = text.slice(1);
  }

  if (!text) return null;

  const hasDot = text.includes(".");
  const hasComma = text.includes(",");
  let normalized = null;

  if (hasDot && hasComma) {
    const lastDot = text.lastIndexOf(".");
    const lastComma = text.lastIndexOf(",");
    if (lastComma > lastDot) {
      // Format Indonesia: 745.142,89 atau 3.000.000,00
      const intPart = text.slice(0, lastComma);
      const fracPart = text.slice(lastComma + 1);
      if (intPart.includes(",") || !/^\d{1,3}(\.\d{3})+$/.test(intPart)) return null;
      if (!/^\d{0,2}$/.test(fracPart)) return null;
      const digits = intPart.replace(/\./g, "");
      normalized = fracPart ? `${digits}.${fracPart}` : digits;
    } else {
      // Format m-Banking / Internasional: 745,142.89 atau 3,000,000.00
      const intPart = text.slice(0, lastDot);
      const fracPart = text.slice(lastDot + 1);
      if (intPart.includes(".") || !/^\d{1,3}(,\d{3})+$/.test(intPart)) return null;
      if (!/^\d{0,2}$/.test(fracPart)) return null;
      const digits = intPart.replace(/,/g, "");
      normalized = fracPart ? `${digits}.${fracPart}` : digits;
    }
  } else if (hasComma) {
    const parts = text.split(",");
    if (parts.length === 2) {
      const [left, right] = parts;
      if (!/^\d*$/.test(left) || !/^\d*$/.test(right)) return null;
      if (!left && !right) return null;
      const safeLeft = left || "0";
      if (right.length <= 2) {
        normalized = right ? `${safeLeft}.${right}` : safeLeft;
      } else if (right.length === 3 && left.length >= 1 && left.length <= 3 && left !== "0") {
        // Pemisah ribuan US: 100,000
        normalized = `${left}${right}`;
      } else {
        return null;
      }
    } else if (/^\d{1,3}(,\d{3})+$/.test(text)) {
      normalized = text.replace(/,/g, "");
    } else {
      return null;
    }
  } else if (hasDot) {
    const parts = text.split(".");
    if (parts.length === 2) {
      const [left, right] = parts;
      if (!/^\d*$/.test(left) || !/^\d*$/.test(right)) return null;
      if (!left && !right) return null;
      const safeLeft = left || "0";
      if (right.length <= 2) {
        // Format m-Banking: 745142.89
        normalized = right ? `${safeLeft}.${right}` : safeLeft;
      } else if (right.length === 3 && left.length >= 1 && left.length <= 3 && left !== "0") {
        // Pemisah ribuan Indonesia: 100.000
        normalized = `${left}${right}`;
      } else {
        return null;
      }
    } else if (/^\d{1,3}(\.\d{3})+$/.test(text)) {
      normalized = text.replace(/\./g, "");
    } else if (
      parts.length > 2 &&
      /^\d{1,2}$/.test(parts[parts.length - 1]) &&
      /^\d{1,3}(\.\d{3})+$/.test(parts.slice(0, -1).join("."))
    ) {
      normalized = `${parts.slice(0, -1).join("")}.${parts[parts.length - 1]}`;
    } else {
      return null;
    }
  } else {
    if (!/^\d+$/.test(text)) return null;
    normalized = text;
  }

  if (!normalized || !/^\d+(\.\d{1,2})?$/.test(normalized)) return null;
  const val = Number(normalized);
  if (!Number.isFinite(val)) return null;
  const signed = negative ? -val : val;
  const rounded = Math.round(signed * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

export function formatNominalInputValue(amount, { keepZero = true, forceDecimals = false } = {}) {
  if (amount === null || amount === undefined || amount === "") return "";
  const num = typeof amount === "number" ? amount : parseNominal(amount);
  if (num === null || !Number.isFinite(num)) return "";
  if (!keepZero && num === 0) return "";

  const cents = Math.round(Math.abs(num) * 100);
  const intPart = Math.floor(cents / 100);
  const fracPart = cents % 100;
  const intStr = groupThousandsId(String(intPart));
  const sign = num < 0 && cents > 0 ? "-" : "";
  if (fracPart > 0 || forceDecimals) {
    return `${sign}${intStr},${String(fracPart).padStart(2, "0")}`;
  }
  return `${sign}${intStr}`;
}

export function formatRupiah(amount) {
  const num = Number(amount);
  if (!Number.isFinite(num)) return "Rp0";
  const cents = Math.round(Math.abs(num) * 100);
  const intPart = Math.floor(cents / 100);
  const fracPart = cents % 100;
  const intStr = groupThousandsId(String(intPart));
  const formatted = fracPart > 0 ? `${intStr},${String(fracPart).padStart(2, "0")}` : intStr;
  return num < 0 && cents > 0 ? `-Rp${formatted}` : `Rp${formatted}`;
}

export function formatSignedRupiah(amount) {
  const num = Number(amount);
  if (!Number.isFinite(num)) return "Rp0";
  if (Math.round(num * 100) > 0) return `+${formatRupiah(num)}`;
  return formatRupiah(num);
}

export function formatCompactAxis(amount) {
  const num = Number(amount) || 0;
  const abs = Math.abs(num);
  const sign = num < 0 ? "-" : "";
  if (abs >= 1_000_000) {
    const jt = (abs / 1_000_000).toFixed(abs % 1_000_000 === 0 ? 0 : 1).replace(".", ",");
    return `${sign}${jt}jt`;
  }
  if (abs >= 1_000) {
    return `${sign}${Math.round(abs / 1_000)}rb`;
  }
  return `${sign}${Math.round(abs)}`;
}

/* Live Auto-Formatter Nominal Rupiah Tanpa Loncat Kursor */
function normalizePastedNominalText(rawText, { allowNegative = false } = {}) {
  const cleaned = String(rawText || "").trim();
  if (!cleaned) return "";
  const parsed = parseNominal(cleaned);
  if (parsed === null) return null;
  const finalVal = allowNegative ? parsed : Math.abs(parsed);
  const hasExplicitZeroCents = /[.,]00\s*$/.test(cleaned);
  return formatNominalInputValue(finalVal, { keepZero: true, forceDecimals: hasExplicitZeroCents });
}

export function formatLiveNominalInput(rawStr, { allowNegative = false } = {}) {
  const str = String(rawStr || "");
  if (!str.trim()) return "";

  const compact = str.replace(/\s+/g, "").replace(/^([+-]?)(?:idr|rp\.?)([+-]?)/i, "$1$2");
  // Deteksi format m-Banking / copy-paste / titik ribuan + titik desimal: 745142.89, 745,142.89, 114.942.89
  const looksLikeBankDotDecimal =
    /^[+-]?\d{1,3}(,\d{3})+\.\d{1,2}$/.test(compact) ||
    /^[+-]?\d{1,3}(\.\d{3})+\.\d{1,2}$/.test(compact) ||
    /^[+-]?\d{4,}\.\d{1,2}$/.test(compact) ||
    /^[+-]?\d{1,3}\.\d{1,2}$/.test(compact);
  if (looksLikeBankDotDecimal) {
    const normalized = normalizePastedNominalText(compact, { allowNegative });
    if (normalized !== null) return normalized;
  }

  let negative = false;
  let working = str;
  if (allowNegative && working.trimStart().startsWith("-")) {
    negative = true;
  }

  // Ambil digit dan maksimal satu koma sebagai pemisah sen (titik dianggap pemisah ribuan otomatis)
  let intDigits = "";
  let fracDigits = "";
  let seenComma = false;

  for (const ch of working) {
    if (ch >= "0" && ch <= "9") {
      if (!seenComma) {
        intDigits += ch;
      } else if (fracDigits.length < 2) {
        fracDigits += ch;
      }
    } else if (ch === "," && !seenComma) {
      seenComma = true;
    }
  }

  if (!intDigits && !seenComma) {
    return negative ? "-" : "";
  }

  if (!intDigits && seenComma) {
    intDigits = "0";
  }

  // Batasi panjang agar angka tetap wajar
  if (intDigits.length > 13) {
    intDigits = intDigits.slice(0, 13);
  }

  const formattedInt = groupThousandsId(intDigits);
  const signPrefix = negative ? "-" : "";
  if (seenComma) {
    return `${signPrefix}${formattedInt},${fracDigits}`;
  }
  return `${signPrefix}${formattedInt}`;
}

function countSignificantTokensBeforeCaret(str, caretPos, allowNegative) {
  let count = 0;
  let seenComma = false;
  let fracCount = 0;
  const end = Math.max(0, Math.min(caretPos, str.length));
  for (let i = 0; i < end; i += 1) {
    const ch = str[i];
    if (ch === "-" && allowNegative && count === 0) {
      count += 1;
    } else if (ch >= "0" && ch <= "9") {
      if (!seenComma) {
        count += 1;
      } else if (fracCount < 2) {
        fracCount += 1;
        count += 1;
      }
    } else if (ch === "," && !seenComma) {
      seenComma = true;
      count += 1;
    }
  }
  return count;
}

function findCaretPositionForTokens(formatted, tokenTarget, allowNegative) {
  if (tokenTarget <= 0) return 0;
  let seen = 0;
  for (let i = 0; i < formatted.length; i += 1) {
    const ch = formatted[i];
    if ((ch >= "0" && ch <= "9") || ch === "," || (ch === "-" && allowNegative && i === 0)) {
      seen += 1;
      if (seen >= tokenTarget) {
        return i + 1;
      }
    }
  }
  return formatted.length;
}

let globalNominalInitialized = false;

export function initGlobalNominalFormatter() {
  if (globalNominalInitialized || typeof document === "undefined") return;
  globalNominalInitialized = true;

  // Permudah Backspace saat kursor tepat di kanan titik pemisah ribuan
  document.addEventListener("keydown", (ev) => {
    const el = ev.target;
    if (!(el instanceof HTMLInputElement) || !el.hasAttribute("data-nominal")) return;
    if (ev.key !== "Backspace") return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    if (start !== null && start === end && start > 1 && el.value[start - 1] === ".") {
      ev.preventDefault();
      const before = el.value.slice(0, start - 2);
      const after = el.value.slice(start);
      const allowNeg = el.dataset.allowNegative === "true";
      const nextRaw = before + after;
      const tokensBefore = countSignificantTokensBeforeCaret(before, before.length, allowNeg);
      const formatted = formatLiveNominalInput(nextRaw, { allowNegative: allowNeg });
      el.value = formatted;
      const nextCaret = findCaretPositionForTokens(formatted, tokensBefore, allowNeg);
      try {
        el.setSelectionRange(nextCaret, nextCaret);
      } catch (_e) {
        // Abaikan jika tipe input tidak mendukung selectionRange
      }
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });

  // Tangani copy-paste m-Banking (745142.89, 745,142.89, Rp 745.142,89, 3,000,000.00)
  document.addEventListener("paste", (ev) => {
    const el = ev.target;
    if (!(el instanceof HTMLInputElement) || !el.hasAttribute("data-nominal")) return;
    const pasted = ev.clipboardData?.getData("text") || "";
    if (!pasted) return;
    const allowNeg = el.dataset.allowNegative === "true";
    const start = el.selectionStart ?? 0;
    const end = el.selectionEnd ?? el.value.length;
    const isReplacingAll = start === 0 && end === el.value.length;

    if (isReplacingAll || !el.value) {
      const normalized = normalizePastedNominalText(pasted, { allowNegative: allowNeg });
      if (normalized !== null) {
        ev.preventDefault();
        el.value = normalized;
        try {
          el.setSelectionRange(normalized.length, normalized.length);
        } catch (_e) {
          // ignore
        }
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
  });

  // Format live setiap kali isi berubah tanpa membuat kursor loncat
  document.addEventListener(
    "input",
    (ev) => {
      const el = ev.target;
      if (!(el instanceof HTMLInputElement) || !el.hasAttribute("data-nominal")) return;
      const allowNeg = el.dataset.allowNegative === "true";
      const raw = el.value;
      const caret = el.selectionStart ?? raw.length;
      const formatted = formatLiveNominalInput(raw, { allowNegative: allowNeg });
      if (formatted === raw) return;

      const tokensBefore = countSignificantTokensBeforeCaret(raw, caret, allowNeg);
      const addedLeadingZero = !raw.replace(/[^0-9,]/g, "").startsWith("0") && formatted.startsWith("0,");
      el.value = formatted;
      const targetTokens = addedLeadingZero ? tokensBefore + 1 : tokensBefore;
      const nextCaret = findCaretPositionForTokens(formatted, targetTokens, allowNeg);
      try {
        el.setSelectionRange(nextCaret, nextCaret);
      } catch (_e) {
        // ignore
      }
    },
    true
  );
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

export function getCurrentTheme() {
  const attr = document.documentElement.getAttribute("data-theme");
  if (attr === "dark" || attr === "light") return attr;
  return localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light";
}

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
  const csMeta = document.querySelector('meta[name="color-scheme"]');
  if (csMeta) csMeta.content = normalized;
  void root.offsetHeight;
  requestAnimationFrame(() => root.classList.remove("theme-switching"));
  localStorage.setItem(THEME_KEY, normalized);
  const moonIcon = document.getElementById("theme-icon-moon");
  const sunIcon = document.getElementById("theme-icon-sun");
  const toggleBtn = document.getElementById("btn-theme-toggle");
  if (moonIcon) moonIcon.hidden = normalized === "dark";
  if (sunIcon) sunIcon.hidden = normalized !== "dark";
  if (toggleBtn) {
    toggleBtn.setAttribute(
      "aria-label",
      normalized === "dark" ? "Ganti ke tema terang" : "Ganti ke tema gelap"
    );
    toggleBtn.setAttribute(
      "title",
      normalized === "dark" ? "Ganti ke tema terang" : "Ganti ke tema gelap"
    );
  }
  document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.themeChoice === normalized);
  });
}

export function toggleTheme() {
  const current = getCurrentTheme();
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  return next;
}

/* Mode Privasi Saldo ala m-Banking */
const PRIVACY_KEY = "pfa_privacy_mode";
export const PRIVACY_MASK = "Rp \u2022\u2022\u2022\u2022\u2022\u2022";
const privacyOrigTextMap = new WeakMap();
const privacyMaskedTextMap = new WeakMap();
let privacyMaskingActive = false;

const RUPIAH_TEXT_RE = /[+-]?Rp\.?\s*[+-]?\d[\d.,]*(?:(?:jt|rb)\b)?/gi;
const SVG_COMPACT_MONEY_RE = /(^|\s)[+-]?\d[\d.,]*(?:jt|rb)\b/gi;
const PRIVACY_SKIP_TAGS = new Set(["SCRIPT", "STYLE", "INPUT", "TEXTAREA", "SELECT", "OPTION"]);

export function isPrivacyMode() {
  if (typeof document === "undefined") return false;
  const attr = document.documentElement.dataset.privacy;
  if (attr === "on") return true;
  if (attr === "off") return false;
  try {
    return localStorage.getItem(PRIVACY_KEY) === "1";
  } catch (_err) {
    return false;
  }
}

export function maskMoneyText(text, { isSvgText = false } = {}) {
  if (typeof text !== "string" || !text) return text;
  let result = text.replace(RUPIAH_TEXT_RE, PRIVACY_MASK);
  if (isSvgText) {
    result = result.replace(SVG_COMPACT_MONEY_RE, `$1${PRIVACY_MASK}`);
  }
  return result;
}

export function applyPrivacyMode(enabled) {
  const on = Boolean(enabled);
  const root = document.documentElement;
  root.dataset.privacy = on ? "on" : "off";
  try {
    localStorage.setItem(PRIVACY_KEY, on ? "1" : "0");
  } catch (_err) {
    // Abaikan jika penyimpanan browser dibatasi
  }
  const btn = document.getElementById("btn-privacy-toggle");
  const eyeOpen = document.getElementById("privacy-icon-eye");
  const eyeOff = document.getElementById("privacy-icon-eye-off");
  if (eyeOpen) eyeOpen.hidden = on;
  if (eyeOff) eyeOff.hidden = !on;
  if (btn) {
    btn.classList.toggle("is-privacy-on", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    const label = on ? "Tampilkan saldo dan nominal" : "Sembunyikan saldo dan nominal";
    btn.setAttribute("aria-label", label);
    btn.setAttribute("title", on ? "Mode Privasi Aktif (klik untuk tampilkan)" : "Mode Privasi Saldo");
  }
  return on;
}

export function initPrivacyMode() {
  let saved = false;
  try {
    saved = localStorage.getItem(PRIVACY_KEY) === "1";
  } catch (_err) {
    saved = false;
  }
  return applyPrivacyMode(saved);
}

export function togglePrivacyMode() {
  return applyPrivacyMode(!isPrivacyMode());
}

function shouldSkipPrivacyNode(node) {
  let cur = node.parentElement;
  while (cur) {
    if (PRIVACY_SKIP_TAGS.has(cur.tagName)) return true;
    if (
      cur.isContentEditable ||
      cur.hasAttribute("data-privacy-ignore") ||
      cur.hasAttribute("data-privacy-raw")
    ) {
      return true;
    }
    cur = cur.parentElement;
  }
  return false;
}

export function applyPrivacyMask(rootEl = document.body) {
  if (!rootEl || typeof document === "undefined" || privacyMaskingActive) return;
  const hide = isPrivacyMode();
  privacyMaskingActive = true;
  try {
    if (typeof rootEl.querySelectorAll === "function") {
      rootEl.querySelectorAll("[data-privacy-raw]").forEach((el) => {
        const rawText = el.getAttribute("data-privacy-raw") || "";
        const maskedText = el.getAttribute("data-privacy-mask") || PRIVACY_MASK;
        const nextText = hide ? maskedText : rawText;
        if (el.textContent !== nextText) {
          el.textContent = nextText;
        }
      });
    }
    const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {
      if (!shouldSkipPrivacyNode(node)) {
        if (hide) {
          const isSvgText = Boolean(
            node.parentElement && node.parentElement.namespaceURI === "http://www.w3.org/2000/svg"
          );
          const raw = node.nodeValue || "";
          const base =
            privacyOrigTextMap.has(node) && raw === privacyMaskedTextMap.get(node)
              ? privacyOrigTextMap.get(node)
              : raw;
          const masked = maskMoneyText(base, { isSvgText });
          if (masked !== base) {
            privacyOrigTextMap.set(node, base);
            privacyMaskedTextMap.set(node, masked);
            if (raw !== masked) {
              node.nodeValue = masked;
            }
          }
        } else if (privacyOrigTextMap.has(node)) {
          node.nodeValue = privacyOrigTextMap.get(node);
          privacyOrigTextMap.delete(node);
          privacyMaskedTextMap.delete(node);
        }
      }
      node = walker.nextNode();
    }
  } finally {
    privacyMaskingActive = false;
  }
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
  toast.setAttribute("role", type === "error" ? "alert" : "status");
  toast.innerHTML = `<span class="toast-msg">${escapeHtml(message)}</span>`;

  const actionsWrap = document.createElement("div");
  actionsWrap.className = "toast-actions";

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
    actionsWrap.appendChild(btn);
  }

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "toast-close";
  closeBtn.setAttribute("aria-label", "Tutup notifikasi");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", () => toast.remove());
  actionsWrap.appendChild(closeBtn);
  toast.appendChild(actionsWrap);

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

  document.body.classList.add("modal-open");
  backdrop.hidden = false;
  panel.hidden = false;
  requestAnimationFrame(() => {
    backdrop.classList.add("is-open");
    panel.classList.add("is-open");
  });

  if (typeof onMount === "function") {
    const mountResult = onMount(bodyEl);
    if (mountResult && typeof mountResult.then === "function") {
      mountResult
        .then(() => {
          if (isPrivacyMode() && panel.isConnected) {
            applyPrivacyMask(panel);
          }
        })
        .catch(() => {});
    }
  }
  if (isPrivacyMode()) {
    applyPrivacyMask(panel);
  }
}

export function closeDrawer() {
  const backdrop = document.getElementById("drawer-backdrop");
  const panel = document.getElementById("drawer-panel");
  if (!backdrop || !panel || panel.hidden) return;

  backdrop.classList.remove("is-open");
  panel.classList.remove("is-open");
  document.body.classList.remove("modal-open");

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
