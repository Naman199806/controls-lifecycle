# 152 Expected back-up time: the moment a stop starts, say when the line usually runs again

Why: at 2 a.m. the line owner's first question is "how long?". MaintainX's Smart Time Estimates predicts job length for planners from past work orders; we answer the line owner, at the stop, from the line's own history. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/rules/src/rules/back_up_time.py` (new) + tests, `services/api/src/api/routes/back_up_time.py` (new), `apps/web/features/back-up-time/**` (new), tests under your own names. No migration.

- **Rule**: for a stop on machine M with fault F, take that line's past closed stops with the same machine and fault (from the stop log, else the stops found in work orders, brief 149), most recent 20 within 12 months. Show the **median** minutes to running again and the range (25th to 75th percentile) with the count: "Usually running again in about 40 min (6 past stops, 25 to 55 min)."
- **Fallbacks, labelled**: fewer than 3 on machine + fault → same fault on any machine of the line → same machine any fault → "Not enough history yet." Never invent a number.
- **Explain**: an expandable list of the past stops used (date, minutes, what fixed it), each linking to its record.
- **Where it shows**: the open-stop card on the line cockpit, the incident page, the line owner phone digest (brief 129) and the troubleshoot header. Export a component; placing it on shared pages is an Integration note.
- Tests: median and quartiles on synthetic histories, every fallback, outliers kept but shown, no history.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
