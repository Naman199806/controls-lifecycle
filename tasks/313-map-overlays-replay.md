# 313 Map overlays and shift replay

Switchable overlays on the 2D and 3D map: minutes lost per machine (heat), PM due, data health (tags gone quiet), constraint over the shift. A time slider replays a past shift (states, stops, buffers) at 1x-60x from stored history (293). Every overlay states its rule and source. Tests: overlay rule tests, replay against the sample plant's 28 days.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
