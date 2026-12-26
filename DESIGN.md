# Design System: Ergonomic Personal Finance Workspace

> Reading this as: Personal finance and daily budget command center for Indonesian users managing daily spending, wallets, routine bills, shared bills, debts, and net worth, in a **Calm Light Ergonomic Bento** style (Top Pill Navigation + 3-column summary desktop, Bottom Bar with central `+` action on mobile), dial `ENERGY 1 / RHYTHM 2 / MOTION 1`.

Dial: ENERGY 1 / RHYTHM 2 / MOTION 1

## 1. Design Read, Dials & Identity Motif

- **Dials**:
  - `ENERGY 1` (Calm & Restrained): Financial numbers need quiet readability over long sessions with zero decorative glow, neon accents, or marketing gradients.
  - `RHYTHM 2` (Structured Hierarchy with Measured Breaks): A spacious 3-column top summary pairs the primary daily safe-to-spend figure (*Boleh Belanja Hari Ini*) with a 2x2 metric cluster and the period spending pace chart, followed by tighter 2-column detail lists below.
  - `MOTION 1` (Functional Hover & State Feedback Only): Crisp hover and focus transitions (`<= 140ms`), zero endless pulsing loops, and full motion reduction under `@media (prefers-reduced-motion: reduce)`.
- **Identity Motif**: Warm mineral off-white canvas (`#F5F6F4`) with matte white cards framed by hairline borders (`1px solid #E4E8E5`), deep charcoal anchor pills (`#1C2120`) for active navigation and primary controls, strict `tabular-nums` alignment on every Rupiah amount/date/percentage, and a restrained two-tone semantic pair distinguishing **Harian** (Botanical Teal-Emerald `#0F766E`) from **Non-Harian** (Warm Terracotta `#C2410C` / `#D95D24`).
- **Explicit Exclusions**: Zero 3D debit/Visa card illustrations, zero pie or donut charts, zero `Order ID`/`Pending` template columns, zero blue-purple gradients, zero stacked glassmorphism blur, zero nested bordered boxes, and zero decorative emoji in UI chrome.

## 2. Purpose Decisions & One-Line Reasons (R-31)

- **Warm Mineral Canvas & Matte Surfaces**: Off-white `#F5F6F4` (light) and warm charcoal `#121514` (dark) cut glare and halation during long financial review sessions while keeping `#FFFFFF` / `#1A1F1D` cards clearly separated without heavy shadows.
- **Two-Tone Semantic Accent (Emerald vs Terracotta)**: Botanical Teal-Emerald represents **Harian** (daily budget, safe pace, primary highlight card), while Warm Terracotta represents **Non-Harian** (secondary category scope, chart second series, calendar pill), keeping active palette colors minimal and meaningful.
- **Dark Anchor Pill (`#1C2120` light / `#E8ECEA` dark)**: High-contrast active pill in the Top Pill Nav and `+ Catat` action creates a clear focal anchor without flooding the whole chrome with bright emerald.
- **Top Pill Navigation on Desktop (`>= 1024px`)**: Replacing the wide 240px left sidebar with a single clean horizontal header frees full width for the 3-column summary Bento and side-by-side statistical charts.
- **Bottom Bar with Central `+` FAB on Mobile (`<= 1023px`)**: Keeping primary navigation within thumb reach and elevating quick entry to the center button cuts friction when logging expenses on a phone (`>= 44px` tap targets, `16px` input font).
- **Typography (`Plus Jakarta Sans` + Tabular Numerals + Apple iOS HIG 6-Step Scale)**: Root `html { font-size: 100%; }` (`1rem = 16px`) anchors a strict 6-step scale with a `12px` floor and `28px` ceiling:
  - `--fs-hero`: `1.75rem` (**28px** desktop; `1.625rem` / **26px** mobile), `700`, `1.18`, `-0.025em` for primary hero figures (*Boleh Belanja Hari Ini*, *Total Keluar* analytics, Net Worth).
  - `--fs-title`: `1.25rem` (**20px** desktop; `1.125rem` / **18px** mobile), `700`, `1.25`, `-0.02em` for page `<h1>` titles and 4 KPI card numbers.
  - `--fs-headline`: `0.9375rem` (**15px**), `600`, `1.33`, `-0.01em` for card titles (`<h2>`).
  - `--fs-body`: `0.875rem` (**14px**), `500` (amounts `600`), `1.43` for list rows, categories, wallet amounts, and standard buttons.
  - `--fs-subhead`: `0.8125rem` (**13px**), `500`, `1.38` for KPI labels, subtitles, card links, and small buttons.
  - `--fs-caption`: `0.75rem` (**12px** minimum floor), `500`, `1.33` for metadata dates, badges, brief notes, and SVG chart labels.
