# 243 A pilot plant connected in a week

Why: the Q1 goal is 2 live pilots. Connect data (connections, table-import, go-live 207) works, but each new plant still needs us to map columns by hand. There is no single "pilot ready" checklist that proves the data is good enough to trust. Make getting a plant live repeatable.

Own: `features/connections/**`, `features/table-import/**`, `features/go-live/**` (extend), new `features/pilot-ready/**`, `services/api/src/api/routes/pilot_ready.py`, `packages/rules/src/rules/pilot_ready.py`, migration `0243_import_mappings.sql`, and specs under your own names. Stay read-only toward plant systems (CLAUDE.md).

1. **Saved import mappings:** a column mapping is saved per source and reused for the next file from the same source. It warns when columns change.
2. **Starter templates** for common exports, each with a sample file under `tests/fixtures` (synthetic only):
   - CMMS: MaintainX, Fiix, UpKeep, Limble, SAP PM;
   - MES and downtime: CSV and Excel shapes, plus a generic SQL view.
3. **Pilot-ready checklist,** a fixed rule per line:
   - at least 14 days of stops;
   - stop-reason coverage of 80% or more;
   - an owner set (223);
   - a data trust score (214) at or above its threshold;
   - a counted shift calendar;
   - a baseline locked for the case study (215).
   Each item shows pass or fail, the number, and the fix.
4. **Pilot dashboard** for us and the plant: lines and their checklist status, days since the first data, and the first verified win.
5. **Proof of read-only:** a page that lists every connection, its direction (read), and what it reads, ready to send to the plant's IT.
6. **Tests first:** mapping reuse and the column-change warning, each template against its fixture, each checklist rule. Browser specs for the import with a saved mapping and the checklist. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
