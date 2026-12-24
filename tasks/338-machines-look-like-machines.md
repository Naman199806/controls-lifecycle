# 338 Machines look like machines

A machine without its own model is a coloured box, so a line does not look like a line.

Look: open `docs/design/line-3d-concept/index.html` (clickable concept Naman approved the direction of, sample data). Copy its behaviour, not its code. The 60-machine frame budget of 318 holds, and weak devices keep the simple look or 2D.

1. About 15 shapes built from simple parts in code (no downloaded models): filler, capper or press, labeller, robot cell, CNC, oven or tunnel, tank, conveyor, table, inspection gate, case packer, palletizer, wrapper, cabinet, generic. Each fits the footprint, height and turn of the layout.
2. A fixed rule suggests the shape from the machine's type and name; the line owner can change it on the machine's card, saved with who and when. Unknown stays a plain block. An uploaded model always wins.
3. Neutral machine colours. The state moves to a stack light and an outline on the floor, always with its word on the label or card.
4. Shapes are instanced per kind. Record draw calls and frame times for 3, 60 and 200 machines before and after.

Owns: `features/line-3d` shapes and `stage.ts`, `features/machine-models`, the shape field with its route and tests. 340 runs beside this and owns `view3d.tsx`, `scene.ts` labels and the page.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
