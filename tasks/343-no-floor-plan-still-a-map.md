# 343 No floor plan? Still get a map

Many plants have no usable CAD file. Without a layout they see no map, no areas and no 3D.

1. From the machine list and the order product flows, a fixed rule drafts a layout: machines in order, in rows that turn back, conveyors between neighbours, sizes from the machine's type (the shape kinds of 338) with the source of each size shown. It is marked "Draft: not to scale" everywhere until a person confirms sizes and places.
2. Where the order is not known, ask for it once: a list to drag into order, prefilled from names, numbers and existing flow links. Side branches and two machines side by side must be possible.
3. "Use this draft" opens it in the layout editor as a normal draft, where the line owner finishes it. The editor screen itself is 349 to 353, which run at the same time.
4. A photo or sketch can lie under the drawing as a picture to trace, scaled by one known distance. Nothing is recognised from it.
5. A real floor plan uploaded later replaces the draft without losing areas, shapes or machine links.
6. A draft is never used for distances, walking routes or anything that needs scale.

Tests: 3, 14 and 60 machines; an e2e from "machines imported, no layout" to a published map with areas in 3D; a timed browser journey for 14 machines, target under 10 minutes of a person's steps, with the clicks counted.

Owns: a draft-layout rule and its route, the order step in its own feature folder, the picture under the drawing (`features/layout-import`) and tests. Stay out of `features/layout-editor` (349) and `features/line-3d` (339).

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
