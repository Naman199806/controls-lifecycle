---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A period a machine was not producing; the product says stop, the table is `downtime_event`.
entity: db/migrations/0019_production_events.sql
---

# Stop (downtime event)

A stop is a `downtime_event` row (file import, live, or built from connection signals) with a reason.

## Why this shape

One shape for three sources keeps KPIs unchanged whether the line is imported or connected: a live stop starts an open event and the next running state closes it.

## Shape

- `downtime_event` (`0019_production_events.sql:67`), live columns source, `live_state`, `is_open` (`0024_live_sources.sql:9`).
- Reasons: `stop_reason`, `stop_split` (`0211_stop_reasons.sql:13`, `:32`); causes `stop_cause` (`0227_department_work.sql:46`).
- In rules: `Stop` (`rules/kpi.py:74`), `StopFact` (`rules/fault_match.py:21`).

Citations: `db/migrations/0019_production_events.sql:67`; `packages/rules/src/rules/kpi.py:74`; `services/api/src/api/routes/stop_reasons.py:33`; `services/api/src/api/routes/derived_stops.py`

## Connected to

- **owned-by:** [machine](../plant-model/machine.md)
- **joins:** [oee](../numbers/oee.md), [fix](../work/fix.md), [ticket](../work/ticket.md)
- **looks-like-but-is-not:** [alarm](../live-data/alarm.md)

## Downtime numbers

Every downtime figure goes through one rule and one read (brief 357): `rules/downtime.py` picks the stop log or
failure work orders, `store/downtime.py` reads both, `services/api/src/api/downtime.py` serves it.
`tests/e2e/test_zz_one_downtime_number.py` compares the screens. A new screen reads it the same way.

Brief 364 added the machine pages (`GET /machines/{id}/downtime`), the pilot, go-live and report pages, and
`GET /v1/stops?counted=true`. Stop reasons, the fault-code map and area numbers are views of the stop log: their total
is the stop log's, and they say so when a line is counted from work orders. Nothing adds downtime in the browser.

## One source at a time

A line can hold a live connection's stops and counts and the plant's export of the same days (brief 373). For a line and
a stretch of time one counts: live where it was read, the export where it was not, never both. A person may choose the
export for a stretch (`line_source_choice`). The rule is in `db/migrations/0373_one_source.sql` and nowhere else. What a line's export covers is kept in
`line_export_cover`, written only by triggers when an export changes, so a reader never goes through its history.

**Every number reads `downtime_counted` and `production_counted`, never the tables.** A new reader does the same. The
tables are for writers, lookups of one row by id, "is there any data at all", and the export check (161, 369), which
reads the export alone. `tests/e2e/test_zz_one_source.py` compares the screens.

## Where a live stop starts and ends

An upload works out its own hour again (`routes/connections.py`, `_rebuild`). A stop that was running when that hour
began is worked out from its own start, so it is never cut in two. A stopped machine often sends nothing. The collector
says when it was really reading (`connection_reading`, brief 368): inside a stretch silence means nothing changed; between
two stretches is "not read" (a `connection_gap`), the stop ends there ("not read after this") and a new one starts when
reading returns. A collector older than that: silence counts while it was heard without a break (`heard_since`).

## Every part is counted once (brief 379)

The finished hours must be the same however the values arrive. `tests/property/test_counted_once.py` sends one history
in one piece and in any batches (late, twice, out of order, with the daily removal job between) and compares; CI runs it
with a fixed seed on a pull request and a new one every night (`.github/workflows/counted-once.yml`). The rules it
holds `_rebuild` and `_upload` to:

* A rebuild stops early (`_behind_newer`) only for a catch-up that comes oldest first; the end of the catch-up works out
  where it meets what was sent beside it. Anything else is worked out up to now.
* Quiet hours are built at the next upload: up to 13 hours back always, up to 31 days back only across hours that hold
  no value (reading days of values again in one upload took many minutes).
* The daily job removes nothing after the last value before what is still to come or to be worked out (`holds_from`,
  `pending_from`): the hours between the two are finished only with the waiting value, and need the ones before it.

"Does it add up" on the KPI check page (`GET /lines/{id}/kpi-check/adds-up`, `rules.signals.add_up`) shows one machine's
counter at both ends of a shift beside our parts and what lies between. It only reads.

## A counter that rolls over (brief 382)

`rules.signals.counter_step` tells a wrap from a reset: the last reading near a known limit (999 to 4,294,967,295,
narrowed by the data type the source reports) and parts that fit the ideal cycle time. Anything else is a reset. A
person can set the limit or "reset by hand" per counter (`GET|PUT /connections/{id}/counters`, columns on
`signal_map`, migration 0382); it wins, is on the connection's log and the numbers are rebuilt as far back as raw
values are held. A hand reset right at a limit cannot be told from a wrap.

## If you change this

- **Hits:** OEE and availability, the loss tree, weekly review top stops, fault history matching, shift reports.
- **Does not hit:** stored readings (stops are built from them, not the other way round).

## Surfaces

| Surface | Role |
|---|---|
| Web stops, loss tree, live pages | read and write reasons |

## See

- Source: [db/migrations/0019_production_events.sql](../../../db/migrations/0019_production_events.sql)
