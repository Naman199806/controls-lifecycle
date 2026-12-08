# 94 PM optimiser: preventive maintenance from real failure data (per line)

Why: PM schedules are set once from the OEM manual and never revisited, so plants over-maintain some machines and under-maintain the ones that fail. We tune them from evidence and tie fixes back to the PFMEA.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/rules/src/rules/reliability.py` (new: MTBF/MTTR, Weibull-lite (shape from failure intervals with a minimum-sample rule), PM interval recommendation with stated assumptions) + tests, `packages/rules/src/rules/pfmea.py` (new: severity/occurrence/detection, RPN and action priority per AIAG-VDA, linking failure modes to causes and controls) + tests, `packages/store/src/store/pm_plans.py` (new) + tests, `db/migrations/0029_pm_pfmea.sql` (tenant tables, RLS: pm_task, pm_recommendation, pfmea_item with links to incidents/problem reports), `services/api/src/api/routes/pm.py` (new) + tests, `packages/ai/src/ai/features/pm_tasks/**` (new) + tests, `apps/web/app/lines/[id]/pm/**`, `apps/web/features/pm/**` (new), `tests/e2e/test_pm_optimiser.py`, `docs/screenshots/94/**`.

- **Import PM tasks** from CMMS sync (brief 81) or CSV; AI extracts suggested PM tasks from manuals (review queue, cited page).
- **Recommendations**: per machine/task: keep, extend, shorten, add, remove, with the evidence (failure intervals, work orders, incidents, process drift) and the rule used; never auto-applied; accepted ones export back as a CSV for the CMMS (read-only toward the CMMS).
- **PFMEA link**: failure modes from incidents and approved 8D root causes (brief 89) propose PFMEA rows (occurrence updated from real data, detection from controls); action priority shown; engineers edit and approve. Export to XLSX in a standard layout.
- Honest limits shown: too few failures → "not enough data", no fake precision.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
