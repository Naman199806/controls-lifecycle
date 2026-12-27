# Line simulation (brief 102)

"This fix lifts line OEE from 82.0% to 82.6% (P10–P90 +0.2 to +1.1 points), and the bottleneck moves to the cap
press" is what convinces a plant manager. The simulation tab (`/lines/{id}/simulate`) tries an improvement on a
model of **one line**, built from that line's own data, before anyone buys anything.

## What it is

| Piece | Where |
|---|---|
| Engine: model, simulation, what-if, calibration, build from data | `packages/rules/src/rules/line_sim.py` |
| Storage: one editable model per line, every run | `packages/store/src/store/line_models.py`, `db/migrations/0036_line_models.sql` |
| HTTP | `services/api/src/api/routes/line_sim.py` |
| Screen | `apps/web/app/lines/[id]/simulate/`, `apps/web/features/line-sim/` |

No AI computes or states any number here. AI proposals (brief 78) are only an input: a proposal's loss becomes a
model change that the engineer can edit.

## The model

A serial line: stations in machine order with a finite buffer between each pair.

| Per station | From the data (default) | Engineer edits |
|---|---|---|
| Running cycle time | ideal cycle from production rows ÷ the line's measured performance | yes |
| Machines side by side | 1 | yes ("second machine") |
| Scrap rate | this machine's counts; else the line's scrap at the last station | yes |
| Stop modes | unplanned stops by reason: stops per operating hour, mean minutes, CV of durations | via what-ifs |
| Buffer to the next station | unknown: 0, and listed under "Still to enter" | yes |

Whole-line stops (no machine) halt every station; they are time-based. Planned downtime is outside the run, as in
`rules.kpi` (ISO 22400). `missing` lists everything the data could not give.

## The engine

Fluid-flow discrete-event simulation (Gershwin, *Manufacturing Systems Engineering*, 1994): between events every
rate is constant, so a run is exact for the model (no time step).

- A station produces at `machines up × 60 / cycle` parts per minute. It is **starved** when the buffer before it
  is empty and **blocked** when the buffer after it is full; rates are solved to a fixed point every event.
- Stops are **operation-dependent**: a station's stop clock runs only while it works. Time between stops is
  exponential; durations are lognormal with the observed mean and CV (CV 0 = always the mean). A station's modes
  share one clock (exactly equivalent for exponential times) and the reason is drawn by its share of the rate.
- **OEE** = good units × line ideal cycle / planned production time. **Bottleneck**: the station least often
  starved or blocked (active-period method, Roser, Nakano & Tanaka, 2001), reported as the share of runs it
  limited the line.

## Deterministic and reproducible

- Every run has a **seed**; each replication and each station gets its own seeded stream (keyed by seed,
  replication and station), so the same model + seed + settings give the same numbers on any machine.
- A what-if runs the baseline and the changed line on the **same streams** (common random numbers). A change to one
  station leaves every other station's draws as they were, so the P10–P90 of the paired differences is tight.
- Each run stores its inputs (model + changes), outputs, seed, replications, horizon, `engine_version`
  (`line-sim-1.0`) and `model_version` (a hash of the model) in `sim_run`.
- "Bottleneck shifts" is only claimed when the new bottleneck limits the line in at least 60% of runs; otherwise
  the result says there is no clear bottleneck.

## Calibration

`POST /lines/{id}/sim-model/calibrate` replays the planned production minutes of the window the model was built
from and compares the simulated median OEE with the actual OEE from `rules.kpi`. Within **5 OEE points**
(the stated tolerance; settable 0–50) the model is `calibrated`; otherwise `not_calibrated`, and every what-if on
it carries a warning. Any edit clears the calibration. A model built without production counts is `no_data`.

## What-if → payback

A change is one of: fewer or shorter stops of a reason (`reduce_stop`), faster cycle (`cycle`), bigger buffer
(`buffer`), more machines in a station (`add_machine`), less scrap (`scrap`). From a proposal, the default change is
its loss (machine, reason) with the middle of its expected reduction; the engineer overrides by entering changes.

Results: OEE, good units per hour and the bottleneck before and after (P10/P50/P90), the OEE change in points
(paired P10–P90), and **recovered minutes per week** = extra good units × line ideal cycle, scaled to the model's
planned minutes per week. `POST /sim-runs/{id}/apply-to-proposal` feeds that range into the proposal's
`rules.payback` inputs (`loss = P90`, `reduction = P10/P90 .. 1`), replacing "loss × guessed reduction".

## Try a change from a machine (brief 347)

"What if this stopped less?" (line map machine card, the KPI page's biggest loss, a project) opens the Simulate page
with that machine and stop chosen. Three choices: fewer stops of the kind, a shorter stop, more room for parts after
the machine. `POST /lines/{id}/try-change` answers with the OEE change (P10 to P90, the same paired runs as above),
extra minutes a week, which machine would then limit the line, the readings and days used and every assumed value.

No number is given (`rules.try_change`) without measured OEE, at least 5 production days, at least 5 stops of the
kind at that machine, a data-based cycle time for every station and, for the buffer choice, a machine after it.
When the model does not reproduce the measured OEE within the calibration tolerance, the answer says so.

A try can be kept as an improvement project (`project_estimate`, insert-only). Once the project is marked done, its
result check (`rules.project_impact`, at least 10 production days each side) is shown beside the estimate. It is the
whole line's change, so other things done in those days count too.

## Limits

At most 30 stations, 30 stop reasons each, 200 replications, a horizon of 31 days, and a work budget per request
(replications × expected events) so a run stays request-sized (a heavy six-station line replays a month at 20
replications in about 5 s). Bigger studies belong on the worker (a `line_sim` job kind is a follow-up).
Read-only toward the plant: models come from copies of MES exports; nothing is written to a PLC, MES or CMMS.

## Not modelled (yet)

Changeovers and product mix, shift patterns inside the horizon, failure-mode dependence, rework loops, operators
as a shared resource. Calibration is the check that the simplifications hold for a given line.
