# 318 Upload a machine's 3D model on screen

Gap: 314 converts STEP/IGES to a light model and the 3D view (312) draws it, but there is no screen to upload one.

1. On the machine page, a "3D model" card for people who may edit machines: upload STEP/IGES, see converting / ready / failed with the reason, preview it, turn it to face the right way, replace or remove it (remove asks first).
2. A line-level list of which machines have a model and which are still boxes.
3. 3D speed: 315 measured 17 to 33 ms a frame on a laptop against a 34 ms limit. Bring the 60-machine line comfortably under it (instanced boxes, shared materials, draw only when something changes, lower pixel ratio on weak devices). Record the numbers in the PR. Say plainly that a real tablet has not been measured.

Owns: `apps/web/features/machine-models/`, `apps/web/features/line-3d/` rendering, its specs. An e2e: upload the sample STEP, wait for the job, see the GLB served.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
