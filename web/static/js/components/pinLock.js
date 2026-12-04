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
      <div class="brand-mark" style="width:44px;height:44px;border-radius:12px;background:var(--brand-accent-soft);">
        <span style="font-size:1.35rem;" aria-hidden="true">🔒</span>
      </div>
      <div>
        <h2 id="pin-lock-title" style="font-size:1.18rem;">Masukkan PIN</h2>
        <p class="text-muted" style="font-size:0.82rem;margin-top:4px;">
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
        <div id="pin-error-msg" class="text-neg" style="font-size:0.8rem;font-weight:600;min-height:18px;"></div>

        <div class="pin-keypad" aria-label="Tombol angka PIN">
          ${["1", "2", "3", "4", "5", "6", "7", "8", "9"]
            .map((d) => `<button type="button" class="pin-key" data-pin-digit="${d}">${d}</button>`)
            .join("")}
          <button type="button" class="pin-key" data-pin-action="clear" style="font-size:0.84rem;">Hapus</button>
          <button type="button" class="pin-key" data-pin-digit="0">0</button>
          <button type="submit" class="pin-key pin-key-submit" id="btn-pin-submit" style="font-size:0.88rem;">Buka</button>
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
