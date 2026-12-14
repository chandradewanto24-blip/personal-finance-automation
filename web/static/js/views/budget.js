/* Menu 2: Budget (Satu Atap: Kalender Harian | Rencana Bulanan | Pos Terkunci) */

import { api } from "../api.js";
import { renderBudgetPlanner } from "../components/budgetPlanner.js";
import { renderCashThreeLayersCard } from "../components/cashLayersCard.js";
import { openLockedPocketModal, renderLockedPocketsSection } from "../components/lockedPocketsPanel.js";
import { renderCalendarView } from "./calendar.js";

export async function renderBudgetView(container, app) {
  const { state } = app;
  const subTab = ["calendar", "planner", "pockets"].includes(state.budgetSubTab)
    ? state.budgetSubTab
    : "calendar";
  state.budgetSubTab = subTab;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Budget & Alokasi</h1>
        <p class="page-header-sub">Atur jatah harian dinamis, pembagian target kategori bulanan, dan Pos Terkunci non-operasional dalam satu tempat.</p>
      </div>
      <div class="tabs-bar" role="tablist" aria-label="Submenu Budget">
        <button type="button" class="tab-btn ${subTab === "calendar" ? "is-active" : ""}" data-btab="calendar" id="tab-budget-calendar">Kalender Harian</button>
        <button type="button" class="tab-btn ${subTab === "planner" ? "is-active" : ""}" data-btab="planner" id="tab-budget-planner">Rencana Bulanan</button>
        <button type="button" class="tab-btn ${subTab === "pockets" ? "is-active" : ""}" data-btab="pockets" id="tab-budget-pockets">Pos Terkunci</button>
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
  } else if (subTab === "pockets") {
    await renderBudgetPocketsSubTab(subSlot, app);
  } else {
    await renderCalendarView(subSlot, app, { embeddedInBudget: true });
  }
}

async function renderBudgetPocketsSubTab(slot, app) {
  const { state } = app;
  const res = await api.listLockedPockets({
    active_only: false,
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });
  const pockets = res.items || [];
  const cashLayers = res.cash_three_layers || {};
  const accounts = state.meta?.accounts || [];
  const pocketTypes = state.meta?.locked_pocket_types || [
    { value: "savings_buffer", label: "Tabungan / Buffer" },
    { value: "routine_obligation", label: "Kewajiban Rutin" },
    { value: "other", label: "Lainnya" },
  ];

  slot.innerHTML = `
    <div id="budget-cash-layers-slot"></div>
    <div id="budget-pockets-slot"></div>
  `;

  renderCashThreeLayersCard(slot.querySelector("#budget-cash-layers-slot"), cashLayers, {
    title: "Kas 3 Lapis & Dana Bebas Siap Kunci",
    subtitle: "Setiap nominal Pos Terkunci langsung dihitung terhadap Dana Bebas Murni.",
    onLockFund: () =>
      openLockedPocketModal({
        pocket: null,
        cashLayers,
        accounts,
        pocketTypes,
        state,
        onSaved: () => app.refreshAll(),
      }),
    onNavigateBudget: () => {
      state.budgetSubTab = "planner";
      renderBudgetView(slot.closest("#main-content") || slot, app);
    },
  });

  renderLockedPocketsSection(slot.querySelector("#budget-pockets-slot"), {
    pockets,
    accounts,
    cashLayers,
    pocketTypes,
    app,
  });
}
