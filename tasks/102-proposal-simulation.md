# 102 Simulate improvement proposals before spending money (per line)

Why: "this fix lifts line OEE from 62% to 66%" convinces a plant manager; "estimated payback" alone does not. Simulate the line with its own data before anyone buys anything.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/rules/src/rules/line_sim.py` (new: deterministic discrete-event or flow model of the line from machine cycle times, stop distributions (from downtime_event), buffers and scrap; seeded Monte Carlo with confidence ranges) + tests, `services/api/src/api/routes/line_sim.py` (new) + tests, `packages/store/src/store/line_models.py` (new) + tests, `db/migrations/0036_line_models.sql` (tenant tables, RLS: line_model (machine order, buffers, cycle times, editable), sim_run with inputs/outputs/seed/version), `apps/web/app/lines/[id]/simulate/**`, `apps/web/features/line-sim/**` (new), `tests/e2e/test_line_sim.py`, `docs/line-sim.md`, `docs/screenshots/102/**`.

- **Line model** built from what we have (machine order, ideal cycle times from production data, stop frequency/duration per machine by reason, scrap rates); the engineer edits buffers and anything missing. Validation: replaying last month must reproduce actual OEE within a stated tolerance, else the model is flagged "not calibrated".
- **What-if**: apply a proposal (brief 78) as model changes (remove a stop reason by X%, faster cycle, bigger buffer, second machine) and get OEE, throughput, and bottleneck shift with P10-P90 ranges; feeds recovered minutes into rules.payback instead of the guess.
- **Bottleneck view**: which machine limits the line now and after the change.
- Deterministic and reproducible (seed + model version stored); no AI in the numbers; AI may explain results in words citing the outputs.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
