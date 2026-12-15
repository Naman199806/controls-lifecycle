# Weekly line review (brief 212)

One page per line per week: `/lines/{id}/review`. Numbers come from `rules.weekly_review` (fixed rules, no model);
`GET /lines/{id}/weekly-review?week=YYYY-MM-DD` serves them.

- **Weeks** run Monday 00:00 to Monday 00:00 in the line's plant time zone (its shift calendar's `tz`, else UTC), so a
  week is 167 or 169 hours when the clocks change.
- **Snapshot**: worker task `worker.weekly_review_snapshot` (beat, every 15 min) freezes the week that ended at the latest
  Monday 06:00 plant time into `weekly_review_snapshot`. A snapshot is never overwritten; a line that was missed
  (worker down) is frozen on the next run. The page shows the frozen numbers and lists figures that "changed since snapshot".
- **Email**: when a snapshot is made, the line's owners with the weekly digest on (preference `plant_weekly`, off by default
  for engineers) get a short email through the notification delivery log, only if the tenant's email channel is on.
- **Trust**: a week is "not yet trusted" with no production counts, a weekday with no data, sample data, or reason
  coverage below 80% (brief 211). Reason coverage and the trust badges (brief 214) show "coming soon" until they are wired:
  pass an object with `reason_coverage(s, line_id, start, end)` and `trust_badges(...)` as `quality=` to
  `store.weekly_review.read_inputs` (default `store.weekly_review.NOT_YET`); the API's `SqlSource.load` and the worker's
  `StoreReviewSource` are the two call sites.
- **Recovered minutes**: for each verified fix ticket (fault code + machine), the fault's stops in the 14 plant days
  before it was done give a per-day rate; minutes saved = rate x days since (max 14) less the minutes still lost, never
  below 0 as a running total. The week figure is saved-by-week-end less saved-by-week-start, so a repeat can make it negative.
- **Meeting mode**: full screen, one section per screen, arrow keys; action items are ordinary tickets (owner required).
- **PDF**: the browser's print dialog; the print stylesheet hides the app chrome and the controls.
