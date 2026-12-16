# 236 One number, shown one way, everywhere

Why: OEE, downtime minutes and the other KPIs are drawn by their own code in about 12 places: home, kpis, rollup, plant hub, my lines, the me hub, machines, line sim and others. The same number can be computed, rounded and labelled differently on two pages, and only some places show 224's data status ("no data yet") or the goal line. A buyer who sees 71% on one page and 70.6% on another stops trusting all of it.

Own: new `components/metric/**` (MetricCard, MetricValue, MetricTrend), `features/metric-source/**`, and a migration of every page listed below to them. Read-only toward the math: call 224's `kpis_for` / `kpi_series` and the existing rules. Never compute a KPI in a component.

1. **`<MetricValue kpi owner period>`:** one formatter per KPI unit (%, min, count, $/min), set by 224's definition, with consistent rounding: % to 1 decimal below 10 and whole above; minutes whole. A tooltip gives the formula, source, period and data status.
2. **`<MetricCard>`:** value, goal (from 225 if set), 4-week sparkline, change against last period with the direction good or bad from 224, and a status badge (live, partial with coverage %, or no data yet with what connects it). Fixed size variants: S, M, L.
3. **Migrate every KPI display** to these components: home, kpis, rollup, plant hub, my lines, me hub, department pages, weekly review, machines, reports. List each file changed in the PR. Delete the old local KPI formatting helpers.
4. **Consistency test:** for a seeded plant, render OEE and downtime for one line on every page that shows it, and assert the strings are identical.
5. **Print and PDF:** the same components render in 229's one-pagers and reports.

Tests first. Done means: web tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
