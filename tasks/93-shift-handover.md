# 93 Shift handover and daily meeting autopilot (per line)

Why: the module people open every shift. Today shift reports are written from memory and the morning meeting runs on a whiteboard. We build both from data we already hold.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/rules/src/rules/shift.py` (new: shift windows from a line calendar, SQDC roll-ups, red/green rules) + tests, `packages/ai/src/ai/features/shift_report/**` (new) + tests, `packages/store/src/store/shifts.py` (new) + tests, `db/migrations/0028_shifts.sql` (tenant tables, RLS: line_shift_calendar, shift_report with sections JSON + edits + sign-off, meeting_action), `services/api/src/api/routes/shifts.py` (new) + tests, `apps/web/app/lines/[id]/shift/**`, `apps/web/app/lines/[id]/meeting/**`, `apps/web/features/shift/**` (new), `tests/e2e/test_shift_handover.py`, `docs/screenshots/93/**`.

- **Shift report** auto-built at shift end (and on demand): output vs plan, OEE and top losses (rules.kpi), stops with reasons and durations, open/closed incidents and handover notes (brief 88), quality holds/scrap, process flags (rules.spc), parts used, open actions. AI writes a 5-line narrative citing each item; numbers only from rules. Outgoing lead edits and signs; incoming lead acknowledges.
- **Daily meeting board (SQDC)**: Safety, Quality, Delivery, Cost tiles per line with red/green from fixed thresholds the line sets, last 24 h and week trend, the top 3 problems with owner and due date, actions carried from yesterday. Big-screen mode for the meeting room TV; phone view.
- **Meeting actions**: create in the meeting, assign, due date; they are the same action list as incidents (brief 88 actions) where linked; overdue ones go red on the board.
- Print/PDF and email-ready summary text (copy button; no sending from us in this brief).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
