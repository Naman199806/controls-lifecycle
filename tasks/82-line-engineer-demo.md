# 82 Demo story: the AI line engineer, end to end

Why: investors and plant managers should see one connected story on the demo site: a downtime loss, the machine behind it, the fault and fix from the manual, the drifting parameter, the spare on the shelf, and the proposed fix with payback.

Own: `apps/web/features/tour/**`, `tests/browser/specs/tour.demo.spec.ts`, `apps/web/features/demo/**` (new: one coherent mock data set used by the mock modes of kpis, troubleshoot, process, robots), the mock files of those features (`apps/web/features/{kpis,troubleshoot,process,robots}/mock*.ts`) only to point them at the shared demo data, `docs/demo-script.md` (new), `docs/screenshots/82/**`.

- **One demo line** (the existing demo plant): filler line with a FANUC robot cell, a capper with a drifting torque parameter, and a downtime Pareto where "capper jam" is the top loss. Robot alarms, work orders, fault codes and process samples agree with each other (same machine names, same times).
- **Tour v2** (keeps v1 mechanics, accessibility and the 390px sheet): 1 line KPIs (OEE, top loss) → 2 the machine behind the loss → 3 Troubleshoot: fault code with manual page and "last time this happened" → 4 Process: torque drifting, Nelson rule cited → 5 Spares and lifecycle for the part the fix needs → 6 Review: AI suggestions need a person → 7 Share a report. Step 8 (proposal with payback) appears only when the proposals page exists (feature-detect the route; brief 78 is in flight).
- **Script**: `docs/demo-script.md`, a 3-minute talk track matching the tour, plain language, no invented customer numbers.
- Browser spec covers the new steps; screenshots for the PR.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 or wave-17 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
