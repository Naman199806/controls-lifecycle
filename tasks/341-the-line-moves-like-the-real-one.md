# 341 The line moves like the real one

Starts after 339.

Look: open `docs/design/line-3d-concept/index.html` (clickable concept Naman approved the direction of, sample data). Copy its behaviour, not its code. The 60-machine frame budget of 318 holds, and weak devices keep the simple look or 2D.

1. Product moves on the belts at the measured rate from the counts; buffers fill from a mapped level. A stopped machine stands still and the belt after it runs empty only if the signals say so.
2. No signal: nothing moves and the screen says which signal is missing. Motion is never made up. When data turns quiet (333), motion stops.
3. Replay a shift (313) in 3D: play, pause, 1 to 60 times speed, jump to the next stop, and see how one stop spread.
4. Moving at 60 machines stays in the frame budget; a pause button, still with reduced motion, and stopped while the tab is hidden.
5. Test against plantsim: the drawn rate matches the known rate within 2 percent, and a scripted jam shows the right order of waiting machines.

Owns: `features/line-3d` motion and replay, the rate and level read it needs, tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
