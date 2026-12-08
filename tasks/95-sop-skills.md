# 95 SOPs, one-point lessons and the skills matrix (per line)

Why: every solved incident is know-how that leaves with the person who fixed it. Turn fixes into short procedures with photos, and know who on the line can fix what.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/ai/src/ai/features/sop/**` (new) + tests, `packages/rules/src/rules/sop.py` (new: structure checks: hazard + LOTO step before hands-on steps, PPE, tools, verification step) + tests, `packages/store/src/store/sops.py` (new) + tests, `db/migrations/0030_sops_skills.sql` (tenant tables, RLS: sop with versions + approval, opl, skill, person_skill with level 0-4 and evidence, sign-offs), `services/api/src/api/routes/sops.py` (new) + tests, `apps/web/app/lines/[id]/sops/**`, `apps/web/app/lines/[id]/skills/**`, `apps/web/features/sops/**` (new), `tests/e2e/test_sop_skills.py`, `docs/screenshots/95/**`.

- **From incident to SOP**: one click on a resolved incident or approved 8D drafts an SOP (steps, photos from the timeline, tools, parts with availability, cautions) or a one-point lesson (single page, one picture, one key point); cites events; a person edits and approves; versions kept; PDF/print and phone view.
- **Safety checks** (rules.sop, deterministic, tested): no approval without hazards listed, LOTO before any hands-on step, PPE, and a verification step. Never writes steps that bypass guards or interlocks.
- **Skills matrix per line**: skills derived from machines and fault codes; levels 0-4 (aware → can teach); evidence from incidents fixed and SOP sign-offs; gaps highlighted (a machine nobody on nights can fix). Supervisors confirm levels; nothing is auto-promoted.
- Troubleshoot and the HMI view link to the matching SOP for a fault code (Integration notes).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
