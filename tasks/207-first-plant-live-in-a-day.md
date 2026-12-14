# 207 First plant live in a day

Why: the Q1 goal is 2 live pilots. Every piece now exists (add a line, machine records, spares, connect data, teams, tickets, line book, plant-in-a-box), but a new plant has to discover them one by one. We need one guided path from "signed up" to "first real downtime number and first routed ticket" in one day, and a check that the plant's data is safe to trust.

Own: new `features/go-live/**`, `app/go-live/**`, `docs/runbooks/pilot-go-live.md`, `services/plantsim` only for a "rehearsal" command, browser specs under your own names. Reuse existing pages; link to them, don't copy them.

1. **Go-live checklist page** per plant with live status from real data: plant and shifts set, first line added (196), machines with records ≥ 6 of 9 for criticality A (197), team owners set (200), data connected and mapped with live values (199), 1 shift of data in, first downtime number computed, first ticket routed and accepted, line book key facts filled, people invited with roles. Each item: done / what's missing / one button to go there.
2. **Rehearsal:** before connecting real equipment, run plant-in-a-box against the plant's own line setup (same stations and tags as mapped) for one simulated shift; show the readiness report on the page, labelled simulated.
3. **Day-one timeline:** a suggested schedule (morning: line and machines; midday: connect data read-only with plant IT; afternoon: teams and first shift; next day: review first numbers with the line owner) with a printable one-page version for the plant contact.
4. **Pilot health** for us (admin only): per pilot plant, days since last data, open tickets, people active this week, KPIs shown; flags a pilot going quiet.
5. **Honest labels:** simulated and sample data clearly marked everywhere on the checklist; first numbers shown as "first shift, not yet trusted" until 5 shifts of data.
6. Tests first: unit tests for checklist status rules; e2e: empty plant → follow checklist with simulator → all green; browser specs for the checklist, rehearsal report, printable page, phone 390px.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
