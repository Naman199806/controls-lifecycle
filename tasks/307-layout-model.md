# 307 Line layout: model and API

Why: the line map (307-316, see the Racklore line map plan whiteboard) needs every line's real footprint stored once, to scale, and shared by the 2D map, the 3D view, the editor and the CAD import. Plants will give us CAD floor plans.

Own: `db/migrations` (one new file), `packages/store/src/store/layout.py`, `services/api/src/api/routes/layout.py`, `apps/web/lib/api` (generated), `packages/rules/src/rules/layout_checks.py`.

1. **Model:** `line_layout` (line, version, units mm, origin, rotation, optional background document + its placement and scale), `layout_item` (machine id or free item: conveyor, zone, label, wall; polygon footprint in mm, height in mm for 3D, rotation, z order), `layout_link` (from item, to item, kind product|scrap|utility, buffer capacity in units, path polyline). Tenant RLS like every table.
2. **Versions:** each save is a new version with who and when; the current one is the latest published; drafts allowed; restore an old version.
3. **API:** get the current layout of a line (one call, small), save a draft, publish, list versions, restore. Validation rules (fixed, in rules): footprints inside the drawing bounds, no two machines overlapping more than 5%, every link joins two items, units in mm.
4. **Sample:** the sample plant (Line 3, 5 machines) gets a layout in the generator and in the from-zero test.
5. **Test:** store tests (RLS, versions, restore), rule tests, API tests.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
