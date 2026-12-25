# 350 Pick, move, line up

Starts after 349. Today one thing can be picked at a time, and lining up means typing numbers.

Look: open `docs/design/layout-editor-concept/index.html` and try it (sample data). Copy how it behaves, not its code. The person is a line owner who has never used a drawing program. Keep what works today: autosave, versions, the clash message (324), undo, publish rules.

1. Pick several: drag a box, Shift-click, Ctrl+A. Move, nudge, turn and remove them together, as one undo step.
2. Guides while dragging: edges and centres of neighbours, with the distance to the nearest one on each side. Guides win over the grid. Alt turns them off.
3. Line up (left, centre, right, top, middle, bottom) and Space evenly.
4. Copy, paste and duplicate for everything except a machine, which is on the floor once; say so instead of doing nothing.
5. Sizing from any side or corner, the opposite side holding still, with the size shown while dragging. Works on a turned item.
6. Lock an item (walls and columns from a floor plan come locked).
7. Everything also by keyboard, and spoken to a screen reader: what was picked, where it moved, what it lines up with.

Prove: 60 machines and 200 other items drag at 30 frames a second with the processor slowed four times; property tests that move then undo gives the same drawing, and that nothing leaves the floor.

Owns: `canvas.tsx`, selection and guides, the geometry in `logic.ts`, tests. 351 starts after this.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.

## Added after 349 merged (Dec 25)
- At 768 px the app's side menu leaves the floor 464 px. On this page only, start with the menu collapsed below 1024 px, unless the person opened it themselves.
- At 768 px the bar for the picked thing wraps to two rows and covers the machines above it. Below 1024 px show it as one row fixed under the drawing (scrolls sideways if needed), so it never covers the floor.
- At 60 machines on a tablet no names fit. When a full name does not fit but its last number does, show the number.
