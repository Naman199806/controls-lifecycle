# 239 Fast, and never a dead end

Why: since 230–234, every page waits for the access check before it renders. Several new pages (Me, My lines, plant hub, department pages, org, KPI library) have blank or unhelpful states for a new plant with no data. A first-time line owner should never hit a spinner over 1.5 s or an empty box with no next step.

Own: `features/access/page-guard.tsx` (performance only, not rules), new `features/empty-states/**`, `components/ui/skeleton.tsx`, a perf budget spec `tests/browser/specs/perf-budget.spec.ts`, and the empty and loading states of the pages listed below. Don't change page logic.

1. **Access check without a wait:** cache the viewer's access (`/access/me`) for the session and render the page shell immediately. Only gated content waits. Prefetch access for sidebar links on hover.
2. **Budgets,** tested on the mock build with CPU throttled ×4: Home, Me, My lines, plant hub, a line page and the tickets list show useful content within 1.5 s and settle within 3 s. Fail the spec above budget and print the slowest requests.
3. **Skeletons, not spinners:** shaped placeholders that match each page's layout. No layout jump when data arrives (measure CLS < 0.1).
4. **Empty states with a next step** for a plant with no data: each one says what's missing, why it matters, and has one button for the next action, such as "Connect your first line", "Import your org", "Tag yesterday's stops", "Set a goal" or "Start from a template". Respect access: no button for an action the viewer can't do; name who can do it instead.
5. **Error states:** with the server unreachable, every page shows a short message and a retry, with cached data marked as such. Never a stack trace.
6. **Audit:** extend the crawl to fail on any page that renders nothing in `main` after 5 s, for each persona.

Done means: tests, tsc, the perf budget spec and your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
