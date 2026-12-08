# 97 PLC change tracking linked to downtime (read-only)

Why: "it started after Tuesday" is the most common root cause nobody can prove. Keep every imported PLC program version, show what changed, and line it up against faults and downtime.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/parser/src/parser/formats/logic_diff.py` (new: program/routine/rung/tag-level diff of two L5X logic maps; built on rockwell_logic and logic_trace) + tests, `packages/store/src/store/plc_versions.py` (new) + tests, `db/migrations/0031_plc_versions.sql` (tenant tables, RLS: plc_version per machine with document ref, hash, imported_by, imported_at, note; plc_change summary JSON), `services/api/src/api/routes/plc_versions.py` (new) + tests, `apps/web/app/machines/[id]/changes/**`, `apps/web/features/plc-changes/**` (new), `tests/e2e/test_plc_changes.py`, `docs/screenshots/97/**`.
Also (follow-up from brief 91): wire `AlarmWatcher` and `WatchlistSync` into `services/collector/src/collector/opcua/run.py` with a `[[opcua.alarms]]` config section and tests; you own that file for this change.

- **Versions**: every L5X upload for a machine becomes a version (dedupe by hash); scheduled re-uploads from the collector folder watcher are supported if present. Never connects to the PLC.
- **Diff**: added/removed/changed rungs with before/after text, changed tag values/presets (timers, setpoints), changed I/O configuration, changed alarm bits; noise filters (comments only, reorder).
- **Change vs downtime**: timeline of versions against faults, downtime and incidents for that machine/line; flag "fault rate changed after version X" with the counts before/after (rules, not AI); one click to attach the diff to an incident or 8D as evidence.
- AI summarises a diff in plain language, citing rung numbers; never suggests online edits.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
