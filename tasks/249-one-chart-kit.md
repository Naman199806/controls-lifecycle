# 249 One chart kit: every chart reads the same way

Why: about 22 feature folders draw their own charts. They use different colours for "good" and "bad", axes that start at different places, legends in different spots, and few annotations. 236 fixed how a number is shown; this fixes how a trend, a Pareto chart or a comparison is drawn. Use the `dataviz` skill's method (form heuristic, colour formula, marks, interaction rules) adapted to 248's tokens.

Own: new `components/charts/**` (LineTrend, Bars, Pareto, Stacked, Sparkline, Timeline, Heat strip for shift by hour), `features/chart-theme/**`, and the migration of chart call sites. List each file in the PR. Read-only toward the math: charts take values from 224 and 236 sources, never compute KPIs.

1. **Rules built in:**
   - bars start at zero;
   - time runs left to right in plant time (shift-aware ticks);
   - the goal is a dashed reference line from 225;
   - "worse" is always the warning colour, by 224's direction;
   - no dual axes;
   - at most 5 colours, all from 248's status and accent roles, colour-blind safe (validated);
   - direct labels instead of legends where they fit.
2. **Annotations:** changeovers, PM, line book changes and projects starting (from their modules) can be drawn as markers on any time chart, toggled per chart.
3. **Interaction:** hover or tap tooltips with the exact value, unit and data status (from 236). Click a bar or point to open its source (stop list, ticket list). Every chart has a keyboard path and a "show as table" toggle, which is also the screen-reader view.
4. **Loading and empty:** 239 skeletons shaped like the chart. An empty chart is a NextStep, never an empty axis.
5. **Print and PDF:** the same components render in 229 one-pagers and 244 packs.
6. **Migrate** home, my lines, plant hub, KPIs and losses, the loss tree Pareto, weekly review, machines, changeovers, rounds and reports. Delete the old chart code.
7. **Tests:** zero-baseline and direction colouring, annotation placement, table toggle parity (the table shows the same numbers), and visual snapshots of each chart type.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR with before/after screenshots. Keep your report under 200 words.
