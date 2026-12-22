# Racklore design system

Who uses this: controls engineers, maintenance planners and plant managers, often on a shop-floor PC, a
laptop on a cart, or a phone during a walkdown. They scan dense lists of parts and need to see risk fast.

**Direction: calm industrial.** Quiet neutral surfaces, dense but readable tables, one warm accent
(signal amber) used sparingly, and lifecycle status colors that carry the meaning. No gradients, no
illustrations as decoration, no glassmorphism. It should look like a serious tool a plant would trust.

## Tokens (`apps/web/app/globals.css`)
Use semantic Tailwind names only. Raw palette classes (`slate-500`, `red-600`) are not allowed in new code.

| Purpose | Classes |
|---|---|
| Page / card / inset | `bg-canvas`, `bg-surface`, `bg-surface-sunken` |
| Text | `text-ink`, `text-ink-muted`, `text-ink-faint` |
| Borders | `border-line`, `border-line-strong` |
| Accent (primary action, focus, active nav, one highlight per screen) | `bg-accent`, `text-accent-strong`, `bg-accent-soft` |
| Lifecycle | `status-active`, `status-mature`, `status-eol`, `status-discontinued`, `status-unknown` (+ `-soft`) |
| Feedback | `danger`, `success`, `info` (+ `-soft`) |
| Shape | `rounded-md` controls, `rounded-lg` cards, `shadow-card`, `shadow-pop` for menus/drawers |

Type: Inter (UI) and JetBrains Mono (catalog numbers, IDs, firmware, IP addresses), self-hosted.
Base size 14px. Page title `text-xl font-semibold`, section title `text-sm font-semibold`,
table header `text-xs uppercase tracking-wide text-ink-muted`. Numbers are tabular.

Spacing: 4px grid. Card padding `px-4 py-3`. Gap between cards `gap-4`. Page content max width 1400px.

## Primitives (`components/ui/primitives.tsx`)
`Button` / `ButtonLink` (primary, secondary, ghost, danger; sm, md), `Card` + `CardHeader`, `PageHeader`,
`StatusPill` + `toLifecycleStatus`, `Badge`, `CatalogNo`, `Stat`, `Table`/`Th`/`Td`, `Input`, `Select`,
`Field`, `EmptyState`, `Skeleton`, `cx`. Existing helpers stay: `Breadcrumbs`, `ErrorNotice`, `JobProgress`,
`CopyOnce`, `ErrorBoundary`.

If a screen needs something missing, build it inside your feature folder and list it under
"Promote to components/ui" in the PR. Only brief 47 edits `components/ui/**` (brief 143 added `page-parts.tsx`: `PageQuestion`, `Answer`, `KeyNumber(s)`,
`Details`, `Chip`, `StatusDot`; a `group` heading item for `Menu`; and the grouped `more` menu on `SectionNav`).

## Patterns
- **Every list has four states:** loading (Skeleton rows, not a spinner), empty (EmptyState that says what
  this is and the one action to fill it), error (ErrorNotice with request ID), and data.
- **Risk first.** Where devices are listed, sort by risk by default and show the StatusPill in the first
  visible columns. Counts of End of Life / Discontinued appear as `Stat` tiles above the list.
- **Catalog numbers are always `CatalogNo`** (mono). Vendor names in full ("Rockwell Automation").
- **Trust labels (hard rule).** A rules-engine verdict shows "Rule verdict" plus its cited source. Anything
  from AI is labelled "AI suggestion · needs review" with the source link and confidence. The UI never
  says an AI result is compatible or safe to install.
- **Read-only toward plants.** No button may suggest it writes to a PLC, MES or CMMS.
- **Mobile.** Every page works at 390px wide. Tables become stacked cards below `md`. Tap targets ≥ 40px.
- **Accessibility.** Visible focus ring (accent), color is never the only signal (pill has text), labels
  on every input, contrast AA.
- **Copy.** Sentence case, plain words, no exclamation marks. Buttons are verbs ("Upload file", "Confirm").

## Screenshots in PRs
Each UI PR adds PNGs under `docs/screenshots/<brief-number>/` at 1440×900 and 390×844, taken from
`npm run build && npm start` in mock mode (no API or Supabase env). Embed them in the PR body.

## App shell (brief 47)
- `components/shell/app-shell.tsx` wraps every page (from `app/layout.tsx`): dark left sidebar
  (`bg-sidebar`) with the wordmark, nav, company picker and account menu. Below `md` it is a top bar
  with a slide-out drawer (Escape or a link closes it). Nav items and active-route matching live in
  `components/shell/nav-items.ts`; the active item gets an accent bar and accent icon.
- The Review item shows the pending review count (`features/review/api` `listPending`).
- A page that should have no chrome (sign-in) renders an element with `data-bare-page` and puts `<BarePage />` (`components/shell/bare-page`) inside it.
- `/` is the overview dashboard (`components/dashboard/`). `/design` is the living gallery of every
  primitive and state: when you add or change a primitive, show it there.
- `toLifecycleStatus` and the status labels live in `components/ui/lifecycle.ts` (unit-tested) and
  are still exported from `primitives.tsx`.
- Sizes: `Button` md and `Input`/`Select` are 40px tall below `md` (tap targets), 36px from `md` up.

