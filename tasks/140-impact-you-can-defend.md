# 140 Impact you can defend: one rule for "downtime minutes recovered"

Why (goal doc, blocker 3; investor call Dec 9: "be specific about the problem: efficiency, revenue"): MTTR, repeat stops and recovered minutes are computed in more than one place (pilot report 107, pilot results 116, project impact 124, case study 136, ROI 134). A plant manager or investor will ask "how did you get this number?" and we need one answer that is the same everywhere.

Own: `packages/rules/src/rules/impact.py` (new), `packages/rules/tests/test_impact.py` (new), `apps/web/features/impact/**` (new, an explainer component), `docs/impact-method.md` (new), and the call sites you switch over (list them in the PR).

- First, audit: find every place that computes MTTR, repeat stops, downtime minutes or recovered minutes. List them in the PR with what each does differently.
- **`rules.impact`**: one deterministic module. Inputs: the line's stops (start, end, machine, fault code) and work orders for a baseline window and a pilot window. Outputs: MTTR before and after, repeat-stop count before and after (same fault, same machine, within 14 days), downtime minutes recovered per month, and dollars only if the plant gave its own cost per minute (otherwise a public benchmark, labelled as such, with source).
- **Comparability checks**, shown with the result, never hidden: minimum sample (fewer than 10 stops in either window says "too few stops to compare"), windows of equal length, a big change in run hours or production volume between windows flagged, stops with missing end times excluded and counted.
- Every number carries how it was computed: formula, the windows, counts in and out. `docs/impact-method.md` explains it in plain English a plant manager can check with a calculator.
- Switch the pilot results report, the case study builder and project impact to `rules.impact`. Golden vectors in a JSON fixture so web and Python agree.
- An explainer component ("How we got this number") that any page showing the impact can open.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
