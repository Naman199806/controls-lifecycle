---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A live, read-only source for one line (OPC UA, MQTT, SQL, PI, MES, native PLC); a person turns it on after mapping.
entity: db/migrations/0045_connections.sql
---

# Connection

A connection is a named read-only source for a line, with a status that moves draft, tested, mapped, on, off.

## Why this shape

Secrets never reach the cloud: a connection stores only a kind and a label. The address and credentials are typed on the plant PC (`collector connection set`, brief 334) and stay there; until then the collector reports `waiting` and the web says it is waiting for its password. A person confirms every mapped signal before it counts.

## Shape

- `connection(kind, endpoint label, status, last_seen, health, browse result, automation rules)` (`0045_connections.sql:19`).
- `connection_event` health log (`:74`); `connection_signal` raw values, deduped on (connection, address, ts) (`:94`).
- `connection_gap` (`0336_connection_gap.sql`, brief 336): a stretch that could not be read after a dropped link; left out of the derived stops and runs.
- `connection_reading` (`0368_connection_reading.sql`, brief 368): the stretches the collector recorded on the plant PC as really read. Sent with uploads and heartbeats (`reading`); the holes between them are written to `connection_gap`, and nothing is rebuilt past the last moment read. `health.reading` marks a collector that keeps them.
- `clock_correction` (`0366_clock_correction.sql`, brief 366): a person's accepted shift of one source's times from a date, applied while numbers are worked out (`services/api/src/api/source_clock.py`); stored values keep their own time. The judged clock state is in `health.clock` (rule: `packages/rules/src/rules/source_clock.py`); read with `GET /clocks`.
<<<<<<< HEAD
- `machine_test` and `machine_test_tap` (`0374_machine_test.sql`, brief 374): one guided "Test on one machine" run and what a person tapped at the machine, kept apart from the measured values. Verdicts are worked out on read by `packages/rules/src/rules/machine_test.py`; routes in `services/api/src/api/routes/machine_tests.py`. Real machine or simulator is read from the label, the sample line and the browse list, so a change to plantsim's tag names must change `SIMULATOR_MARKS`.
<<<<<<< HEAD
- Old raw values go (brief 376, `0376_live_value_retention.sql`): the daily `worker.ts_maintenance` removes `connection_signal` rows older than the company's `ts_settings.raw_days`, keeping per address the newest value and the one in force at the line. `connection.raw_removed_before` is that line: `_rebuild`, a clock correction and data health never reach behind it. `connection_data_hour` keeps which hours had values. A machine test nobody opened is judged first (`jobs_timeseries.settle_machine_tests`). Anything new that reads `connection_signal` further back than a day must handle the line (`connections.kept_from`) or the hours table.
=======
- `machine_test` and `machine_test_tap` (`0374_machine_test.sql`, brief 374): one guided "Test on one machine" run and what a person tapped at the machine, kept apart from the measured values. Verdicts are worked out on read by `packages/rules/src/rules/machine_test.py`; routes in `services/api/src/api/routes/machine_tests.py`. Real machine or simulator is read from the source's own identity (`connection_identity`), the label, the sample line and the browse list, so a change to plantsim's tag names must change `SIMULATOR_MARKS`.
- `connection_identity` (`0377_connection_identity.sql`, brief 377): what the source says it is, first and last seen, and the last change with what it said before. Cleaned and compared by `packages/rules/src/rules/source_identity.py`; simulators by name in `known_simulators.py`; `GET /connections/{id}/identity`; the worker sends one alert per change. A claim, not a proof; nothing is blocked. See [source-identity](../../../docs/connect/source-identity.md).
>>>>>>> origin/Naman199806/377-The-PLC-says-who-it-is
=======
- Before a connection exists (brief 378): the public page `/before-visit` (`apps/web/features/before-visit/rules.ts`, stores nothing) and `collector reach <address>` (`services/collector/src/collector/reach.py`) say whether a controller can be read. A new driver changes both and section 6 of `docs/connect/field-guide.md`.
>>>>>>> origin/Naman199806/378-Know-before-you-go
- `downtime_event` and `production_run` gain `connection_id` and a trace, source `connection`.

Citations: `db/migrations/0045_connections.sql:19`; `packages/store/src/store/connections.py:51`; `services/api/src/api/routes/connections.py:490`, `:669`, `:688`

## Connected to

- **owned-by:** [line](../plant-model/line.md)
- **owns:** [signal-map](../live-data/signal-map.md), raw `connection_signal` values
- **looks-like-but-is-not:** `live_source` (`0024_live_sources.sql:15`), the older per-machine OPC UA and MQTT upload path that still feeds the live page; see [reading](../live-data/reading.md)

## If you change this

- **Hits:** the setup wizard, the installed service's supervisor (`services/collector/src/collector/live/`, which lists connections with `GET /collector/connections`), a new kind also needs the DB check (`0334_connection_native_plc.sql`), the API `Kind`, the web `KINDS` and `mapping/config.py`; collector map and signals endpoints, health on the data-health page, OEE and downtime for that line (`GET /lines/{id}/kpis`).
- **Does not hit:** file imports (they never create a connection); alert rules (they read the stops a connection produces, not the connection).

## Points in from outside

- **The collector installer on plant PCs** (`collector-installer.yml`, `docs/pilot/collector-install.md`) calls `/collector/connections` and `/connections/{id}/collector/*`; a path or auth change breaks every installed agent until it updates.
- **The plant's own PLC, OPC UA server or broker** is only ever read.

## Surfaces

| Surface | Role |
|---|---|
| Web add-data and data-health pages | read and write status |
| Installed collector service | lists connections, runs the ones set up on its PC, fetches the map, posts signals and health |
| Worker | scans health |

## See

- Source: [db/migrations/0045_connections.sql](../../../db/migrations/0045_connections.sql)
- Process: [live-data-flow](../../processes/live-data-flow.md)
