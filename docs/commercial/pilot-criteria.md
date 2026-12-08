# Pilot success criteria

At pilot start the plant picks 2 or 3 from a fixed list (`rules.pricing.CRITERIA`) and may change each target:

| Key | Criterion (default target) | Evidence comes from |
|---|---|---|
| `discontinued_no_spare` | Flags at least 5 discontinued or end-of-life parts with no spare on the shelf | Line health report (brief 107) |
| `mttr_repeat_faults` | Cuts mean time to repair on repeat faults by at least 20% | Pilot tracker baseline vs now (brief 107) |
| `cited_rungs_check_out` | Every cited rung checks out: at least 100% of cited rungs confirmed by an engineer | An engineer's check of fault-trace citations |
| `line_live_hours` | Line live, files in to first report, within 8 hours | Onboarding checklist timestamps |
| `stop_hours_avoided` | Avoids at least 4 hours of unplanned stop, confirmed by the plant | Pilot tracker: a confirmed avoided stop |

Once one criterion is confirmed, the agreed list is locked (the API answers 409 to a change).

## Evidence, rule check, confirmation

1. Evidence is added with text, an optional value and an optional reference (for brief 107's tracker:
   `pilot_result:<id>`). The latest value becomes the criterion's "found" value.
2. `rules.pricing.suggest_met` compares found with the target (at least / at most). It is shown as a rule
   check, "meets the target · to confirm", never as the result.
3. A person confirms met or not met; who and when are stored. They can undo it.
4. Only confirmed criteria count. The headline is a fixed template, e.g.
   "All 2 success criteria met and confirmed." or "1 of 3 success criteria met and confirmed; 1 still to confirm."

No AI is involved in any of these steps.
