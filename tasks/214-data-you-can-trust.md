# 214 Data you can trust: a data-quality monitor

Why: plant people stop trusting a tool the first time a number is wrong. Frozen tags, counter resets, gaps, clock drift and impossible values must be caught and shown before anyone reads a KPI.

Own: new `features/data-quality/**`, `services/collector` checks only in a new module, worker job, API routes, browser specs under your own names. Reuse line data (199) and plant-in-a-box scenarios (194) as test inputs.

1. **Checks per mapped signal, fixed rules:** no update for N× the expected rate (frozen), counter goes backwards (reset or rollover handled, not counted as negative production), gap in data, timestamps from the future or >2 min off, values outside physical limits from the machine record (197), Bad/Uncertain quality bits, duplicate stops.
2. **Trust badge on every KPI:** trusted / check this (with the reason) / not enough data; KPIs computed across a gap show the gap, never fill it.
3. **Data health page per line:** signals with problems, since when, minutes of KPI affected; link to fix (mapping, connection).
4. **Alerts:** a signal frozen during production raises an in-app notification to the Controls team (200) once, not every minute.
5. Use each plant-in-a-box scenario as a test: the monitor must flag the injected fault and nothing else.
6. Tests first: unit tests per check; scenario tests with plantsim; browser specs for badges and the health page.

Done means: collector, worker, web tests, tsc, your specs (one file at a time, `--workers=1`, or CI). Normal PR. Report under 200 words.
