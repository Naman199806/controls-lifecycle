# 308 Import the plant's CAD floor plan

Why: Naman decided plants give us CAD floor plans. The map must start from them, not from someone drawing boxes.

Own: `packages/parser/src/parser/cad_plan/**` (new), `services/api/src/api/routes/layout_import.py`, `services/worker/src/worker/jobs/layout_import.py`, `docs/integrations/floor-plans.md`. Depends on 307 for the model: build against its brief; if 307 is not merged yet, keep your own small dataclasses and map them in the PR's last step.

1. **DXF, read-only** with `ezdxf` (pure Python; add it to the parser extras): read units ($INSUNITS), layers, closed polylines, blocks with insert points and names, text. Untrusted input: size and entity-count limits, no external references followed.
2. **Suggest footprints:** closed shapes on machine-like layers (names such as MACH, EQUIP, MACHINE, layer list editable) and block inserts become proposed items; text near a shape proposes its name; match proposed names to the line's machines (exact, then normalised, then fuzzy with a score). Nothing is applied until a person confirms in the import preview.
3. **Background:** walls and the rest of the drawing become an SVG background, scaled to mm.
4. **DWG and PDF:** DWG is not read directly: the docs say to export DXF from AutoCAD/DWG TrueView (free). A PDF or image plan is accepted as a background only, with two-point scale calibration.
5. **Sample:** the generator writes `L3_floor_plan.dxf` (walls, 5 machines as blocks, conveyors as polylines, a label per machine) and truth; the from-zero test imports it and checks 5 machines proposed and matched.
6. **Test:** parser tests with synthetic DXFs (mm and inch units, missing layers, a huge file refused).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
