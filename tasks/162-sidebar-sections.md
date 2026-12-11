# 162 A sidebar people can find things in: sections that fold open, every module in it

Why (goal doc, blocker 3: the pilot dies if the line owner can't find things): the founder's feedback after using the app: "not the simplest app to work with", "so hard to navigate". Work orders, floor view, walkdown, reports, installed base and more exist but are only reachable through `also` routes or deep links. The sidebar has flat groups. Make every module one click from the sidebar, grouped into sections that fold open with a chevron, without making the sidebar long.

Own: `apps/web/components/shell/nav-items.ts`, `nav-items.test.ts`, `app-shell.tsx` (sidebar part only), `icons.tsx`, new `apps/web/components/shell/nav-section.tsx` and `nav-search.tsx` with tests, `tests/browser/specs/sidebar.spec.ts` (new). Part card fix: `apps/web/features/selection/selection-view.tsx`, `apps/web/features/parts/part-availability.tsx` and their tests. Update existing browser specs only where a selector must follow the new sidebar (navigation, personas, tidy-navigation, journeys).

## 1. Sections (decided; keep these names and this order)
Home stays on top, alone. Then:
- **Plant**: Plants and lines (`/lines`, also `/plants`), Machines (`/machines`), Floor view (`/floor`), Walkdown (`/walkdown`), HMI screens (`/hmi`), Voice notes (`/voice`)
- **Maintenance**: Work orders (`/work-orders`, also its sub-pages such as `/work-orders/stops`), Incidents (`/incidents`), My work (`/my-work`), Capture a fix (`/capture`)
- **Improve**: Review (badge), Alerts (badge), Reports (`/reports`), Use cases (`/use-cases`), ROI (`/roi`)
- **Parts**: Find a part (`/select`), Spares (`/spares`), Installed base (`/installed-base`, also `/devices`), Sourcing (`/sourcing`), Fixtures and brackets (`/cad`)
- **Data**: Add data (`/add-data`, also `/upload`, `/import`), Move from another system (`/migrate`)
- **Admin**: Settings (`/settings`), Admin (`/admin`: pilots, go-live, pipeline), IT review (`/it-review`)
Check every folder in `apps/web/app/` is either in a section, reachable from one (an `also`), or public/auth (`login`, `auth`, `invite`, `try`, `embed`, `onboard`, `onboarding`, `oem`, `design`, `workspace`, `me`). Add a unit test that fails if a new top-level route is in none of these.

## 2. Behavior
- Each section header is a button with a chevron (`aria-expanded`, `aria-controls`); clicking it folds the section open or shut. Enter/Space work.
- The section holding the current page is always open. Other sections remember their open/shut state per browser (`localStorage`, key `rl.nav.sections`, wrapped in try/catch).
- First visit defaults by persona: line owner opens Plant and Improve; maintenance manager and tech open Maintenance; admin opens Admin and Data. Use the existing persona from `persona-menu.tsx`.
- When a section is shut, its badges roll up to a count on the header.
- Collapsed sidebar (icon rail): one icon per section; clicking it opens a small flyout list of that section's modules. Escape closes it.
- A "Go to…" box at the top of the sidebar filters modules by name as you type (Enter opens the first match). `/` focuses it when focus is not in a text field.
- Phone: keep the bottom bar. "More" opens the same sections, folded.
- Focus mode (brief 141) still trims the list; it hides modules, not sections, and hides a section that ends up empty.
- No layout shift on load: render the stored state on the server render default, then apply it after mount without animating.

## 3. Part card fix (seen in Find a part)
One card showed "0 on shelf · lead time 2 wk" in the header, "Lead time 10 days" on the right, a green "Active" chip, and below it "Unknown · No confirmed record · None in stock: 10-day lead time". Two lead times and two statuses for the same part. Make the card read from one source each: one lead time (the most specific, with its source on hover), one lifecycle status (if unconfirmed, the header chip says "Unconfirmed", not "Active"). Add a test with that exact case.

## Tests
Unit tests for the section model, defaults, roll-up badges and the route-coverage test. Browser spec `sidebar.spec.ts` (mock project): sections fold and remember, the current section is open, Work orders is one click from Home, "Go to…" finds "Work orders", the collapsed rail flyout works, at 1440 and 390. Run the full mock suite in batches and fix what the new sidebar breaks.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/**`, `packages/**`, `apps/web/features/lines/tabs.ts`, `apps/web/lib/paths.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**`, and any file another brief owns (160: `scripts/public_proof/`, `apps/landing/proof.*`, `docs/public-proof*`; 161: `features/kpi-check/**`, the MES importer, input checks).

## Done means
Read `docs/goal-q1-2027.md` first. Tests first. Web tests, `npx tsc`, lint and the browser mock suite pass. Screenshots at 1440 and 390 (open, shut, collapsed rail, phone More) in the PR. No secret values anywhere. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
