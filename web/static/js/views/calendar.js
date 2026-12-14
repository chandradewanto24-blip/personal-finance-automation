/* Menu 2: Kalender Budget Interaktif (Klik Tanggal -> Slide-Over Desktop / Bottom Sheet HP) */

import { api } from "../api.js";
import { openTransactionEditor } from "../components/editors.js";
import { badgeClass, confirmDialog, escapeHtml, openDrawer, parseNominal, showToast } from "../utils.js";

export async function renderCalendarView(container, app) {
  const { state } = app;
  const data = await api.getCalendar({
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const stats = data.month_stats;
  const adherenceText = !data.period_exists
    ? "Target Budget Belum Diatur"
    : stats.elapsed_days > 0
      ? `${stats.adherent_days} dari ${stats.elapsed_days} hari sesuai budget`
      : "Belum ada hari berjalan";

  const weekdayHeaders = data.weekdays
    .map((wd) => `<div class="cal-weekday">${escapeHtml(wd)}</div>`)
    .join("");

  const cellsHtml = data.weeks
    .flat()
    .map((cell) => {
      if (!cell) return '<div class="cal-empty" aria-hidden="true"></div>';
      const classes = ["cal-cell", `st-${cell.status_code}`];
      if (cell.is_today) classes.push("is-today");
      if (state.selectedCalDate === cell.date) classes.push("is-selected");

      return `
        <button
          type="button"
          class="${classes.join(" ")}"
          data-date="${escapeHtml(cell.date)}"
          title="${escapeHtml(cell.tooltip)}"
          aria-label="Tanggal ${cell.day} ${escapeHtml(data.month_label)}, ${escapeHtml(cell.status_label)}, ${escapeHtml(cell.primary_text)}"
        >
          <div class="cal-cell-top">
            <span class="cal-day-num">
              ${cell.day}
              ${cell.has_reward ? '<span class="cal-star" title="Ada pengeluaran Reward">★</span>' : ""}
            </span>
            <span class="cal-status-dot" aria-hidden="true"></span>
            <span class="cal-status-tag">${escapeHtml(cell.status_label)}</span>
          </div>
          <div class="cal-primary cal-primary-desktop">${escapeHtml(cell.primary_text)}</div>
          <div class="cal-primary-mobile num">${escapeHtml(cell.mobile_text || cell.primary_text)}</div>
          <div class="cal-sub">${escapeHtml(cell.sub_text)}</div>
          <div class="cal-roll ${escapeHtml(cell.roll_sign)}">${escapeHtml(cell.roll_text)}</div>
        </button>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Kalender Budget ${escapeHtml(data.month_label)}</h1>
        <p class="page-header-sub">Ketuk tanggal mana saja untuk melihat detail lengkap, rollover, dan catatan transaksinya.</p>
      </div>
      <span class="${badgeClass(!data.period_exists ? "yellow" : stats.over_days === 0 ? "green" : "yellow")}">
        ${escapeHtml(adherenceText)}
      </span>
    </div>

    ${
      !data.period_exists
        ? `<div class="callout callout-warn" style="margin-bottom:14px;">
            Target budget <b>${escapeHtml(data.month_label)}</b> belum diatur (Rp0). Kamu tetap bisa ketuk tanggal untuk mencatat pengeluaran, atau atur target dulu di <b>Budget Planner</b>.
          </div>`
        : ""
    }

    <section class="card">
      <div class="cal-stats-bar">
        <span class="badge badge-green">Hemat: ${stats.hemat_days}</span>
        <span class="badge badge-teal">Rp0: ${stats.no_spend_days}</span>
        <span class="badge badge-yellow">Mepet: ${stats.mepet_days}</span>
        <span class="badge badge-red">Lewat: ${stats.over_days}</span>
        ${stats.reward_days > 0 ? `<span class="badge badge-amber">★ Reward: ${stats.reward_days}</span>` : ""}
      </div>

      <div class="cal-grid-wrap">
        <div class="cal-grid" id="calendar-grid">
          ${weekdayHeaders}
          ${cellsHtml}
        </div>
      </div>

      <div class="chart-legend cal-legend-desktop" style="margin-top:14px;padding-top:10px;border-top:1px solid var(--border-subtle);">
        <span><strong>Angka utama</strong> = Terpakai</span>
        <span><strong>Batas</strong> = Jatah hari itu</span>
        <span><strong class="text-pos">+</strong> / <strong class="text-neg">-</strong> = Sisa ke besok</span>
        <span><strong class="text-amber">★</strong> = Ada Reward</span>
      </div>
    </section>
  `;

  container.querySelectorAll(".cal-cell[data-date]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dateStr = btn.dataset.date;
      state.selectedCalDate = dateStr;
      container.querySelectorAll(".cal-cell.is-selected").forEach((el) => el.classList.remove("is-selected"));
      btn.classList.add("is-selected");
      openCalendarDayDrawer(dateStr, container, app);
    });
  });
}

async function openCalendarDayDrawer(dateStr, calContainer, app) {
  const { state } = app;
  const dayData = await api.getCalendarDay({
    date: dateStr,
    year: state.year,
    month: state.month,
    as_of_date: state.asOfDate,
  });

  const ds = dayData.day_summary;
  const categories = state.meta?.categories || [];
  const accounts = state.meta?.accounts || [];
  const toneMap = { hemat: "green", nospend: "teal", tight: "yellow", over: "red", future: "neutral", cutoff: "neutral" };
  const tone = toneMap[ds.status_code] || "neutral";

  const expensesHtml = dayData.expenses.length
    ? dayData.expenses
        .map(
          (tx) => `
          <div class="list-row" style="padding:10px 12px;">
            <div class="list-row-main">
              <div class="list-row-title">
                <span>${escapeHtml(tx.description || tx.category_name)}</span>
                ${tx.is_reward ? '<span class="badge badge-amber">Reward</span>' : ""}
                ${tx.locked_pocket_name ? `<span class="badge badge-neutral">Pos: ${escapeHtml(tx.locked_pocket_name)}</span>` : ""}
                ${tx.split_bill_id ? '<span class="badge badge-teal">Split Bill</span>' : ""}
              </div>
              <div class="list-row-sub">${escapeHtml(tx.category_name)} | ${escapeHtml(tx.account_name)}</div>
            </div>
            <div class="list-row-right">
              <span class="tx-amount">${escapeHtml(tx.amount_formatted)}</span>
              ${
                dayData.period_closed
                  ? ""
                  : `<div class="row-actions">
                      <button type="button" class="btn btn-subtle btn-xs" data-edit-tx="${tx.id}">Edit</button>
                      <button type="button" class="btn btn-danger-soft btn-xs" data-del-tx="${tx.id}">Hapus</button>
                    </div>`
              }
            </div>
          </div>
        `
        )
        .join("")
    : `<p class="text-muted" style="font-size:0.84rem;">Belum ada pengeluaran di tanggal ini.</p>`;

  const incomesHtml = dayData.incomes.length
    ? `
      <div style="margin-top:12px;">
        <h3 style="margin-bottom:6px;">Pemasukan Tanggal Ini</h3>
        <div class="list-stack">
          ${dayData.incomes
            .map(
              (inc) => `
            <div class="list-row" style="padding:9px 12px;">
              <div class="list-row-main">
                <div class="list-row-title">${escapeHtml(inc.source)}</div>
                <div class="list-row-sub">${escapeHtml(inc.account_name)} ${inc.notes ? `| ${escapeHtml(inc.notes)}` : ""}</div>
              </div>
              <span class="tx-amount text-pos">+${escapeHtml(inc.amount_formatted)}</span>
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `
    : "";

  openDrawer({
    title: dayData.date_label,
    subtitle: dayData.is_today ? "Hari Ini (Tanggal Acuan)" : dayData.period_closed ? "Periode Tertutup" : "",
    html: `
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:14px;">
        <span class="${badgeClass(tone)}">${escapeHtml(ds.status_label)}</span>
        ${dayData.is_today ? '<span class="badge badge-teal">Hari Ini</span>' : ""}
        ${dayData.period_closed ? '<span class="badge badge-neutral">Terkunci</span>' : ""}
      </div>

      ${
        !dayData.period_exists || ds.is_elapsed
          ? `<div class="grid-2-fixed" style="margin-bottom:16px;">
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Jatah Hari Ini</div>
                <div class="num" style="font-weight:800;font-size:0.96rem;">${escapeHtml(ds.effective_available_formatted)}</div>
                <div class="metric-sub">Dasar ${escapeHtml(ds.daily_base_formatted)}</div>
              </div>
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Terpakai</div>
                <div class="num" style="font-weight:800;font-size:0.96rem;">${escapeHtml(ds.actual_formatted)}</div>
                <div class="metric-sub">Dari budget harian</div>
              </div>
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Rollover Kemarin</div>
                <div class="num ${ds.usable_opening_rollover < 0 ? "text-neg" : ds.usable_opening_rollover > 0 ? "text-pos" : ""}" style="font-weight:800;font-size:0.96rem;">${escapeHtml(ds.usable_opening_formatted)}</div>
                <div class="metric-sub">Sisa hari sebelumnya</div>
              </div>
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Sisa ke Besok</div>
                <div class="num ${ds.closing_rollover < 0 ? "text-neg" : ds.closing_rollover > 0 ? "text-pos" : ""}" style="font-weight:800;font-size:0.96rem;">${escapeHtml(ds.closing_rollover_formatted)}</div>
                <div class="metric-sub">Reward: ${escapeHtml(ds.reward_formatted)}</div>
              </div>
            </div>`
          : `<div class="grid-2-fixed" style="margin-bottom:16px;">
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Budget Dasar</div>
                <div class="num" style="font-weight:800;font-size:0.96rem;">${escapeHtml(ds.daily_base_formatted)}</div>
                <div class="metric-sub">Jatah standar harian</div>
              </div>
              <div class="metric-card" style="padding:10px 12px;">
                <div class="metric-label">Status</div>
                <div style="font-weight:800;font-size:0.96rem;">${ds.is_before_cutoff ? "Sebelum Mulai / Di-cutoff" : "Belum jalan"}</div>
                <div class="metric-sub">${ds.is_before_cutoff ? "Dikecualikan dari rollover & burn rate" : "Tanggal belum dimulai"}</div>
              </div>
            </div>`
      }

      <div style="margin-bottom:18px;">
        <h3 style="margin-bottom:8px;">Pengeluaran Tanggal Ini (${dayData.expenses.length})</h3>
        <div class="list-stack" id="drawer-day-tx-list">${expensesHtml}</div>
        ${incomesHtml}
      </div>

      <div style="padding-top:14px;border-top:1px solid var(--border-subtle);">
        <h3 style="margin-bottom:10px;">Tambah Pengeluaran di Tanggal Ini</h3>
        ${
          dayData.period_closed
            ? '<div class="callout">Bulan ini sudah ditutup. Buka kembali periode di Dashboard (Analitik & Reward) jika ingin menambah transaksi.</div>'
            : `
          <form id="drawer-cal-add-form">
            <div class="form-grid">
              <div class="field">
                <label for="cal-add-amount">Nominal (Rp)</label>
                <input id="cal-add-amount" name="amount" type="text" class="input num" placeholder="Contoh: 35.000" inputmode="decimal" data-nominal required />
              </div>
              <div class="field">
                <label for="cal-add-cat">Kategori</label>
                <select id="cal-add-cat" name="category_id" class="select">
                  ${categories.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
                </select>
              </div>
              <div class="field field-full">
                <label for="cal-add-acc">Akun (Opsional)</label>
                <select id="cal-add-acc" name="account_id" class="select">
                  <option value="">(Tanpa Akun)</option>
                  ${accounts.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join("")}
                </select>
              </div>
              ${
                (state.meta?.locked_pockets || []).length
                  ? `<div class="field field-full">
                      <label for="cal-add-pocket">Ambil dari Pos Terkunci (Opsional)</label>
                      <select id="cal-add-pocket" name="locked_pocket_id" class="select">
                        <option value="">Tidak (pakai budget harian)</option>
                        ${(state.meta?.locked_pockets || [])
                          .map(
                            (p) =>
                              `<option value="${p.id}">${escapeHtml(p.name)} (Sisa ${escapeHtml(p.remaining_amount_formatted)})</option>`
                          )
                          .join("")}
                      </select>
                    </div>`
                  : ""
              }
              <div class="field field-full">
                <label for="cal-add-desc">Catatan</label>
                <input id="cal-add-desc" name="description" type="text" class="input" placeholder="Contoh: Makan siang" />
              </div>
              <div class="field field-full">
                <label class="checkbox-row">
                  <input type="checkbox" name="is_reward" />
                  <span>Pakai dana Reward (di luar budget harian)</span>
                </label>
              </div>
            </div>
            <div class="form-actions">
              <button type="submit" class="btn btn-primary btn-block">Simpan Pengeluaran</button>
            </div>
          </form>
        `
        }
      </div>
    `,
    onMount(bodyEl) {
      // Edit / Hapus langsung dari panel tanggal
      bodyEl.querySelectorAll("[data-edit-tx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const txId = Number(btn.dataset.editTx);
          const tx = dayData.expenses.find((t) => t.id === txId);
          if (tx) {
            openTransactionEditor(tx, {
              state,
              onSaved: async () => {
                await app.refreshMeta();
                await renderCalendarView(calContainer, app);
                await openCalendarDayDrawer(dateStr, calContainer, app);
              },
            });
          }
        });
      });

      bodyEl.querySelectorAll("[data-del-tx]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const txId = Number(btn.dataset.delTx);
          const ok = await confirmDialog({
            title: "Hapus transaksi ini?",
            message: "Saldo dompet dan sisa budget harian akan dikembalikan otomatis.",
            okLabel: "Hapus",
            danger: true,
          });
          if (!ok) return;
          try {
            const res = await api.deleteTransaction(txId);
            showToast(res.message, {
              type: "success",
              actionLabel: "Urungkan",
              onAction: async () => {
                await api.restoreTransaction(txId);
                await app.refreshMeta();
                await renderCalendarView(calContainer, app);
                await openCalendarDayDrawer(dateStr, calContainer, app);
                showToast("Transaksi dipulihkan.", { type: "success" });
              },
            });
            await app.refreshMeta();
            await renderCalendarView(calContainer, app);
            await openCalendarDayDrawer(dateStr, calContainer, app);
          } catch (err) {
            showToast(err.message, { type: "error" });
          }
        });
      });

      // Tambah Pengeluaran Cepat di tanggal ini
      bodyEl.querySelector("#drawer-cal-add-form")?.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const btn = ev.currentTarget.querySelector('button[type="submit"]');
        btn.disabled = true;
        try {
          const res = await api.createTransaction({
            transaction_date: dateStr,
            amount: String(fd.get("amount") || ""),
            category_id: fd.get("category_id") ? Number(fd.get("category_id")) : null,
            account_id: fd.get("account_id") ? Number(fd.get("account_id")) : null,
            locked_pocket_id: fd.get("locked_pocket_id") ? Number(fd.get("locked_pocket_id")) : null,
            description: String(fd.get("description") || ""),
            is_reward: fd.get("is_reward") === "on",
            is_complete: true,
          });
          showToast(res.message, { type: "success" });
          await app.refreshMeta();
          await renderCalendarView(calContainer, app);
          await openCalendarDayDrawer(dateStr, calContainer, app);
        } catch (err) {
          showToast(err.message, { type: "error" });
        } finally {
          btn.disabled = false;
        }
      });
    },
  });
}