- **Saku Terukur Geometric Brand Mark**: Solid `#0F766E` squircle containing two balanced capsules (`#F5F6F4` for Harian, `#CCFBF1` for Non-Harian) and one warm amber-gold dot (`#FBBF24`), exported cleanly as SVG, `apple-touch-icon.png` (180x180 solid RGB), `icon-192.png`, and `icon-512.png` with `manifest.webmanifest`.
- **Single-Line Card Headers & Selective Right Arrow**: Card headers align title and action on one baseline (`align-items: baseline`) using typographic right arrow (`→`) strictly as directional navigation links (`Analitik →`, `Lihat semua →`).
- **Measured Border Radii & Zero Nested Boxes**: `18px` on primary cards distinguishes major containers from `12px` inner inputs and `999px` reserved strictly for nav pills, filter pills, and status badges. Inside cards, list rows (`.bullet-row`, `.recent-tx-row`, `.top-tx-row`) use hairline bottom dividers rather than stacked bordered boxes.
- **Plain Everyday Indonesian Copy**: Zero statistical jargon or long dashes in visible UI text so users read natural phrases like *Boleh Belanja Hari Ini*, *Belanja normal/hari*, *Hari lonjakan*, *Perkiraan akhir periode*, *Perlu Dicek*, *Samakan dengan Bank*, and *Kunci Periode*.

## 3. WCAG AA Verification (Verified via `.agents/skills/antislop-human/contrast-check.py`)

### Brand Icon Mark (Saku Terukur)
- Top capsule `#F5F6F4` on `#0F766E` = `5.05:1` PASS.
- Bottom capsule `#CCFBF1` on `#0F766E` = `4.86:1` PASS.
- Accent dot `#FBBF24` on `#0F766E` = `3.28:1` PASS (non-text graphics >= `3:1`).

### Light Mode
- Primary text `#181B1A` on `#FFFFFF` = `17.35:1` PASS, on `#F5F6F4` = `16.00:1` PASS.
- Secondary text `#46504C` on `#FFFFFF` = `8.36:1` PASS, on `#F5F6F4` = `7.71:1` PASS.
- Muted text `#5D6A64` on `#FFFFFF` = `5.66:1` PASS, on `#F5F6F4` = `5.22:1` PASS.
- Dark anchor `#FFFFFF` on `#1C2120` = `16.31:1` PASS.
- Emerald CTA `#FFFFFF` on `#0F766E` = `5.47:1` PASS; hover `#FFFFFF` on `#115E59` = `7.58:1` PASS.
- Emerald highlight sub `#F0FDFA` on `#0F766E` = `5.25:1` PASS; soft text `#0B5C56` on `#E6F4F1` = `6.93:1` PASS.
- Terracotta text `#9A3412` on `#FFF2EB` = `6.66:1` PASS; `#C2410C` on `#FFFFFF` = `5.18:1` PASS; `#FFFFFF` on `#C2410C` = `5.18:1` PASS; chart bar `#D95D24` on `#FFFFFF` = `3.79:1` PASS (non-text 3:1).
- Brick Red text `#A62B1E` on `#FEECEB` = `6.17:1` PASS; `#C23B2B` on `#FFFFFF` = `5.31:1` PASS; `#FFFFFF` on `#C23B2B` = `5.31:1` PASS.
- Warning text `#854D0E` on `#FEF5E7` = `6.34:1` PASS; neutral badge `#46504C` on `#ECEFED` = `7.22:1` PASS.
- Control border `#75827C` on `#FFFFFF` = `4.01:1` PASS (non-text 3:1).

