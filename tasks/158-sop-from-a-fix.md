# 158 SOP draft from a proven fix

Why: MaintainX drafts procedures from a title, photo or manual. Ours drafts from the plant's own fix that has worked more than once, so the steps are proven on that machine, and an engineer approves before it becomes an SOP (brief 95). Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/ai/src/ai/features/sop_from_fix/**` (new), `services/api/src/api/routes/sop_from_fix.py` (new), `apps/web/features/sop-from-fix/**` (new), tests under your own names. No migration (drafts use the existing SOP store as status draft; if it has no draft status, write an Integration note).

- **Candidates by rule**: the same fault on the same machine fixed the same way (same part or same confirmed summary, brief 155 when merged) at least 3 times in 6 months, and no SOP for that machine and fault yet. Shown as "Make this an SOP" on the machine's Line main entry.
- **Draft**: numbered steps built only from the cited fixes (their notes, parts, tools, times), the machine's LOTO procedure linked first when one exists, and the manual pages those fixes cited. Every step cites at least one fix; steps no fix supports are left out.
- **Approval**: an engineer edits and approves; only then is it a live SOP. Nothing is published automatically.
- FakeLLM in tests; tests for the candidate rule, citation per step, LOTO first, and no publish without approval.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
