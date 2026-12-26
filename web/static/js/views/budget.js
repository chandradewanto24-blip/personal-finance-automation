/* Menu 2: Budget (Kalender Harian | Atur Budget) */

import { renderBudgetPlanner } from "../components/budgetPlanner.js";
import { applyPrivacyMask, isPrivacyMode } from "../utils.js";
import { renderCalendarView } from "./calendar.js";

export async function renderBudgetView(container, app) {
  const { state } = app;
  const subTab = state.budgetSubTab === "planner" ? "planner" : "calendar";
  state.budgetSubTab = subTab;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Budget</h1>
        <p class="page-header-sub">Atur jatah harian dinamis dan pembagian budget bulanan per kategori.</p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Submenu Budget">
        <button type="button" class="tab-btn ${subTab === "calendar" ? "is-active" : ""}" data-btab="calendar" id="tab-budget-calendar">Kalender Harian</button>
        <button type="button" class="tab-btn ${subTab === "planner" ? "is-active" : ""}" data-btab="planner" id="tab-budget-planner">Atur Budget</button>
      </div>
    </div>

    <div id="budget-sub-slot"></div>
  `;

  container.querySelectorAll("[data-btab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.budgetSubTab = btn.dataset.btab;
      renderBudgetView(container, app);
    });
  });

  const subSlot = container.querySelector("#budget-sub-slot");
  if (subTab === "planner") {
    await renderBudgetPlanner(subSlot, app, { idPrefix: "budget-bp" });
  } else {
    await renderCalendarView(subSlot, app, { embeddedInBudget: true });
  }
  if (isPrivacyMode()) {
    applyPrivacyMask(container);
  }
}
