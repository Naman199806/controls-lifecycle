# 340 See the problem first

On a 60-machine line the labels cover the line. The screen must answer "who needs help now?" before anything else.

Look: open `docs/design/line-3d-concept/index.html` (clickable concept Naman approved the direction of, sample data). Copy its behaviour, not its code. The 60-machine frame budget of 318 holds, and weak devices keep the simple look or 2D.

1. Areas: a line can be split into named areas in flow order. Suggested by a fixed rule from the flow links and distance on the layout; the line owner renames, moves machines and approves. A line of 12 machines or fewer needs none.
2. Whole line: area names with counts, and labels only for stopped machines and the one holding the line back. Area view: that area's names. Machine: its card. Smooth flight between them, instant with reduced motion, Back works, the place is in the address.
3. Labels never cover each other, at any size. Order: stopped, holding back, waiting, others. What does not fit is still in the list.
4. The strip under the picture: every machine as a bar in flow order, by area, state by shape as well as colour.
5. "Go to the problem" (longest stopped first, then next), the list "Needs someone now", and Find a machine.
6. No data is counted and faded, and never looks like running.
7. Phone: only stopped machines are labelled, with areas and list below. The 2D map uses the same areas, strip and list.
8. Keyboard and screen reader reach everything without the canvas.

Tests: 3, 12, 60 and 200 machines at 390, 768, 1440 and TV size with a check that no two labels overlap; a journey from opening the line to the first step for the longest stop in at most two taps.

Owns: `features/line-3d` page, `view3d.tsx`, `scene.ts`, the same parts of `features/line-map`, areas in the layout store, routes and tests. 338 owns `stage.ts` shapes.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
