# 353 See it before you publish

Last of five. Publishing changes the map, 3D, areas and flow for everyone on the line, and today nothing shows what will change.

Look: open `docs/design/layout-editor-concept/index.html` and try it (sample data). Copy how it behaves, not its code. The person is a line owner who has never used a drawing program. Keep what works today: autosave, versions, the clash message (324), undo, publish rules.

1. "See in 3D": the draft drawn by the real 3D view (312, 338, 339), beside the floor on a wide screen, following each change within half a second. Picking a machine in one picks it in the other. On a weak device it draws after the hand is lifted.
2. Publish opens a short list in plain words: added, moved (how far), removed, belts changed, areas changed, and what this touches: "The constraint is worked out again", "2 saved views point at a machine you removed".
3. The old and the new drawing over each other, with what moved marked, for any two versions. Versions get an optional name and note.
4. After publishing: who and when, one button to go back to the version before, and people with the map open see the new one without losing their place.
5. A person who may draw but not publish sends it to someone who may, who sees the same list.
6. Print or save as PDF at a true scale, with a scale bar and the date, and "guess" and "draft" marks kept.
7. A timed journey: a new line owner places and connects 14 machines from the list, fixes one planted mistake and publishes. Target under 6 minutes of a person's steps. Record clicks beside the editor before 349.

Owns: the 3D panel, publish and compare, print, the versions panel, the review request (reuse the existing approval way), tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.

## Added after 350 and 352 merged (Dec 25)
- On a tablet (768 px) the 11 floor buttons push the drawing down to half the screen. Show the floor first: "Draw" and "Add to floor" as two buttons that open a small list; the machine list folds when every machine is placed.
- Four corner handles and the turn handle sit over neighbours when machines are close (60 machines). Show corners only when the item is 48 px or more on screen; below that, sizing is in the bar.
- (351) The same for the orange belt dots: at 60 machines they cover the neighbours. Below 48 px show none; "Belt to" is in the bar.
- (351) A map drafted without a floor plan (343) should come with its belts already attached to the machines.
