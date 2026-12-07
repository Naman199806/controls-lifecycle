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
"Promote to components/ui" in the PR. Only brief 47 edits `components/ui/**`.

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
- A page that should have no chrome (sign-in) renders an element with `data-bare-page`.
- `/` is the overview dashboard (`components/dashboard/`). `/design` is the living gallery of every
  primitive and state: when you add or change a primitive, show it there.
- `toLifecycleStatus` and the status labels live in `components/ui/lifecycle.ts` (unit-tested) and
  are still exported from `primitives.tsx`.
- Sizes: `Button` md and `Input`/`Select` are 40px tall below `md` (tap targets), 36px from `md` up.
