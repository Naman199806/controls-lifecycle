# 92 Fault-to-logic trace: see the PLC logic behind an error code, with live values

Why: when a fault code appears, the controls engineer opens the PLC program, finds the alarm bit, cross-references every rung that sets it, and checks which condition dropped. We do that in seconds, cited to routine and rung, with live values when the collector is connected.

Own: `packages/parser/src/parser/formats/logic_trace.py` (new: cross-reference and rung condition extraction on top of `rockwell_logic.analyze_logic`; do not change its public output) + tests, `packages/rules/src/rules/fault_trace.py` (new: deterministic fault code → alarm tag → setter rungs → conditions → evaluation against live values) + tests,
`packages/ai/src/ai/features/rung_explain/**` (new) + tests, `services/api/src/api/routes/fault_trace.py` (new) + tests, `apps/web/features/fault-trace/**` (new: rung view component), `tests/e2e/test_fault_trace.py`, `docs/fault-trace.md` (new), `docs/screenshots/92/**`. No migration.

Watch-list contract (91 owns, 92 uses through `store.live_watch` only): table `live_watch_tag` (tenant_id, machine_id, tag, reason fault_trace|hmi|manual, requested_by, expires_at nullable, created_at; unique tenant+machine+tag). `store.live_watch.add(s, machine_id, tags, reason, ttl_minutes=None)`, `store.live_watch.list(s, machine_id)`. Collectors fetch `GET /collector/watchlist?machine_id=` (API key, `ingest:write`) and subscribe those tags read-only; values arrive through the existing `POST /collector/samples` and are read back with `store.process_params` latest values.

- **Fault code → tag**: from brief 91's `alarm_map` when present (`store.alarm_maps`; fake it if 91 is not on main), else from tag names/descriptions and rung comments in the L5X (e.g. `Alarm[12]`, `Flt_Capper_Jam`, comment "E-104"), each match labelled with how it was found. Ambiguous matches are listed, never guessed silently.
- **Cross-reference**: every rung that writes the tag (OTE, OTL, OTU, MOV/COP/CPS targets, ST assignments), every rung that resets or reads it; for each setter rung, its conditions (XIC/XIO, comparisons, timers' DN/TT, one-shots), resolved through aliases to module I/O (`Local:3:I.Data.5`) and to the device/module catalog number we already know.
- **Rung view**: readable ladder-style rendering of the rung (contacts, branches, outputs) with tag names, descriptions, I/O address and device; timers/counters show preset. Not an editor.
- **Live values** (when a collector is connected): add the rung's condition tags to the watch list (`store.live_watch.add`, reason fault_trace, ttl 60 min), read latest values, and evaluate the rung deterministically: highlight conditions that are false (blocking) or true (causing), with value timestamps; stale values (> 30 s) shown as stale, never as current.
- **From the fault to the part**: a blocking input resolves to its device and module; show that device's lifecycle and stock (brief 90 availability API) and link to troubleshoot and the device page.
- **AI explanation** (labelled): plain-language "this fault turns on when ... ; right now ... is false", citing program/routine/rung. Guardrails, tested: never suggest forcing, bypassing, jumpering, toggling bits or online edits; reminds lockout/tagout before hands-on checks.
- **Entry points** (Integration notes for files you don't own): troubleshoot answer ("Show PLC logic"), incident timeline (attach the trace snapshot as an event), HMI view (link), machine page.
- **Scope**: Rockwell L5X with logic first. Siemens: document that a TIA Openness logic export is needed (AML is hardware only); Mitsubishi GX Works CSV has no logic. Show a clear "logic not imported" state with how to export it.
- Read-only always: never connect to the PLC for programming, never write; tags are only read through the collector.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file briefs 88, 89, 90 or the other of 91/92 own.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
