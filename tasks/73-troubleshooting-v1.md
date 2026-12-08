# 73 Troubleshooting v1: fault codes + "ask about this machine"

Why: daily use. A technician at a stopped machine needs the fault meaning, likely causes, the fix steps from the manual, and what fixed it last time.

Own: `packages/parser/src/parser/documents/fault_codes.py` (new) + tests, `packages/ai/src/ai/features/troubleshoot/**` (new) + tests, `packages/store/src/store/fault_codes.py` (new) + tests,
`db/migrations/0017_fault_codes.sql` (tenant table, RLS; rows link machine/model, code, meaning, causes, remedy, manual page, quote), `services/api/src/api/routes/troubleshoot.py` (new) + tests,
`services/worker/src/worker/jobs_troubleshoot.py` (new), `apps/web/features/troubleshoot/**` (new), `apps/web/app/machines/[id]/troubleshoot/**` (new), `tests/e2e/test_troubleshoot.py`, `docs/evals/troubleshoot.md` (new), `docs/screenshots/73/**`.

- **Fault-code library**: extract alarm/fault tables from uploaded manuals (deterministic table detection first, AI only for messy pages), each row with page number + quoted line, into the review queue (new source/target pair; list it under Integration notes for the unified review). Job kind `extract_fault_codes`.
- **Assistant with tools, not free chat**: tools = search this machine's manuals (page-cited passages), look up fault code, get machine context (model, firmware, parts, lifecycle, spares), find similar past work orders, explain PLC routine (existing logic analysis). Every claim cites a source; when sources don't cover it, say so.
- **Answer shape**: likely causes ranked, checks to do first, fix steps from the manual, parts that may be needed with lifecycle status and spares on shelf (this is our edge), and "last time this happened" from work orders.
- **Safety guardrails (tested)**: never advise bypassing guards, interlocks or safety circuits; lockout/tagout reminder before any hands-on step; refuse anything that writes to a controller; flag high-voltage and stored-energy hazards.
- **Evals**: 30 synthetic fault scenarios with expected citations and must-include safety lines; CI runs them with FakeLLM scripted answers to test the pipeline; a manual script runs them on a real model.
- **Web**: Troubleshoot tab on the machine page: fault code box + free question, answer with citations and the parts panel, phone-first layout.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
