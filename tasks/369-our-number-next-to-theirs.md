# 369 Our number next to theirs

The first thing a plant manager does is hold our number against their own. `kpi-check` (161) compares what the plant's export says with what we compute from the same export. It never looks at the live line. So the question of the pilot, "does Racklore's live OEE match ours, and if not, why?", has no page. Read `rules/kpi_check.py`, `routes/kpi_check.py` and `features/kpi-check` first and extend them; do not build a second check.

1. For each shift: the plant's number (their export, or typed in by a named person) beside ours from the live connection: good parts, rejects, downtime minutes, number of stops, availability, OEE. Each side says where it came from. The two are never mixed: a live number is never filled from the export.
2. A difference is split into parts by fixed rules, in minutes or parts: time not read, planned stops counted differently, short stops they leave out, another shift start, another ideal cycle time, a stop only one side has. What no rule explains is shown as "not explained", with its size. Never spread it over the other parts.
3. The largest unexplained stops are listed side by side with their times, so someone can walk to the machine and ask.
4. A person can note why a difference is right or wrong (name, reason, time). A note never changes a number.
5. Agreement is stated per shift against the limits agreed with the plant before the pilot, kept with the pilot (`routes/pilot.py`). No limits agreed: show the differences and no verdict. Limits changed later say so, with the old ones.
6. The pilot report (`report.pdf`) gets one section: shifts compared, how many were inside the limits, what the rest was. Shifts without their number are counted as "not compared", never as agreeing.
7. Tests: each cause alone, two together, one hidden behind another of opposite sign (totals agree and stops do not: that must be visible), a missing shift, clock change night.

Owns: `kpi_check` in rules, API and web, and its section of the pilot report. The stop and count rules themselves are not changed: if ours is wrong, report it under "Open questions". Migration number 0369.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
