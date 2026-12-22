# 324 Line map loose ends

Small gaps the line map builders reported:

1. Two tabs or two people editing the same draft: the last save silently wins today. Send the draft's version with each save; on a clash say who changed it and when, and offer to keep mine as a new draft or load theirs.
2. The plant map (316) shows its plan as an SVG image and may have the same hair-thin lines 317 fixed for the line background. Check it at phone, desktop and TV size, and fix it.
3. A machine model exported lying on its side cannot be stood up: add tip (90 degree steps on X and Z) beside the turn from 318, saved the same way.
4. A footprint the person unticks in the import disappears from the background too. Keep it in the background drawing.
5. The `body:has([data-bare-page])` rule in `globals.css` makes Chrome restyle the shell on every inline style write. Replace it with a body attribute set by the bare pages and record the 3D frame times before and after.

Owns: `features/layout-editor`, `features/layout-import`, `features/plant-map`, `features/machine-models`, `features/line-3d`, their routes and tests. An e2e with two sessions for item 1.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
