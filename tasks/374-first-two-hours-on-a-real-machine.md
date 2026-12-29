# 374 First two hours on a real machine

Everything we have proved was proved on simulated plants. The first real PLC will be in a friend's shop, a lab or on a desk, with one person next to it. `docs/connect/test-before-plant.md`, the connect wizard, the rehearsal and "live against theirs" (369) exist. What is missing is one guided run that ends with an honest pass or fail. Read those first and reuse them; do not build a second wizard.

1. A "Test on one machine" run, started from the connect page once values arrive. It names the machine, the person and the time, and lasts two hours by default (30 minutes at least). It can be stopped, and goes on after a closed laptop or a restart.
2. The person at the machine is asked for a few things they can see, on a phone, with big buttons: "it stopped now", "it runs again", the counter on the machine at the start and at the end. Their taps are kept apart from the measured data and never change it.
3. Once in the run they are asked to pull the network cable for five minutes and put it back, if the machine's owner agrees. Skipping it is allowed and shown as "not tried".
4. The result page answers, each with the two numbers side by side: every stop they saw is there (within 10 s, or the PLC's own cycle if slower), no stop they did not see, parts equal to the counter's difference, nothing lost over the outage, clock offset, how late values came, share of time read.
5. Pass, fail or "cannot say" per line by fixed limits written on the page before the run starts. "Cannot say" when too little was seen: a run with no stop proves nothing about stops. No overall pass while one line fails.
6. A failed line says the likely cause from fixed rules (wrong state value, counter that resets, wrong machine, slow clock) and what to check. It never adjusts the data to pass.
7. The page can be printed and sent. It says real machine or simulator, from the connection itself: a simulator run can never read as a real one.
8. Read only, like everything: nothing is written to the PLC, and the page says so to the machine's owner.
9. Tests with the simulated plant: a good run, and one run for each fault in item 6, an unseen stop, an outage, no stop at all.

Owns: the test run (store, API, page), its link on the connect page, `docs/connect/test-before-plant.md`. Migration number 0374.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
