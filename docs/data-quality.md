# Data quality: can I trust this number? (brief 214)

Every KPI carries a trust label, and every line has a data health page (`/lines/<id>/data-health`). Fixed rules in
`packages/rules/src/rules/data_quality.py`. No LLM, nothing is estimated, nothing is filled in. Read-only toward plant systems.

| Rule | Raised when | Counts as |
|---|---|---|
| frozen | a good count or speed sent nothing for 5x its usual rate (at least 60 s); or a good count repeated one number for 10x its rate (at least 120 s) while the machine was running | problem |
| gap | two values further apart than the larger of 5 min and 1.5x the usual rate | problem |
| counter reset | a counter fell to 10% or less of its value: a PLC restart. Counted from the new value, never negative | note (handled) |
| counter rollover | a counter wrapped past 16-bit, 31-bit, 32-bit or its declared maximum. Counted as production | note (handled) |
| counter backwards | a counter fell by a small amount: not a reset, not a rollover | problem |
| out of limits | a value outside `min` / `max` in the signal map's params, or a negative count or speed | problem |
| bad quality | the source marked the reading Bad or Uncertain (the collector sends it as no value) | problem |
| future timestamp | a value stamped more than 2 min after it arrived | problem |
| clock drift | the collector clock is more than 2 min off the server | problem |
| duplicate stop | two stops of one machine that start within 2 s, or one inside the other | problem |

A KPI is **Trusted** (no problem touches the signals it uses), **Check this** (with the reasons, the gaps and the
minutes affected), or **Not enough data** (a signal it needs is not mapped, or sent nothing in the period).
A KPI computed across a gap shows the gap.

Limits come from the signal map's `params` (`min`, `max`, `counter_max`), set from the machine's rated speed and counter size.

A signal frozen during production tells the plant's **Controls** team once, in the app (`notification_event`, type
`data_quality`). The key carries when the freeze began, so the next check says nothing and a later freeze is a new
notification. The worker job is `worker.scan_data_quality` (every 5 minutes).

Tests: `packages/rules/tests/test_data_quality.py` (each rule), `tests/e2e/test_data_quality_scenarios.py` (a plantsim
shift with one injected fault: the monitor flags that fault and nothing else), `packages/store/tests/test_data_quality_db.py`,
`services/worker/tests/test_jobs_data_quality.py`, `tests/browser/specs/data-quality.spec.ts`.
