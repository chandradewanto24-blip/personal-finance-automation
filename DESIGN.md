# Design System: Precision Personal Fintech

> Reading this as: Personal finance and daily budget command center for Indonesian users managing daily cashflow, rekening/e-wallet balances, locked pockets, split bills, debts, and net worth, in a **Precision Personal Fintech (Minimalis Lega + Compact Padat)** style, dial `ENERGY 1 / RHYTHM 2 / MOTION 1`.

Dial: ENERGY 1 / RHYTHM 2 / MOTION 1

## 1. Design Read, Dials & Identity Motif

- **Dials**:
  - `ENERGY 1` (Calm & Restrained): Financial numbers deserve quiet authority without visual noise, marketing gradients, or decorative glow.
  - `RHYTHM 2` (Structured Hierarchy with Measured Breaks): Calm, generous breathing room on the primary Hero (*Sisa Jatah Hari Ini*) so the main figure is readable within 2 seconds, paired with compact, scannable rows and multi-metric strips in breakdowns to minimize vertical scrolling without omitting data.
  - `MOTION 1` (Functional Hover & State Feedback Only): Fast hover/focus transitions (<= 160ms), zero endless pulsing loops, and full motion suppression under `@media (prefers-reduced-motion: reduce)`.
- **Identity Motif**: Thin `1px` crisp architectural borders paired with strict right-aligned or tabular Rupiah figures (`font-variant-numeric: tabular-nums`) and one controlled emerald accent reserved strictly for primary actions and active navigation/safe status.

## 2. Purpose Decisions & One-Line Reasons (R-31)

- **Color Palette (2 Core Neutrals + 1 Controlled Accent)**: Warm mineral grey-white canvas (`#F7F8F6`) and crisp `#FFFFFF` cards in Light Mode, plus deep charcoal-pine canvas (`#111413`) and `#181D1B` cards in Dark Mode, avoid harsh pure-white/black glare while letting emerald `#0F766E` / `#14B8A6` signal primary CTAs and safe budget states unmistakably.
- **1px Borders Without Stacked Glassmorphism or Glows**: Flat matte surfaces with `1px` structural borders eliminate heavy drop shadows and multi-layer blur so stacked financial rows and drawers remain sharp and distraction-free.
- **Typography (`Plus Jakarta Sans` + Tabular Numerals)**: Geometric-humanist sans-serif balances friendly Indonesian copy with clean digit distinction, while mandatory `font-variant-numeric: tabular-nums` keeps Rp columns, decimal cents, and percentages vertically aligned across tables and lists.
- **Hero Surface Hierarchy**: A deep solid mineral-slate hero card (`#102A26` light / `#13211E` dark) isolates *Sisa Jatah Hari Ini* above secondary metrics so users see today's safe spend in under 2 seconds before scanning details.
- **Compact Metric Strips & Unified Category Breakdown**: Merging category allocations and spending into a single list removes duplicate scanning while keeping transaction counts (`15x`), progress bars, daily allowance, `%` share, and remaining balances visible on one glance.
- **Mobile Reflow (`1023px` and below)**: Collapsing multi-column grids into 1-2 columns with fixed `>= 44px` touch targets, `>= 16px` form controls (preventing iOS Safari auto-zoom), bottom navigation clear of safe areas, and top-anchored non-blocking mobile toasts prevents overlaps over drawer inputs (`Ke Rekening`) on `375x812` and `390x844` screens.
- **WCAG AA Verification (Verified via `.agents/skills/antislop-human/contrast-check.py`)**:
  - Light primary ink `#111815` on `#FFFFFF` = `18.02:1` PASS, on `#F7F8F6` = `16.92:1` PASS.
  - Light secondary ink `#414F49` on `#FFFFFF` = `8.61:1` PASS; muted ink `#55645D` on `#FFFFFF` = `6.24:1` PASS, on `#F7F8F6` = `5.85:1` PASS.
  - Light emerald CTA `#FFFFFF` on `#0F766E` = `5.47:1` PASS; soft accent `#0B5C56` on `#E6F4F1` = `6.93:1` PASS; control border `#7B8A82` on `#FFFFFF` = `3.62:1` PASS.
  - Light semantic pills: Safe `#0E6245` on `#EAF7F1` = `6.69:1` PASS; Warning `#854D0E` on `#FEF5E7` = `6.34:1` PASS; Deficit `#B42318` on `#FEECEB` = `5.76:1` PASS; Cutoff `#4E5D56` on `#ECEFED` = `6.00:1` PASS.
  - Dark primary ink `#ECF2EF` on `#181D1B` = `15.05:1` PASS, on `#111413` = `16.34:1` PASS.
  - Dark secondary ink `#B1C0B9` on `#181D1B` = `9.03:1` PASS; muted ink `#8DA097` on `#181D1B` = `6.18:1` PASS, on `#111413` = `6.71:1` PASS.
  - Dark emerald CTA `#062320` on `#14B8A6` = `6.65:1` PASS; accent ink `#2DD4BF` on `#181D1B` = `9.17:1` PASS; soft accent `#5EEAD4` on `#132E2B` = `9.77:1` PASS; control border `#6C7D76` on `#181D1B` = `3.93:1` PASS.
  - Dark semantic pills: Safe `#4ADE80` on `#142B22` = `8.62:1` PASS; Warning `#FBBF24` on `#2D2210` = `9.33:1` PASS; Deficit `#F87171` on `#331819` = `5.91:1` PASS; Cutoff `#A1B2AA` on `#222926` = `6.70:1` PASS.

