# 383 Parts made while we did not read

After a gap in reading we know how many parts were made (the counter went from 41,480 to 41,520) but not when. Today they are left out: "our numbers have 764 parts and the counter moved by 804". A supervisor compares the shift's number with the counter and stops trusting us.

1. These parts are stored for what they are: number, from, to, machine. Never spread over hours or guessed.
2. The parts of a shift, a day and a run include them when the gap lies inside that shift, day or run, shown as "804, of which 40 while not read (17:00 to 17:12)". A gap across a shift change is given to neither and named beside both.
3. Availability, performance and OEE do not change: the time was not read, so nothing is claimed for it. The page says so where a person would ask.
4. Every place that shows parts for a shift or longer follows one rule: KPI page, report, weekly review, handover, exports, API (`parts_not_read` as its own field, the existing field keeps its meaning). List them in the PR.
5. A reset inside the gap: the parts are not known, and it says "at least".
6. "Does it add up?" is then even in every case where the counter allows it. The property test of 379 checks it: parts in hours plus parts while not read equal the counter's difference, less what a reset hides.

Owns: `rules/signals.py` (`count_periods` rejects), the store of it, the places in item 4. 382 changes the same rules: start after it is merged. Migration number 0383.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
