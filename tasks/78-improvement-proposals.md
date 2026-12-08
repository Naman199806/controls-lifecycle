# 78 Improvement and automation proposals with cost and payback

Why: the line engineer must say what to fix or automate next, short and long term, with the money. Starts after brief 75 (production_events, rules.kpi) is on main.

Own: `packages/rules/src/rules/payback.py` (new, deterministic) + tests, `packages/ai/src/ai/features/proposals/**` (new) + tests, `packages/store/src/store/proposals.py` (new) + tests,
`db/migrations/0021_improvement_proposals.sql` (tenant table, RLS: proposal per line/machine, horizon short|long, status draft|accepted|rejected|done, inputs JSON, calculator version, sources), `services/api/src/api/routes/proposals.py` (new) + tests,
`apps/web/app/lines/[id]/proposals/**` (new), `apps/web/features/proposals/**` (new), `tests/e2e/test_proposals.py`, `docs/screenshots/78/**`.

- **Inputs**: top losses from `rules.kpi` (Pareto by reason and machine), machine context (parts, lifecycle, spares), work-order history, process drift flags when present.
- **AI proposes** for each top loss 2-3 options tagged short-term (fix, spare, PM change, poka-yoke) or long-term (retrofit, automation, redesign), each with what to do, why, risks, and cited evidence (loss data, work orders, manual pages). It never states the money numbers.
- **`rules.payback` decides the money**: one-time cost (parts, labour, downtime to install), recovered minutes per week from the loss data, value per minute (plant-entered: contribution margin per unit x units per minute, or a flat rate), labour hours freed, simple payback months and 3-year net. Every input shown and editable; ranges (low/high) when the cost is an estimate. Calculator version stored with the proposal.
- People accept or reject; accepted ones can become work orders (existing work-order store). Status history kept.
- **Web**: proposals page per line (cards: loss it attacks, options with short/long badge, payback table, sources), dashboard tile "Top opportunity". Mock data.
- Honest wording: "estimated", inputs visible, no guarantees.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 or wave-17 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
