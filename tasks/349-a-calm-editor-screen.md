# 349 A calm editor screen

First of five (349 to 353). The editor shows six tools, a snap list, millimetre boxes and a row for every link before a person has done anything, and most of the drawing area is empty.

Look: open `docs/design/layout-editor-concept/index.html` and try it (sample data). Copy how it behaves, not its code. The person is a line owner who has never used a drawing program. Keep what works today: autosave, versions, the clash message (324), undo, publish rules.

1. The floor fills the screen. On the left: "Machines to place" and "Floor". At the top: undo, redo, See in 3D (353), Publish. Zoom under the drawing. Versions, floor size, snap and the full numbers move behind "More".
2. A small bar appears at whatever is picked, with only what can be done to it: Turn, Size, Which machine, Remove. The numbers panel opens from there.
3. No link list for the whole line: a link's settings (product, scrap, utility, buffer) open by picking its belt.
4. Metres by default, feet and inches by the person's setting; millimetres only in the numbers panel. Typing "2.4 m", "8 ft" or "7' 10" works. Stored in millimetres as now.
5. Checks run while drawing, not after saving: overlaps, outside the floor, a machine not connected, a line in two parts (naming the machine where it breaks), machines not placed. Each picks its machine when pressed. Only what stops publishing today keeps stopping it; the rest is advice.
6. The wheel scrolls the page unless Ctrl is held or the drawing is in use; pinch, two-finger and space-drag pan.
7. Works on a tablet of 768 and up with a finger: 44 px targets, handles that a finger does not hide. A phone still only looks.
8. An empty floor offers three ways to start: upload a floor plan, let Racklore draft it (343), or drag machines.

Owns: `editor.tsx`, `panel.tsx`, the live checks in `logic.ts`, the layout spec. Split `editor.tsx`: tools, checks and saving in their own files, because 350 to 353 build on it.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
