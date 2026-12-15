# 217 Maintenance by usage: PM due by cycles and run hours

Why: calendar PM is either too early (waste) or too late (breakdowns). Racklore already reads counters and machine state; PM should come due by real usage: run hours, cycles, strokes, parts made.

Own: `features/pm/**` (extend), new `features/usage-meters/**`, worker job, API routes, browser specs under your own names. Reuse line data mappings (199), data quality (214), tickets (195/203) and routing (200).

1. **Usage meters per machine** derived from mapped signals: run hours (state = running), cycles/strokes (counter, with resets handled per 214), parts made. Meter readings stored daily; manual reading entry allowed (with who/when) where no signal exists.
2. **PM plans by usage or calendar or whichever comes first:** every N run hours / N cycles / N days; warning at a plant-set percent (default 90%).
3. **Due → ticket:** when due, the worker creates one PM ticket (kind Work order, PM label) routed by 200's rules; never duplicates; closing it resets the meter baseline and records the reading.
4. **Forecast:** "due in about 3 days at the current rate" using the last 14 days of usage; shown on machine page and the maintenance home.
5. **Trust:** a meter built on a signal flagged by 214 shows "check this" and does not auto-create tickets until fixed (it suggests instead).
6. Tests first: unit tests for meter maths (resets, gaps, rollover), due logic, forecast; worker idempotency test; browser specs for plan setup, due list, forecast; phone.

Done means: web, worker and touched Python tests, tsc, your specs (one file at a time, `--workers=1`, or CI). You may do your own integration. Normal PR. Report under 200 words.
