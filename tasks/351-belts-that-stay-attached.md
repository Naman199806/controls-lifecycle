# 351 Belts that stay attached

Starts after 350. Today a conveyor is a loose rectangle and a link is a separate arrow. Move a machine and the belt stays behind; draw a belt and the line still does not know what feeds what.

Look: open `docs/design/layout-editor-concept/index.html` and try it (sample data). Copy how it behaves, not its code. The person is a line owner who has never used a drawing program. Keep what works today: autosave, versions, the clash message (324), undo, publish rules.

1. Pull from a machine's edge to another machine: that makes the belt and the flow link in one step. The "Link" tool goes away.
2. A belt follows its machines when they move or turn. It goes straight when it can, else with square corners, around machines. A person can drag a corner; that corner is then kept.
3. Drop a machine on a belt and it joins the line there: the belt splits, the settings go to the right half, neighbours make room only if there is space, and one undo takes it all back. Removing a machine offers to join its neighbours.
4. Splits, merges, two machines side by side, a loop back for rework, a scrap branch. Reversing a belt reverses the link.
5. Set width, height, length shown, and buffer on the belt. Length times density suggests the buffer, marked as a suggestion until a person accepts it.
6. Old drawings: a loose conveyor that touches two machines is offered as "attach" and never changed silently. Links without a belt still work.
7. Flow order, areas (340), the constraint and the 2D and 3D views read the same links as before. Compare their results before and after on the sample layouts.

Tests: a migration of each stored sample layout, routes with 60 machines, an e2e from pulling a belt to the constraint using it.

Owns: links and conveyors in `logic.ts` and `canvas.tsx`, the layout store and its checks if a field is needed, tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
