# 211 Stop reasons entered at the machine

Why: many PLCs only say "stopped". Without a reason, a downtime minute can't be fixed or recovered, and our headline metric (downtime minutes recovered per line per month) is only as good as the reasons. Operators need to give a reason in two taps, at the machine, on the floor phone/tablet.

Own: new `features/stop-reasons/**`, `app/floor/stops/**` (inside the 205 floor app), API routes for reason assignment, browser specs under your own names. Reuse derived stops (`features/derived-stops`), the floor outbox (205) and teams (200). Others run in parallel: stay in your files.

1. **Open stops queue** per machine/line on the floor app: stops with no reason, newest first, duration and time; big buttons.
2. **Two-tap reason:** the plant's loss tree (213) as big tiles, top 6 most used first, then search; optional note and photo. Long stops (> plant threshold, default 10 min) ask for a reason as soon as they end.
3. **Suggested reason** from fixed rules only: the PLC fault code mapped to a reason (213), or the same reason as the last stop with the same fault within 1 hour. Shown as "Suggested: Jam at infeed (fault F21)"; the operator confirms. No AI picks reasons.
4. **Split and merge:** one stop with two causes can be split at a time; two short stops with one cause merged. History kept; original data never overwritten.
5. **Offline:** reasons queue in the floor outbox and sync later.
6. **Coverage number:** "% of downtime minutes with a reason" per line per shift, shown on the line home and in the go-live checklist (207).
7. Tests first: unit tests for suggestion rules, split/merge, coverage math; API tests; browser specs for queue, two-tap reason, offline, tablet and phone.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Normal PR. Report under 200 words.
