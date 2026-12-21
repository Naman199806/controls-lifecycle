# 309 Everything about a machine, in one card

Why: hovering or tapping a machine on the line map (2D or 3D) shows everything about it. Naman decided the card is trimmed by role.

Own: `services/api/src/api/routes/machine_summary.py`, `packages/store/src/store/machine_summary.py`, `apps/web/features/machine-card/**` (new component, used by 310 and 312).

1. **One call:** `GET /machines/{id}/summary?for=card` returns sections: identity (make, model, serial, asset number from CMMS), live (state, speed, counts, OEE today, current stop and reason, data freshness), data points (mapped tags with value, unit, time), alarms (active, last 5 from HMI and robot), controls (PLC/IO modules, firmware, obsolescence flag from the library), maintenance (open work orders, next PM due, last fix), spares (critical spares on hand vs min), documents (manuals, fault codes), process (parameters vs spec). Each section says where it came from and how old it is.
2. **Role trimming (server side, from the access matrix):** operator: identity, live, current stop, what to do (the last confirmed fix for this stop); technician: plus data points, alarms, controls, maintenance, spares, documents; engineer/manager: everything plus OEE trend and losses. A section a role does not get is not sent.
3. **Fast:** p95 under 150 ms on the 274 load seed; sections that are slow come later in a second call; cached for 5 s per machine.
4. **The card:** a popover that opens on hover (desktop) and tap (touch), keyboard reachable, never covers the machine, links to the machine page; compact at 390 px.
5. **Test:** store and API tests per role (an operator never receives the maintenance section), perf test, component tests, a browser spec.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
