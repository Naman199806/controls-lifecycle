# 315 Line map: tests and speed

Extend the from-zero test: the sample plant's DXF is imported, the layout published, the 2D and 3D maps render, the card shows the right sections per role. Speed: a 60-machine line draws under 500 ms in 2D, 3D holds 30 fps on a throttled tablet profile, the card answers under 150 ms. a11y crawl covers the map.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
