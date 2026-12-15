# 219 Plant and company roll-up for managers

Why: a plant manager runs several lines; an operations director runs several plants. They need one honest view across lines and plants: where the minutes go, which lines improve, where help is needed, without averaging away the truth.

Own: new `features/rollup/**`, `app/plants/[id]/overview/**`, `app/company/**`, API routes, browser specs under your own names. Reuse KPIs, weekly review (212), trust badges (214), reason coverage (211), tickets (203), projects (201), case studies (215).

1. **Plant view:** every line in one table: OEE, availability, performance, quality (this week, 4-week trend sparkline), downtime minutes, minutes recovered (verified), reason coverage, data trust, open/overdue tickets, projects at risk. Sort and filter; click to the line.
2. **Company view:** the same per plant; totals weighted by planned production time (never a plain average of percentages); shows which plants' data isn't trusted yet and excludes them from totals with a visible note.
3. **Biggest losses across the company:** top loss reasons by minutes (six big losses roll-up from 213), with the lines they come from.
4. **Where to help:** lines whose OEE fell 3+ points for 2 weeks, reason coverage under 80%, or overdue tickets over a threshold; each with a reason.
5. **Access:** managers see their plants; company view only for an operations role (206 permissions).
6. Tests first: unit tests for weighted roll-ups, exclusion of untrusted data, help rules; browser specs for plant and company views; phone.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). You may do your own integration. Normal PR. Report under 200 words.
