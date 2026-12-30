# 382 A counter that rolls over

Many PLC counters are 16 bit: after 32,767 (or 65,535, or 9,999 on a display) they start again. We read that as a reset, so the parts between the last reading and the wrap are missing. On a filler at 200 a minute that is every three hours. "Does it add up?" (379) names it; it should not happen.

1. A rule that tells a wrap from a reset, fixed and explained: the last value was close to a known limit (32,767, 65,535, 999, 9,999, 99,999, 999,999, 2,147,483,647, 4,294,967,295), and the parts it gives fit the machine's speed over that time. Anything else stays a reset. When it cannot tell, it is a reset and says so.
2. The data type the source reports (OPC UA, direct PLC) narrows the limits. A counter that jumps to a negative number (signed 16 or 32 bit) is the same case.
3. The limit found is shown on the signal: "starts again after 32,767, seen 4 times". A person who may change signals can set another limit or "it is reset by hand"; that wins over the rule and is logged.
4. Found or set later, the numbers are worked out again as far back as the raw values are held (376), the way a changed map is.
5. The property test of 379 gets counters that wrap, with resets by hand in between, and values lost around the wrap. The parts match the true history whenever the readings allow it, and never exceed it.
6. The check on the KPI check page shows a wrap with its two readings and the parts it gave.

Owns: `rules/signals.py` (`_deltas`, `count_periods`, `add_up`), the signal's settings (store, API, page), the check. Migration number 0382.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
