# 142 Founder pipeline: conversations to letters to pilots, in one place

Why (goal doc, blocker 5; investor call Dec 9: "LOIs from plant managers", "reach out to managers"): Naman is about to contact many plant managers, maintenance leads and manufacturing groups. Letters of intent (brief 135), pilots (brief 116) and case studies (brief 136) each have their own screen, but nothing tracks who was contacted, what was said and what comes next, and the deck's traction numbers are typed by hand.

Own: `apps/web/app/admin/pipeline/**` (new), `apps/web/features/pipeline/**` (new), `services/api/src/api/routes/pipeline.py` (new), `packages/store/src/store/pipeline.py` (new), `db/migrations/0065_pipeline.sql` (new), tests under your own names.

- **Platform-admin only** (Naman), like `/admin/design-partners`. Not visible to plant users.
- **Prospects**: organisation, type (plant, manufacturing group such as an MEP centre or SME/ISA chapter, integrator, investor-intro), person and role, city/state, source, notes. Stages: contacted → conversation held → LOI sent → LOI signed → pilot live → case study approved, plus "not now" with a reason.
- **Each prospect links** to its LOI (135), pilot plan (116) and case study (136) when they exist, and its stage moves forward automatically when those change (LOI signed, pilot clock started, case study approved).
- **Next action and date** per prospect; a "due this week" list at the top.
- **Counts for the deck**: conversations held, LOIs sent, LOIs signed, pilots live, case studies approved, with a "copy for the deck" button that copies one plain line per count. Numbers come only from records, never typed.
- **Import and export CSV** so Naman can bring a list from a spreadsheet.
- **No sending**: Racklore never emails or messages anyone. An optional AI draft of a short first message per prospect, shown for Naman to copy, never sent, using only what is in the record.
- Tests: stage rules, auto-advance from LOI/pilot/case-study changes, counts, CSV round-trip, admin-only access.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