### Dark Mode
- Primary text `#E8ECEA` on `#1A1F1D` = `14.01:1` PASS, on `#121514` = `15.41:1` PASS.
- Secondary text `#B2C0BA` on `#1A1F1D` = `8.86:1` PASS.
- Muted text `#8FA199` on `#1A1F1D` = `6.14:1` PASS, on `#121514` = `6.76:1` PASS.
- Active pill `#121514` on `#E8ECEA` = `15.41:1` PASS.
- Emerald CTA `#062320` on `#14B8A6` = `6.65:1` PASS; accent text `#2DD4BF` on `#1A1F1D` = `8.97:1` PASS; soft `#5EEAD4` on `#132E2B` = `9.77:1` PASS.
- Emerald highlight `#FFFFFF` on `#115E59` = `7.58:1` PASS; sub `#D1FAE5` on `#115E59` = `6.69:1` PASS.
- Terracotta `#FB923C` on `#1A1F1D` = `7.38:1` PASS; soft `#FDBA74` on `#2E1D14` = `9.56:1` PASS; `#FB923C` on `#2E1D14` = `7.13:1` PASS.
- Brick Red `#F87171` on `#1A1F1D` = `6.04:1` PASS; soft `#FCA5A5` on `#33191A` = `8.55:1` PASS; `#F87171` on `#33191A` = `5.86:1` PASS.
- Warning `#FBBF24` on `#2D2210` = `9.33:1` PASS; neutral badge `#B2C0BA` on `#242B28` = `7.68:1` PASS.
- Control border `#6C7D76` on `#1A1F1D` = `3.84:1` PASS (non-text 3:1).

## 4. Canonical CSS Custom Properties

