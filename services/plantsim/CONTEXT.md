# plantsim

One job: a simulated plant for tests: fake PLCs, OPC UA and MQTT servers, faults, scenarios.

## Reads
- Scenario and fault definitions (`src/plantsim/scenarios/`, `faults/`).

## Does
Serves synthetic plant data (`servers/` incl. simulated PI Web API and InfluxDB historians with 90 days of a sample line, `line.py`, `bigplant.py`) so collector, API and perf tests run with no customer data.

## Writes
Nothing outside test runs.

## May import
Not a root package in `.importlinter`, so no import contract applies. Keep it to test support: nothing imports it from product code.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
`.github/workflows/plant-rig.yml` (`pytest -q services/plantsim`, plant-in-a-box e2e) and `perf.yml` (year-of-data budgets).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

`OpcuaPlc(history=True)` keeps an hour of history and answers HistoryRead (brief 336). It also moves publishing to the new session on TransferSubscriptions, which asyncua's server does not do by itself.
