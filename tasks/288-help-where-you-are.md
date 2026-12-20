# 288 Help where you are

Why: a plant engineer stuck on a page should get an answer on that page, not a support ticket. An admin should have one guide to set up a plant.

Own: `apps/web/features/help/**` and new `docs/guides/**`.

1. **Page help:** a ? panel on every page saying what the page is for, the 3 most common tasks with steps, and what each number means (linking 262's explain). Written per department where it differs. Generated from one source file per page so it can't drift.
2. **Admin guide:** set up a plant from zero (plant, lines, people, departments, permissions, connections, go-live, reports), as `docs/guides/admin.md` and in the app under Setup, with screenshots taken by a Playwright script.
3. **Contextual empty states** link to the matching help section.
4. **Search:** help content is in Ctrl+K results (263's index).
5. **Test:** every route has a help entry (a unit test fails on a missing one), and a spec opens help on 5 pages at 390 and 1440.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
