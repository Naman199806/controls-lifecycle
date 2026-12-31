---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: One raw value of one tag at one time; the base of every live number.
entity: packages/store/src/store/connections.py
---

# Reading (signal sample)

There are two storage paths for the same idea: live-connection values (current: `connection_value`, with `connection_signal` for those not moved yet) and `process_sample` rows with a `live_source` (older).

## Why this shape

Raw values are kept so a KPI can be traced to them and a person can preview events before turning a connection on. Rows dedupe on (connection, address, ts) so a resent batch is safe.

## Shape

- Current (brief 381, `0381_live_value_narrow.sql`): `connection_value(series_id, ts, value)` under `connection_series(connection, address)`, one index, about 108 bytes a value. `connection_signal` is the old table, read beside it until `python -m worker.move_values` has emptied it. Read through `connections.values_at` / `first_values` / `newest_ts` or the view `connection_signal_all`; never one table alone. A condition, order and limit must go inside each half, or Postgres reads the whole signal.
- Older: `POST /collector/samples` to `live.save_samples` into `process_sample` with source file, opcua or mqtt (`routes/collector_ingest.py:120`, `store/live.py:194`, `0020_process_parameters.sql:84`, `0024_live_sources.sql:15`).
- Guards before KPIs: `rules/ingest_guards/` (counters, gaps, units, timeline).

Citations: `packages/store/src/store/connections.py:386`; `packages/store/src/store/live.py:194`; `services/api/src/api/routes/collector_ingest.py:120`; `packages/rules/src/rules/ingest_guards/pipeline.py:30`

## Parts made while not read (brief 383)

A counter that moved across a stretch nothing was read for says how many parts were made, not when. They are kept in
`parts_not_read` (`db/migrations/0383_parts_not_read.sql`: machine, from, to, number), written with the hours around
them by `connections.replace_derived`, never spread over hours. `rules.signals.parts_not_read` is the one rule for a
shift, a day or a run: a stretch inside it is part of its number, one across its edge is named and added to neither.
Availability, performance and OEE never use them. A new screen that shows parts for a shift or longer reads
`store.parts_not_read.for_line` and applies that rule.

## Connected to

- **owned-by:** [connection](../live-data/connection.md)
- **looks-like-but-is-not:** [edge-buffer-batch](../live-data/edge-buffer-batch.md) (the on-disk copy before upload)

## If you change this

- **Hits:** stops, counts, OEE (and, for the `live_source` path, the live page), data-quality events, the data-health page, retention (`packages/store/src/store/timeseries/retention.py` removes `tag_reading` rows past the company's raw setting, `db/migrations/0322_retention_every_row.sql`; `/admin/health` shows when it is behind, `services/api/src/api/core/tenant_health.py`).
- **Does not hit:** tickets and work orders (they never read raw values).

## Points in from outside

- The `live_source` path (`/collector/samples`, `/collector/events`, `collector/opcua`, `collector/mqtt`) is **leftover** as the way to connect a line, but it is not dead: installed collectors still call it and `GET /lines/{id}/live` reads its states and downtime (`routes/live.py:184`). Do not remove it without a collector release and a new source for that page.

## Surfaces

| Surface | Role |
|---|---|
| Collector | writes through the API |
| rules.signals and ingest_guards | read |
| Web live and data-health pages | read |

## See

- Source: [packages/store/src/store/connections.py](../../../packages/store/src/store/connections.py)
