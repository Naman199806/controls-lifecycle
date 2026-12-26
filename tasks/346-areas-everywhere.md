# 346 Areas everywhere

A line of 60 machines is run by area: the filler end and the packing end have different people and different problems. Areas (340, `line_area`) are used only by the map and its 3D view. Everywhere else a person gets all 60 machines in one list.

1. One place to pick an area on a line's pages, kept in the address, so a link opens the same view. "Whole line" is the default. Only areas a person approved are offered; a suggested area is never used for a number.
2. Filtered by area: overview, stops, faults, tickets, work orders, rounds, shift handover, department board. Every count says "Packing, 12 of 60 machines", never a bare number.
3. Numbers per area: downtime, stops, mean time to repair, scrap. By a fixed rule from the same rows as the line's number. The areas plus "not in an area" must add up to the line, and a test proves it.
   OEE and throughput belong to the whole line's constraint: do not make one per area. Say why on the screen and show the area's downtime instead.
4. When areas change, past numbers use the areas as they are now, and the screen says since when they apply. Do not guess old ones.
5. Alerts and the shift report can be limited to an area. Nobody loses an alert they get today: whole line stays the default.
6. A person can set "my area" on My overview. It only sets the default filter. It never hides a stop from the line owner, and nothing compares people or areas as teams.
7. No approved areas, or 12 machines or fewer: nothing changes on any screen.

Owns: the area filter component and hook, reads in the store and API that take an area, the pages in 2 (filter and counts only), "my area". Not `features/line-3d` or the map (341 works there), not `docs/pilot` or `tests/rehearsal` (345).

Measure: every filtered read on 60 machines and a year of stops stays inside the budgets of the perf tests. Add an index if one is needed, migration 0346.

Done means: tests first, an e2e with three areas and a machine in none, tenants stay apart, access as the page it filters, 390, 768 and 1440 pictures, English and Spanish, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