## 3. Canonical CSS Custom Properties

```css
:root,
[data-theme="light"] {
  color-scheme: light;

  /* Core Neutral Surfaces */
  --bg-canvas: #F7F8F6;
  --bg-surface: #FFFFFF;
  --bg-surface-soft: #F0F3F0;
  --bg-surface-hover: #E8EDE9;
  --bg-elevated: #FFFFFF;
  --bg-sidebar: #FFFFFF;
  --bg-topbar: #F7F8F6;
  --bg-input: #FFFFFF;
  --bg-hero: #102A26;

  /* Core Ink Hierarchy */
  --text-primary: #111815;
  --text-secondary: #414F49;
  --text-muted: #55645D;
  --text-on-brand: #FFFFFF;
  --text-on-accent: #FFFFFF;
  --text-hero-muted: #C6DFDA;

  /* Controlled Emerald Accent */
  --brand-navy: #102A26;
  --brand-accent: #0F766E;
  --brand-accent-hover: #115E59;
  --brand-accent-text: #0F766E;
  --brand-accent-soft: #E6F4F1;
  --brand-accent-soft-text: #0B5C56;
  --brand-focus-ring: #0F766E;

  /* Crisp 1px Borders (No Blur Stacking or Glows) */
  --border-subtle: #DCE3DE;
  --border-strong: #C2CCC5;
  --border-control: #7B8A82;

  /* Elevation Markers (Dose-Capped for Drawer/Modal Only) */
  --shadow-xs: none;
  --shadow-sm: 0 1px 2px rgba(16, 42, 38, 0.05);
  --shadow-md: 0 10px 26px rgba(16, 42, 38, 0.10);
  --shadow-drawer: -8px 0 24px rgba(16, 42, 38, 0.14);

  /* Semantic Status Colors */
  --tone-green-text: #0E6245;
  --tone-green-bg: #EAF7F1;
  --tone-green-bar: #0F766E;

  --tone-teal-text: #0B5C56;
  --tone-teal-bg: #E6F4F1;
  --tone-teal-bar: #0F766E;

  --tone-yellow-text: #854D0E;
  --tone-yellow-bg: #FEF5E7;
  --tone-yellow-bar: #B45309;

  --tone-red-text: #B42318;
  --tone-red-bg: #FEECEB;
  --tone-red-bar: #C81E2B;

  --tone-amber-text: #854D0E;
  --tone-amber-bg: #FEF5E7;
  --tone-amber-bar: #B45309;

  --tone-neutral-text: #4E5D56;
  --tone-neutral-bg: #ECEFED;

  /* Charts */
  --chart-grid: #DCE3DE;
  --chart-axis: #55645D;
  --chart-line: #102A26;
  --chart-bar-primary: #0F766E;
  --chart-bar-secondary: #9CAEA5;
  --chart-crosshair: #102A26;
  --chart-tooltip-bg: #111815;
  --chart-tooltip-text: #FFFFFF;

  /* Radii, Typography & Compact Rhythm */
  --radius-sm: 8px;
  --radius-md: 12px;
  --radius-lg: 14px;
  --radius-pill: 999px;
  --font-sans: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --sidebar-width: 240px;
  --topbar-height: 58px;
  --mobile-nav-height: 62px;
  --target-size-desktop: 34px;
  --target-size-mobile: 44px;
  --motion-fast: 140ms;
}

[data-theme="dark"] {
  color-scheme: dark;

  /* Core Neutral Surfaces (Comfortable Mineral Charcoal-Pine) */
  --bg-canvas: #111413;
  --bg-surface: #181D1B;
  --bg-surface-soft: #1F2623;
  --bg-surface-hover: #262E2A;
  --bg-elevated: #232B28;
  --bg-sidebar: #141917;
  --bg-topbar: #111413;
  --bg-input: #141917;
  --bg-hero: #13211E;

  /* Core Ink Hierarchy */
  --text-primary: #ECF2EF;
  --text-secondary: #B1C0B9;
  --text-muted: #8DA097;
  --text-on-brand: #ECF2EF;
  --text-on-accent: #062320;
  --text-hero-muted: #A9C7C0;

  /* Controlled Emerald Accent */
  --brand-navy: #ECF2EF;
  --brand-accent: #14B8A6;
  --brand-accent-hover: #2DD4BF;
  --brand-accent-text: #2DD4BF;
  --brand-accent-soft: #132E2B;
  --brand-accent-soft-text: #5EEAD4;
  --brand-focus-ring: #2DD4BF;

  /* Crisp 1px Borders */
  --border-subtle: #2B3531;
  --border-strong: #3B4843;
  --border-control: #6C7D76;

  /* Elevation Markers */
  --shadow-xs: none;
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.25);
  --shadow-md: 0 12px 28px rgba(0, 0, 0, 0.45);
  --shadow-drawer: -10px 0 28px rgba(0, 0, 0, 0.52);

  /* Semantic Status Colors */
  --tone-green-text: #4ADE80;
  --tone-green-bg: #142B22;
  --tone-green-bar: #14B8A6;

  --tone-teal-text: #5EEAD4;
  --tone-teal-bg: #132E2B;
  --tone-teal-bar: #2DD4BF;

  --tone-yellow-text: #FBBF24;
  --tone-yellow-bg: #2D2210;
  --tone-yellow-bar: #F59E0B;

  --tone-red-text: #F87171;
  --tone-red-bg: #331819;
  --tone-red-bar: #EF4444;

  --tone-amber-text: #FBBF24;
  --tone-amber-bg: #2D2210;
  --tone-amber-bar: #F59E0B;

  --tone-neutral-text: #A1B2AA;
  --tone-neutral-bg: #222926;

  /* Charts */
  --chart-grid: #2B3531;
  --chart-axis: #8DA097;
  --chart-line: #5EEAD4;
  --chart-bar-primary: #14B8A6;
  --chart-bar-secondary: #485952;
  --chart-crosshair: #8DA097;
  --chart-tooltip-bg: #0D1110;
  --chart-tooltip-text: #ECF2EF;
}
```
