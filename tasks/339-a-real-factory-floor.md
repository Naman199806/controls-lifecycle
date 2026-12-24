# 339 A real factory floor

Starts after 338 and 340.

Look: open `docs/design/line-3d-concept/index.html` (clickable concept Naman approved the direction of, sample data). Copy its behaviour, not its code. The 60-machine frame budget of 318 holds, and weak devices keep the simple look or 2D.

1. Light, soft shadows drawn once and kept until the layout changes, a concrete floor, contact with the ground.
2. Conveyors with a belt, rails and legs along their real path and height.
3. Aisles, guarding, doors and columns only where the published layout or the floor plan import has them. Nothing is added to look nice.
4. Walls and tall machines between the camera and what the person looks at fade.
5. Light and dark theme, a high-contrast option for the floor TV, and pictures of each in the PR.

Owns: `features/line-3d/stage.ts` surroundings, layout kinds the import already knows, tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
