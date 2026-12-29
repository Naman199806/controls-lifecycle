---
type: process
status: verified
verified: 2026-12-20 @ 4e71a511
description: A PLC, OPC UA, MQTT, SQL or MES value becomes stops and OEE, read-only end to end.
consumes: [../objects/live-data/connection.md, ../objects/live-data/signal-map.md]
produces: [../objects/live-data/reading.md, ../objects/live-data/stop.md, ../objects/numbers/oee.md]
---

# Live data flow

A PLC, OPC UA, MQTT, SQL or MES value becomes a live KPI, read-only end to end.

## Input → Movement → Output

Input: values read from a plant source on the plant PC. Movement: map, normalise, buffer, upload, guard, derive states and stops. Output: stops and OEE for the line.

## Why this shape

Each hop can fail on its own, so each keeps its own copy: the plant PC buffers (nothing lost in an outage), the API dedupes (a resend is safe) and rules guard counters, units and gaps before any KPI (a bad counter never becomes OEE).

## Steps

1. A person creates a connection on the web and, on the plant PC, types its address and password (`collector connection set`, `collector/live/cli.py`). The installed service (`collector/live/supervisor.py`) runs it: the web says "waiting for its password on the plant PC" until then. It reports the test result, and a person confirms the signal map. The collector holds credentials locally and keeps the approved map on disk for a restart without internet.
2. The collector reads the source read-only (`collector/sources/`, `collector/opcua/`, `collector/mqtt/`) and fetches the confirmed map (`mapping/uplink.py:132`). A historian (PI, Canary, InfluxDB, Ignition) is read the same way, and `collector/sources/historian/backfill.py` can also pull a past date range for the mapped tags, day by day and resumable, into the same buffer (step 3): its batches go up flagged `late`.
3. Values are normalised (`normalize/normaliser.py:70`) and stored in the SQLite buffer as a frozen batch (`mapping/buffer.py:63`).
   The runner also checks that values are still arriving (`mapping/watchdog.py`): if not, it subscribes again, and health reports "quiet" or the resubscribe (`routes/connections.py`, shown as data-health warnings).
4. The uplink posts oldest first to `POST /connections/{id}/collector/signals`, at most 5000 per call (`routes/connections.py:688`); health goes to `.../collector/health`.
   After a dropped link (brief 336) the collector takes its subscription back, else asks for history, and posts what it cannot get back to `.../collector/gaps` (`connection_gap`). KPIs and the trust label leave a gap out: neither running nor stopped. The line's page, the KPI page, both handovers, the weekly review and the cockpit say how long was not read and on which machines (brief 358, one read: `store/not_read.py`); a signed handover keeps the line. A full collector buffer records what it drops as such a gap. The collector also keeps when each connection was really being read (brief 368, `connection_reading`): time between two such stretches is the same gap.
5. The API saves `connection_signal` rows, deduped on (connection, address, ts) (`store/connections.py:386`).
6. When the connection is on, each upload rebuilds the hours it touched. A collector sending what it kept is the exception (brief 363, `services/api/src/api/catch_up.py`, `connection_catch_up`): its backlog is stored as it arrives and worked in once for each hour of the plant, two backlog uploads at a time, a company that comes later going next, and the line, KPI and handover pages say how far it has got (`GET /lines/{id}/catch-up`). Live values go first (brief 372): the collector sends a backlog batch on its own thread and keeps sending what it reads now while that batch waits. An upload's rebuild gives `rules.signals` one machine's values at a time and works out only events and counts (`_events_and_counts`; the preview still uses the whole report). The rebuild: `routes/connections.py` calls `rules.signals` (`:369`, `:417`, `:431`; module `rules/signals.py`) to build run events and stops into `downtime_event` and `production_run` with `connection_id`. Counter, gap and unit guards live in `rules/ingest_guards/pipeline.py:30`.
   The same rebuild writes what each mapped machine is doing now into `live_source` (brief 345, `set_live_states`), which the map, the floor screen and the machine card read; a heartbeat keeps it current. Nothing is counted before a machine's first reading, and a source whose clock runs behind is counted only as far as its own time has reached.
   A source's own clock (brief 366): the collector sends how far live values are from when they arrive (`mapping/clock.py`, a `source_clock` block in the connection health; never for history or catch-up), a fixed rule says behind, ahead, jumping or cannot tell, and data health, the connect page, the machine card and the line pages say it. A person may accept a correction; Racklore never sets a clock.
7. `GET /lines/{id}/kpis` computes OEE, downtime by reason and MTBF from those rows with `rules.kpi.line_report` (`routes/kpis.py:377`); alert rules read the same stops (`rules/live_alerts/`). `rules.live_kpi.live_line_oee` (`rules/live_kpi.py:116`) has no caller outside tests at this commit: see [oee](../objects/numbers/oee.md).
8. Older path, still live for one page: `POST /collector/samples` and `/collector/events` fill `live_source` (`routes/collector_ingest.py:120`, `:150`), and `GET /lines/{id}/live` reads machine states and today's downtime from it through `store.live` (`routes/live.py:168`, `:184`).

## If you change this

- **Hits:** collector release and upgrade, the signal map shape, data-health, line OEE, alerts built on stops, perf budgets (`tests/perf`).
- **Does not hit:** file ingest (a different path), tickets, the weekly review's frozen snapshots until the next snapshot is built.

## Points in from outside

- **Collector installer** on plant PCs (`.github/workflows/collector-installer.yml`; its weekly rig in `services/collector/packaging/rig/` also drives `/api-keys`, `/connections`, `/collector-fleet` and the releases): a new endpoint or auth rule needs a collector release.
- **Plant servers** (PLC, OPC UA, broker) are read-only peers; their address changes are config on the plant PC, not in this repo.
- **plantsim** and `plant-rig.yml` rehearse this flow in CI; the pilot rehearsal (`tests/rehearsal/`, weekly) compares every number with what the simulated plant did.
- **Bad-day drills** (`tests/chaos/`, `chaos.yml`) break it (API, database, power, network, disk, clock) and count every reading; runbook [bad-days](../../docs/runbooks/bad-days.md).

## Surfaces

| Surface | Role |
|---|---|
| Collector on a plant PC | reads sources, buffers, uploads |
| API | ingests |
| Worker | health and alert scans |
| Web live and data-health pages | show |

## See

- Objects: [connection](../objects/live-data/connection.md), [signal-map](../objects/live-data/signal-map.md), [reading](../objects/live-data/reading.md), [edge-buffer-batch](../objects/live-data/edge-buffer-batch.md), [stop](../objects/live-data/stop.md), [oee](../objects/numbers/oee.md)
- Source: [services/collector/README.md](../../services/collector/README.md), [docs/collector.md](../../docs/collector.md)
