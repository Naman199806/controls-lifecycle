# 74 Robot program and alarm import (FANUC, ABB)

Why: robots are on most lines. Reading their programs and alarm history puts them in the line map for lifecycle, troubleshooting and KPIs.

Own: `packages/parser/src/parser/robots/**` (new) + tests, `db/migrations/0018_robot_sources.sql` (extend device.source and document.kind checks with `fanuc_ls`, `abb_rapid`, `robot_alarm_csv`),
`packages/store/src/store/devices.py` + `documents.py` (source/kind lists + sync tests), `services/api/src/api/routes/machine_ingest.py` + tests, `services/worker/src/worker/jobs.py` (`_parse` dispatch only) + tests,
`apps/web/features/robots/**` (new), `tests/e2e/test_robot_import.py`, `docs/parser-coverage.md`, `docs/screenshots/74/**`.

- **FANUC**: parse ASCII `.LS` program exports (program name, comments, motion/IO instructions, called programs, used DI/DO/RI/RO, UFRAME/UTOOL) and a controller summary when present (controller model, software version). **ABB**: RAPID `.mod`/`.sys` modules (procedures, I/O signals, tool and work object data) and a system summary when present. Use defusedxml for any XML. No binary formats.
- Output as `parser.core.Device` items for the robot controller and its I/O, plus a `RobotProgramSummary` (programs, I/O map, called routines) stored as document metadata. Manufacturer names in full: "FANUC", "ABB".
- **Alarm history CSV** (exported alarm logs): parse code, text, time, severity into a list usable by troubleshooting and KPIs (store as work-order-like events, or a JSON doc attached to the machine; pick one and document it).
- Upload through the existing machine ingest (new extensions). Web: robot section on the machine page data panel (programs, I/O count, controller, last alarms) built in features/robots with placement under Integration notes.
- Synthetic fixtures only.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
