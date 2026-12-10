# 155 Job brief before, job summary after: every stop, solved once

Why: the promise "every stop, solved once" only holds if the fix is captured without extra typing and found the next time. MaintainX writes a work-order brief before a job and a summary into the asset's knowledge base after; ours builds the brief from cited past fixes and files the confirmed summary in Line main. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/ai/src/ai/features/job_brief/**` (new), `services/api/src/api/routes/job_notes.py` (new), `packages/store/src/store/job_notes.py` (new), `db/migrations/0071_job_notes.sql` (new), `apps/web/features/job-notes/**` (new), tests under your own names.

- **Brief (before)**: for an open stop or work order, at most 5 lines: what this fault meant last time, the fixes that worked (with links), the part and its bin if one was swapped, the expected back-up time (brief 152 when merged), and the safety note if the machine has a LOTO procedure. Every line cites a record; no record, no line. Deterministic selection of records; AI only writes the sentences.
- **Summary (after)**: when a stop is closed, draft 2 to 4 sentences from the fix log, comments and parts used. The tech confirms or edits it in one tap; only a confirmed summary is filed to Line main (brief 121) under that machine and fault. Migration 0071 holds draft and confirmed summaries with who confirmed.
- Works on the floor app and phone width; Spanish when the user's locale is Spanish (brief 131).
- FakeLLM in tests; tests that a brief never cites a record it was not given and that unconfirmed summaries never reach Line main.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
