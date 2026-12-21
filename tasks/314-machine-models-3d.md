# 314 Machine models in 3D

Plants and OEMs send STEP/IGES models. Convert them read-only to light glTF/GLB (decimate, LODs, under 5 MB per machine for tablets) in a worker job with an open-source toolkit already in the cad package where possible; attach to the machine; 312 shows them. Untrusted files: limits and timeouts. Tests: a synthetic STEP converts; a huge one is refused.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample (extend `scripts/sample_plant/make_files.py` for any new file kind). Update the matching `map/` card and `CONTEXT.md`. Disk on the build PC is tight: no new toolchains beyond what the brief names. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
