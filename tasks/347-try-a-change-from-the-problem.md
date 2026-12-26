# 347 Try a change from where you see the problem

The line simulation (102) can already say what a change does before anyone buys anything. But it lives on its own page with a form of station names, so few will find it at the moment they need it: when they look at the machine that holds the line back.

1. From a machine's card on the map, the KPI page's biggest loss and an improvement project: "What if this stopped less?". It opens the simulation with that machine and its real loss filled in.
2. Three plain choices first: fewer stops of this kind, a shorter stop, more buffer after it. Everything else stays in the full form.
3. The answer in one sentence with its range, and what it rests on: which readings, from which days, which values were assumed. Too little data: say what is missing and give no number.
4. If another machine would then hold the line back, say which, and that more work on this one stops paying.
5. Compare up to three tries side by side and keep one as an improvement project, with the estimate saved next to it.
6. After the change is made, show the estimate beside what was measured. A wrong estimate stays visible.

The rule engine decides (`rules.line_sim`); do not write a second one. It is a planning estimate and the screen says so. Nothing is sent to the line.

Owns: `features/line-sim`, its route, the three entry links. Only the link in `features/line-map`; not `features/line-3d` (342) and not how downtime is counted (357).

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
