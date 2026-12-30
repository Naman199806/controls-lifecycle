# 380 What we found in the values stays

Since 376 raw live values go after the company's setting (30 days by default). Stops, counts and KPIs are stored and stay. What is worked out from raw values each time a page opens reaches back only that far: changeovers above all. A plant that wants to show shorter changeovers after three months would find two of them gone.

1. List every reader in the PR of 376 again and say for each: stored already, needs storing, or fine to lose (and why).
2. Changeovers found from the product tag are stored once, when the hour they end in is finished: from, to, product before and after, the rule and the values they came from. The page reads the stored ones and shows raw detail only while it exists.
3. A rebuild, a corrected clock or a changed map works them out again only where the raw values are still held, and never removes one behind the removal line. A person's note or reason on a changeover survives a rebuild.
4. Speed and cycle time used for the "running slowly" losses: keep what the pages need per hour and machine if it is not kept today. No second copy of what the minute and hour figures already hold.
5. On the day this ships, what the raw values still show is worked out once, in the background, in small steps.
6. A test: the pages of a line are read, the values removed, the pages read again: the same, apart from the raw detail, which says it was removed.

Owns: `features/changeovers`, the changeover store and routes, the daily and hourly jobs that store them. Migration number 0380.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
