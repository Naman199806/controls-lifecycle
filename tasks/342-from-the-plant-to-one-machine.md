# 342 From the plant to one machine

Starts after 341.

Look: open `docs/design/line-3d-concept/index.html` (clickable concept Naman approved the direction of, sample data). Copy its behaviour, not its code. The 60-machine frame budget of 318 holds, and weak devices keep the simple look or 2D.

1. Plant, line, area, machine in one view, loading each line only when it is opened. Company users start at the plants they may see (301, 316).
2. A machine opened close up: sensors, faults and spare parts from its card (309), trimmed by role. A part is shown at a place only if a person put it there; otherwise it is in the list. Placing is a tap on the machine, saved with who and when.
3. Walk with touch, keys or mouse without passing through machines. Saved views per person, and named ones for the line.
4. Floor TV: turns between chosen views and jumps to a new stop.
5. Measure a plant of 10 lines and 600 machines: time to first picture, memory after 30 minutes, frame times.

Owns: `features/line-3d`, `features/plant-map` 3D, part places with their route, `/floor` TV view, tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.

Added Dec 26, from 341's pictures:
- The line fills the picture. At 1440 and at 390 a 12-machine line is now a thin strip with about two thirds of the frame empty. Fit the view to the machines and their labels, on opening and on Reset view, and size the frame to the line's shape.
- The drawing is the first thing on the page. The motion and replay panels now push it below the fold; put them under it or fold them.
- Name labels must not cover the machine they name when there is empty space above it.
- 341 owns how belts move. Keep its rule: nothing moves without a fresh measured reading.
