# tests/chaos

One job: bad-day drills. Break one thing under a live SIMULATED line and count every reading afterwards (brief 305).

## Reads
- The simulated PLC's own truth file (what it published), our API, and our drill database (read only).

## Does
`drill.py` runs eight drills on a Docker stack (`docker-compose.yml`: API, web, Postgres, the real collector, plantsim's OPC UA server): API kill, Postgres restart, power loss, network cut, disk 95% full, clock 10 min off, and the PLC link cut with and without history on the server (brief 336: exactly once with history; without it, a short cut loses nothing and a long one is a recorded gap). `core.py` judges and writes the report.
`clock_stress.py` moves the clock under the real collector many times (real libfaketime) and fails on a stall, any missing reading or any watchdog resubscribe. The clock file is replaced in one step (`core.set_clock`): libfaketime can end the collector if the file is written in place while read (`clock_race.py` shows both, in CI). `dump.py` also logs CLOCK FAULT when the faked process's monotonic clock disagrees with the kernel's, and saves the collector's thread stacks and tasks when a drill does not recover. `.github/workflows/clock-repeat.yml` runs the stress and the clock drill 10 times, nightly and on PRs touching the collector.

## Writes
`out/` (results, logs; not committed) and the CI job summary. Nothing toward any plant system.

## May import
Tests may import any package. `edge.py` imports only the collector.

## Checked by
`.github/workflows/chaos.yml` (nightly, and PRs touching the collector, ingest or store). Unit tests: `pytest tests/chaos`.

See also: [the runbook](../../docs/runbooks/bad-days.md), [live data flow](../../map/processes/live-data-flow.md).
