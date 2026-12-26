/* Komponen Layar Kunci PIN Opsional (aktif otomatis bila env APP_PIN diisi) */

import { api } from "../api.js";
import { escapeHtml, showToast } from "../utils.js";

export function hidePinLockOverlay() {
  const overlay = document.getElementById("pin-lock-overlay");
  if (!overlay) return;
  overlay.hidden = true;
  overlay.innerHTML = "";
}

export function showPinLockOverlay({ onUnlocked } = {}) {
  const overlay = document.getElementById("pin-lock-overlay");
  if (!overlay) return;

  overlay.hidden = false;
  overlay.innerHTML = `
    <div class="pin-card" id="pin-lock-card">
      <div class="brand-mark" aria-hidden="true">
        <svg width="44" height="44" viewBox="0 0 512 512" fill="none">
          <rect width="512" height="512" rx="112" fill="#0F766E" />
          <rect x="116" y="156" width="280" height="76" rx="38" fill="#F5F6F4" />
          <rect x="116" y="280" width="184" height="76" rx="38" fill="#CCFBF1" />
          <circle cx="358" cy="318" r="38" fill="#FBBF24" />
        </svg>
      </div>
      <div>
        <h2 id="pin-lock-title" style="font-size:var(--fs-title);font-weight:700;letter-spacing:-0.02em;">Masukkan PIN</h2>
        <p class="text-muted" style="font-size:var(--fs-subhead);margin-top:4px;">
          Aplikasi ini dilindungi kunci PIN agar catatan keuangan pribadimu tetap aman.
        </p>
      </div>

      <form id="pin-unlock-form" style="width:100%;display:flex;flex-direction:column;gap:10px;">
        <input
          type="password"
          id="pin-code-input"
          class="pin-input num"
          inputmode="numeric"
          autocomplete="one-time-code"
          placeholder="••••"
          maxlength="12"
          aria-label="Kode PIN"
          required
        />
        <div id="pin-error-msg" class="text-neg" style="font-size:var(--fs-subhead);font-weight:600;min-height:18px;"></div>

        <div class="pin-keypad" aria-label="Tombol angka PIN">
          ${["1", "2", "3", "4", "5", "6", "7", "8", "9"]
            .map((d) => `<button type="button" class="pin-key" data-pin-digit="${d}">${d}</button>`)
            .join("")}
          <button type="button" class="pin-key" data-pin-action="clear" style="font-size:var(--fs-body);">Hapus</button>
          <button type="button" class="pin-key" data-pin-digit="0">0</button>
          <button type="submit" class="pin-key pin-key-submit" id="btn-pin-submit" style="font-size:var(--fs-body);">Buka</button>
        </div>
      </form>
    </div>
  `;

  const cardEl = overlay.querySelector("#pin-lock-card");
  const formEl = overlay.querySelector("#pin-unlock-form");
  const inputEl = overlay.querySelector("#pin-code-input");
  const errEl = overlay.querySelector("#pin-error-msg");
  const submitBtn = overlay.querySelector("#btn-pin-submit");

  setTimeout(() => inputEl?.focus(), 40);

  overlay.querySelectorAll("[data-pin-digit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (inputEl.value.length < 12) {
        inputEl.value += btn.dataset.pinDigit;
        errEl.textContent = "";
      }
      inputEl.focus();
    });
  });

  overlay.querySelector('[data-pin-action="clear"]')?.addEventListener("click", () => {
    inputEl.value = inputEl.value.slice(0, -1);
    errEl.textContent = "";
    inputEl.focus();
  });

  formEl.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const pin = inputEl.value.trim();
    if (!pin) {
      errEl.textContent = "Isi PIN dulu ya.";
      return;
    }
    submitBtn.disabled = true;
    errEl.textContent = "";
    try {
      const res = await api.unlockPin(pin);
      hidePinLockOverlay();
      showToast(res.message || "PIN benar!", { type: "success", duration: 2000 });
      if (typeof onUnlocked === "function") {
        await onUnlocked();
      }
    } catch (err) {
      errEl.textContent = escapeHtml(err.message || "PIN salah.");
      inputEl.value = "";
      cardEl.classList.remove("is-shake");
      void cardEl.offsetWidth;
      cardEl.classList.add("is-shake");
      inputEl.focus();
    } finally {
      submitBtn.disabled = false;
    }
  });
}
