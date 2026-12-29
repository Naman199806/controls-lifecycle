# tests/rehearsal

One job: everything a first plant will do, from nothing, on a **simulated** plant, and every number at the end compared
with what the plant did (brief 345). It proves the software and the steps. It does not prove a real plant.

## Reads
- The real stack (`tests/stack/stack.py`), the certificates and proxy of the install rig
  (`services/collector/packaging/rig/net.py`), the simulators of `services/plantsim`. Synthetic data only.

## Does
| File | What |
|---|---|
| `run.py` | starts it all; `--no-web` does the setup through the API (numbers only) |
| `journey.py` | the steps of `docs/pilot` by clicking, counted and pictured |
| `plant.py` | 14 machines over OPC UA and MQTT, scripted stops, dropped links, a PLC that goes away, a clock 7 minutes behind |
| `clocks.py` | one more source an hour behind (on its own line), and that only the wrong clocks are flagged (366) |
| `truth.py` | what the plant did, from its own publish log (pure) |
| `reconcile.py` | product against truth: exact counts, rounding-only tolerance; only a gap the product shows takes time out |
| `collectorpc.py` | the collector as its own program behind a proxy that re-signs HTTPS |
| `book.py` | the record: steps, seconds, clicks, pictures, the report |
| `files.py` | the sample files the plant hands over |
| `test_short_numbers.py` | a really full collector buffer loses nothing without a gap (pure) |
| `outage.py`, `test_long_outage.py` | a week with no server for 60 machines: every value back exactly, rows, bytes and speed measured (362) |
| `catch_up.py`, `catch_up_server.py` | what one backlog batch costs on the real API and Postgres, by part (363) |
| `catch_up_week.py` | 60 machines back after a day or a week, sent by the collector's own buffer and uplink: hours taken, live delay, pages, every stop and part, where each upload's time went, peak memory; fails above 3 h (363, 372, CI `catch-up.yml`) |
| `catch_up_numbers.py` | main's code against the branch on one runner (every row the same), and the weekly runs listed one after another (372) |

## Writes
`--out`: `report.md`, `report.json`, `pictures/`, the collector's log. Nothing else; temporary folders are removed.

## Rules
A number that differs is a finding: fix the product or list it. Never widen a tolerance to pass.

## Checked by
`.github/workflows/rehearsal.yml`: weekly, by hand, and on a change here. Its Windows job is the collector installer's
build and lifecycle. Locally: `pytest tests/rehearsal` (the pure parts). The whole run takes about half an hour.
