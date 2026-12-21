# 306 Pilot command center

Why: during the first pilot we (Racklore) need one page that says if the pilot is healthy and on track against its success criteria, without asking the plant.

Own: `apps/web/features/pilot-command/**`, `services/api/src/api/routes/pilot_command.py`, `packages/store/src/store/pilot_command.py`.

1. **One page per pilot** (Racklore staff only): data health (collector heartbeat, freshness, guards fired), adoption (active people per role, captures, work orders closed, handovers signed, weekly review held), value (baseline vs now for the pilot's agreed KPIs from 278, with confidence), support (open tickets, response times from 279), and the go/no-go checklist for the end of pilot.
2. **Risks list** from rules: no data for 4 h, no weekly review this week, a role with zero activity for 5 days, a KPI trending the wrong way; each links to where to act.
3. **Weekly pilot note** draft for the customer sponsor: facts from the page, rules pick the content, AI may only reword (labelled), we edit and send ourselves.
4. **Never ranks people:** adoption is counted per role and team, not per person.
5. **Test:** store and API tests with a sample pilot over 4 weeks; browser spec at 1280.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need their `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
