# 310 Live 2D line map

Why: the core of the line map: the line drawn to scale, live, with the machine card on hover.

Own: `apps/web/features/line-map/**` (new), the line page tab, `apps/web/app/(app)/lines/[id]/map/**`. Needs 307 (layout) and 309 (card); build against their briefs and stubs if not merged, and wire up in the PR.

1. **Draw** the published layout as SVG: background, footprints, conveyors with direction, zones; pan and zoom; fit to screen; scale bar in m.
2. **Live state** from the live numbers (284): each machine coloured running, stopped, faulted, starved, blocked, no data (with a text label too, never colour alone); current stop reason on the machine; buffer fill on conveyors; the machine holding the line back marked by the fixed constraint rule (cite its source).
3. **Card** (309) on hover and tap; click opens the machine page.
4. **Floor TV:** works in kiosk mode (294); phones get the line's list view with the same states.
5. **Test:** component tests, a browser spec at 1440 and 390, a11y (every machine reachable by keyboard), speed with 60 machines (first draw under 500 ms).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
