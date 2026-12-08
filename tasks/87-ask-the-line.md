# 87 Ask the line: one assistant across KPIs, faults, process, spares and proposals

Why: the brain of the AI line engineer. A manager asks "why was OEE down on Tuesday?" or "what should we fix first on line 3?" and gets a cited answer drawn from everything we hold about the line.

Own: `packages/ai/src/ai/features/line_assistant/**` (new) + tests, `services/api/src/api/routes/line_assistant.py` (new) + tests, `apps/web/app/lines/[id]/ask/**` (new), `apps/web/features/line-assistant/**` (new), `tests/e2e/test_line_assistant.py`, `docs/evals/line-assistant.md` (new), `docs/screenshots/87/**`.

- **Tools, not free chat** (call existing store/rules functions; do not change them): line KPIs and Pareto for a period (`rules.kpi`), downtime events with reasons, process flags (`rules.spc`), fault codes and troubleshooting for a machine (brief 73's tools), work orders, spares and lifecycle risk, open improvement proposals with payback (brief 78), robot alarms.
- **Answers**: short summary, then the evidence as a list where every number links to its source (KPI period, event ids, flag rule, work order). Numbers come only from tool results; the model may not compute new money figures (payback only from `rules.payback` outputs). When data is missing, say which import would answer it.
- **Guardrails**: read-only; never advises bypassing safety; never states a part is compatible (that is a rule verdict); refuses questions outside the tenant's data scope.
- **Evals**: 25 synthetic questions over the demo line with expected tool calls and must-cite sources; CI runs them with FakeLLM scripted tool use; a manual script for real models.
- **Web**: Ask page per line with suggested questions, answer with evidence chips, and "turn into a proposal" / "open troubleshoot" actions. Phone-friendly.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-18 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
