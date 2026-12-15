# 212 The weekly line review

Why: a plant manager and line owner meet weekly. They need one page that answers: how did the line do, where did the minutes go, what did we fix, did the fix hold, what's next. It's also the proof that sells the pilot: downtime minutes recovered per line per month.

Own: new `features/weekly-review/**`, `app/lines/[id]/review/**`, worker job for the weekly snapshot, API routes, browser specs under your own names. Reuse reports, fix check (185), results (184), tickets (195/203), projects (201), notifications digest (204).

1. **One page per line per week:** availability, performance, quality and OEE vs last week and vs the 4-week average (with units and references); top 5 losses by minutes (Pareto) with reasons; minutes recovered by verified fixes this week and month to date; tickets opened/closed/overdue by team; projects at risk; line book changes published.
2. **Honest numbers:** every figure links to its source rows; weeks with data gaps or low reason coverage (211) are marked "not yet trusted"; sample data labelled sample.
3. **Snapshot:** frozen every Monday 06:00 plant time by the worker so the meeting sees fixed numbers; later corrections show as "changed since snapshot".
4. **Meeting mode:** full-screen, one section per screen, arrow keys; action items added in the meeting become tickets (owner required).
5. **Share:** PDF export (print stylesheet) and the weekly email digest via 204 (only if the channel is on).
6. Tests first: unit tests for week maths (plant time zone, DST), Pareto, trust flags; worker snapshot test; browser specs for page, meeting mode, PDF print view, phone.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Normal PR. Report under 200 words.
