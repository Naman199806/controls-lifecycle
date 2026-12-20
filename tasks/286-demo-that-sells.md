# 286 A demo that sells in ten minutes

Why: the first call with a plant manager decides the pilot. Racklore needs one guided path that shows the value fast, on a believable sample plant.

Own: `apps/web/features/demo/**`, `features/tour/**` and the sample-plant seed in `demo/`.

1. **Sample plant with a story:** 2 lines; one jams on a cap press; a fix was captured by voice; minutes come back over 3 weeks; a weekly review closes it. Every screen clearly says 'Sample plant'.
2. **Guided tour (10 minutes, 8 stops):** live floor, then an act-now card, the fix found from last time, the work order, the weekly review, the explained number, the pilot scorecard, and the trust page. Next and Back controls, skippable, keyboard-friendly, works at 1280 and on an iPad.
3. **Presenter notes** per stop (what to say, the question to ask the manager), behind a toggle.
4. **Reset** the demo to its start in one click, and keep a separate demo tenant so real data is never touched.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