## Tidy pages (brief 143)
A line owner should understand any page in five seconds. These rules hold on every page in `docs/page-audit.md`
and on every new page. The pieces are in `components/ui/page-parts.tsx`; `/design` will show them once the
gallery is updated (integration note in the brief 143 PR).

**Same order on every page.**
1. `PageQuestion`: the one question the page answers, as the `h1` ("How is Filler line 1 doing this week?"),
   with the line or machine it is about above it. One primary action beside it; secondary actions in one
   `Menu` ("More actions").
2. The tabs (`LineTabs`, `MachineTabs`) when the page belongs to a line or machine.
3. `Answer`: the answer first, in one sentence or one number with its unit and period
   ("212 minutes lost to stops this week, down from 386 in the baseline week"). Says where the number comes from.
4. `KeyNumbers` with at most three `KeyNumber` tiles above the fold, each with unit, period and the change
   against the baseline. `KeyNumbers` drops a fourth tile rather than render it.
5. The main list.
6. `Details` ("Show details", closed by default) for everything else: secondary charts, roll-ups, settings.

**Rules.**
- At most three key numbers above the fold. Everything else under "Show details" or a tab.
- One primary action per page. Secondary actions in a menu.
- Plain words. No internal terms in titles or labels ("proposal", "extraction", "ingest", "hub"): say what it is
  for the person ("Ideas to improve", "Upload PLC project", "Stops").
- Empty states say what to do next and link to it ("No open stops. Log a stop").
- Badges only where they change what someone does (a stop is red; a count above zero). No zero badges.
- Status is a dot plus words (`StatusDot`): colour is never the only signal.
- Filters are `Chip`s (toggle buttons with `aria-pressed` and the count you get by tapping).

## Hierarchy and tabs (brief 143)
Everything sits in one hierarchy: **Plant › Line › Machine › Component**. The shell's context bar shows it on
plant, line and machine pages; a record page outside those URLs (a stop, a work order, a part) shows the chain it
belongs to with `RecordChain` (`features/lines/record-chain.tsx`), every level a link up.

- **Line: four tabs**, Overview · Equipment · Work · Improve (`features/lines/tabs.ts`). Overview is the answer;
  Equipment is the machine tree with the selected machine beside it (list and detail side by side, stacked on a
  phone); Work is one list of stops, work orders, PMs due and actions with chips; Improve holds KPIs and losses,
  projects and changes as pills.
- **Machine: three tabs**, Now · Parts and documents · History (`features/machines/tabs.ts`).
- **Everything else is under one grouped "More" menu** at the end of the tab row (`SectionNav` `more`). On a page
  from that menu the More tab is active and names the page ("More · Shift report"). Nothing is removed: every old
  URL still opens.
- A page belongs to exactly one tab or More item; `features/machines/tabs.test.ts` checks every route in `app/`.
- Where we differ from a CMMS on purpose: line first (the line owner's question leads), answers inline with their
  sources, and read-only toward the plant's systems.

## Brief 248: the system, explicit
**Direction (unslop).** Product: a lifecycle and downtime tool for plant controls teams. Character: calm, exact,
shop-floor practical. World: instrument panels and the andon board. Signature: the andon status stripe.

**Scales** (all in `apps/web/app/globals.css`; names are stable, add never rename):
- Spacing: 4-pt (`p-1` = 4px). Off-grid values (`p-[13px]`) fail lint.
- Type: six steps `text-xs` (12) `text-sm` (14) `text-base` (16) `text-lg` (18) `text-xl` (20) `text-2xl` (24); figures are tabular.
- Radius: `rounded-sm`, `rounded-md` (controls), `rounded-lg` (cards); `rounded-full` for pills and dots.
- Elevation: `shadow-card` (resting), `shadow-pop` (menus, dialogs).
- Colour roles: `ink`, `ink-muted`, `ink-faint`, `surface`, `canvas`, `line`, `accent`, `focus`, and status `status-running`,
  `status-stopped`, `status-idle`, `status-warning`, `status-unknown` (+ `-soft`), shared with the andon stripe
  (`andon-run|warn|stop|idle`). Dark: set `data-theme="dark"` on an element; same names, new values.
- Contrast: `components/ui/tokens.test.ts` checks every text pair at 4.5:1 and focus, status and strong borders at 3:1, light and dark.

**Density.** `data-density="compact"` on `<html>` (saved per person in `localStorage` key `cl.density.v1`, applied by
`PageHeader`) tightens `Th`/`Td` and lists from `md` up through `--cell-y` / `--list-y`. Phones never change.
`DensitySwitch` (`components/ui/density.tsx`) is the control.

**Page anatomy.** One `PageHeader`: title, one-line why, primary action on the right. Breadcrumbs come from the context bar (brief 231).

**Lint** (`apps/web/eslint/`): raw hex, arbitrary spacing/size values, off-scale font sizes, emoji, gradients and uppercase
tracked labels fail `npm run lint`. Existing violations are capped per file in `eslint/allowlist.json` (baseline 2026-12-17).
The cap only goes down: fix a file, then `node eslint/baseline.mjs`. A unit test fails if a cap is higher than the count.

**Style guide.** `/design` (admins) shows every primitive in light and dark with copy-ready usage and do/don't. New primitive: add an entry in `app/design/primitive-guide.tsx`.
