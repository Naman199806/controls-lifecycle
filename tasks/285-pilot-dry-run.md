# 285 A whole pilot, end to end, in CI

Why: each pilot piece is tested alone. The first real pilot will cross all of them in one go: install, connect, map, run 30 days, prove, sign off. Rehearse that path in CI so nothing breaks between the pieces.

Own: new `tests/pilot/**` and a `pilot-dry-run` workflow, plus fixes in whatever module breaks.

1. **One scripted run:** start plantsim (OPC UA and an S7 simulator via 280), then:
   - install with the collector config 277 produces and map tags with 281's suggestions;
   - stream 30 compressed days through 283's edge;
   - get live numbers (284 when merged), the weekly review and the pilot scorecard (278);
   - sign off, export the case-study draft, and check the IT self-check is green (276).
2. **Assert at every hop** that numbers agree (273's checks) and no data is lost (283's counts).
3. **Time budget:** under 20 minutes on CI. Runs nightly and on PRs that touch the collector, the edge, the rules or pilot features.
4. **Report** in the job summary: each hop, its duration, and where it failed in plain words.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