```css
:root,
[data-theme="light"] {
  color-scheme: light;

  --bg-canvas: #F5F6F4;
  --bg-surface: #FFFFFF;
  --bg-surface-soft: #EEF1EE;
  --bg-surface-hover: #E6EBE7;
  --bg-elevated: #FFFFFF;
  --bg-topbar: #F5F6F4;
  --bg-input: #FFFFFF;

  --text-primary: #181B1A;
  --text-secondary: #46504C;
  --text-muted: #5D6A64;
  --text-on-brand: #FFFFFF;
  --text-on-accent: #FFFFFF;
  --anchor-dark: #1C2120;
  --anchor-dark-hover: #2C3432;
  --text-on-anchor: #FFFFFF;

  --brand-navy: #1C2120;
  --brand-accent: #0F766E;
  --brand-accent-hover: #115E59;
  --brand-accent-text: #0F766E;
  --brand-accent-soft: #E6F4F1;
  --brand-accent-soft-text: #0B5C56;
  --brand-focus-ring: #0F766E;
  --highlight-card-bg: #0F766E;
  --highlight-card-text: #FFFFFF;
  --highlight-card-sub: #F0FDFA;

  --accent-terracotta: #C2410C;
  --accent-terracotta-bar: #D95D24;
  --accent-terracotta-soft: #FFF2EB;
  --accent-terracotta-text: #9A3412;

  --border-subtle: #E4E8E5;
  --border-strong: #CBD3CD;
  --border-control: #75827C;

  --shadow-xs: none;
  --shadow-sm: 0 1px 2px rgba(24, 27, 26, 0.05);
  --shadow-md: 0 10px 26px rgba(24, 27, 26, 0.10);
  --shadow-drawer: -8px 0 24px rgba(24, 27, 26, 0.12);

  --tone-green-text: #0B5C56;
  --tone-green-bg: #E6F4F1;
  --tone-green-bar: #0F766E;

  --tone-teal-text: #0B5C56;
  --tone-teal-bg: #E6F4F1;
  --tone-teal-bar: #0F766E;

  --tone-yellow-text: #854D0E;
  --tone-yellow-bg: #FEF5E7;
  --tone-yellow-bar: #B45309;

  --tone-red-text: #A62B1E;
  --tone-red-bg: #FEECEB;
  --tone-red-bar: #C23B2B;

  --tone-amber-text: #9A3412;
  --tone-amber-bg: #FFF2EB;
  --tone-amber-bar: #D95D24;

  --tone-neutral-text: #46504C;
  --tone-neutral-bg: #ECEFED;

  --chart-grid: #E4E8E5;
  --chart-axis: #5D6A64;
  --chart-daily: #0F766E;
  --chart-daily-soft: #99D5CE;
  --chart-terracotta: #D95D24;
  --chart-spike: #C23B2B;
  --chart-ideal: #5D6A64;
  --chart-income: #1C2120;
  --chart-line: #1C2120;
  --chart-bar-primary: #0F766E;
  --chart-bar-secondary: #9CAEA5;
  --chart-crosshair: #1C2120;
  --chart-tooltip-bg: #181B1A;
  --chart-tooltip-text: #FFFFFF;

  --fs-caption: 0.75rem;
  --fs-subhead: 0.8125rem;
  --fs-body: 0.875rem;
  --fs-headline: 0.9375rem;
  --fs-title: 1.25rem;
  --fs-hero: 1.75rem;

  --radius-sm: 10px;
  --radius-md: 12px;
  --radius-lg: 18px;
  --radius-pill: 999px;
  --font-sans: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --topbar-height: 68px;
  --mobile-nav-height: 64px;
  --target-size-desktop: 36px;
  --target-size-mobile: 44px;
  --motion-fast: 140ms;
}

@media (max-width: 1023px) {
  :root,
  [data-theme="light"],
  [data-theme="dark"] {
    --fs-title: 1.125rem;
    --fs-hero: 1.625rem;
    --topbar-height: 52px;
  }
}

[data-theme="dark"] {
  color-scheme: dark;

  --bg-canvas: #121514;
  --bg-surface: #1A1F1D;
  --bg-surface-soft: #222826;
  --bg-surface-hover: #2A322F;
  --bg-elevated: #232A27;
  --bg-topbar: #121514;
  --bg-input: #151918;

  --text-primary: #E8ECEA;
  --text-secondary: #B2C0BA;
  --text-muted: #8FA199;
  --text-on-brand: #E8ECEA;
  --text-on-accent: #062320;
  --anchor-dark: #E8ECEA;
  --anchor-dark-hover: #D3DDD8;
  --text-on-anchor: #121514;

  --brand-navy: #E8ECEA;
  --brand-accent: #14B8A6;
  --brand-accent-hover: #2DD4BF;
  --brand-accent-text: #2DD4BF;
  --brand-accent-soft: #132E2B;
  --brand-accent-soft-text: #5EEAD4;
  --brand-focus-ring: #2DD4BF;
  --highlight-card-bg: #115E59;
  --highlight-card-text: #FFFFFF;
  --highlight-card-sub: #D1FAE5;

  --accent-terracotta: #FB923C;
  --accent-terracotta-bar: #FB923C;
  --accent-terracotta-soft: #2E1D14;
  --accent-terracotta-text: #FDBA74;

  --border-subtle: #2A322F;
  --border-strong: #3B4641;
  --border-control: #6C7D76;

  --shadow-xs: none;
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.28);
  --shadow-md: 0 12px 28px rgba(0, 0, 0, 0.45);
  --shadow-drawer: -10px 0 28px rgba(0, 0, 0, 0.52);

  --tone-green-text: #5EEAD4;
  --tone-green-bg: #132E2B;
  --tone-green-bar: #14B8A6;

  --tone-teal-text: #5EEAD4;
  --tone-teal-bg: #132E2B;
  --tone-teal-bar: #2DD4BF;

  --tone-yellow-text: #FBBF24;
  --tone-yellow-bg: #2D2210;
  --tone-yellow-bar: #F59E0B;

  --tone-red-text: #FCA5A5;
  --tone-red-bg: #33191A;
  --tone-red-bar: #F87171;

  --tone-amber-text: #FDBA74;
  --tone-amber-bg: #2E1D14;
  --tone-amber-bar: #FB923C;

  --tone-neutral-text: #B2C0BA;
  --tone-neutral-bg: #242B28;

  --chart-grid: #2A322F;
  --chart-axis: #8FA199;
  --chart-daily: #14B8A6;
  --chart-daily-soft: #1C4E48;
  --chart-terracotta: #FB923C;
  --chart-spike: #F87171;
  --chart-ideal: #8FA199;
  --chart-income: #E8ECEA;
  --chart-line: #5EEAD4;
  --chart-bar-primary: #14B8A6;
  --chart-bar-secondary: #485952;
  --chart-crosshair: #8FA199;
  --chart-tooltip-bg: #0D1110;
  --chart-tooltip-text: #E8ECEA;
}
```
