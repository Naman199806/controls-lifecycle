# 352 Machines with their real size

Starts after 349; can run beside 350. Every machine lands as the same 2 by 2 metre square, so a person has to measure and type for each.

Look: open `docs/design/layout-editor-concept/index.html` and try it (sample data). Copy how it behaves, not its code. The person is a line owner who has never used a drawing program. Keep what works today: autosave, versions, the clash message (324), undo, publish rules.

1. Drag a machine from the list to the floor. It shows its own shape from above (the 15 shapes of 338) and starts at the best size known, with the source on it: its uploaded 3D model, its data sheet, the same model placed on another line of this company, else the usual size for its type marked "guess".
2. A guess stays visible as a guess until a person sets or confirms it. Count them: "4 sizes are guesses". Never shown as measured.
3. The list: search, grouped by area, in flow order, "Place all" in a row for a person to arrange.
4. Floor pieces: column, door, wall drawn as a line with a thickness, aisle, guarding, work place, cabinet, storage, label. Each has a real use in the map or 3D; leave out any that has none.
5. A clear space round a machine for service, off by default, from its data sheet or typed. An overlap there is advice, not a stop.
6. "Copy from another line": the layout of a sister line as a start, matching machines by name for a person to check.

Tests: each source of size, a machine renamed after placing, a layout with 60 guesses, copy between lines with different machines, no reading across companies.

Owns: the library list, sizes and their source with route and store, new item kinds end to end (import, 2D, 3D must draw or ignore them), tests. Not `canvas.tsx`, which 350 owns: ask for what you need under Integration notes.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
