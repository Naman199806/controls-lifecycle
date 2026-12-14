# First plant live in a day (brief 207)

One guided path from "signed up" to "first real downtime number and first routed ticket". Everything below is
**read-only toward plant systems**: Racklore never writes to a PLC, MES or CMMS, and nothing here is decided by an AI.

## The pages

| Page | Who | What |
|---|---|---|
| `/go-live` | controls engineer, line owner | The checklist for a plant (ten items), the rehearsal report, links to the day-one timeline |
| `/go-live/timeline` | engineer, plant contact | The suggested day. **Print or save as PDF** gives the one-page version for the plant contact |
| `/go-live/pilots` | platform admin | Pilot health: per pilot plant, days since the last data, open tickets, people active this week, KPIs; a pilot that goes quiet is flagged first |
| `/admin/go-live` | platform admin | The platform doctor (brief 138): env and services. Unchanged |

## The ten checklist items

Each is **done / partly done / to do**, says what is missing, and has one button to the page that fixes it. Statuses are
decided by fixed rules in `apps/web/features/go-live/checklist.ts` from counted facts (`GET /go-live/plants/{id}/facts`).

| Item | Done when |
|---|---|
| Plant and shifts set | the plant has a name and a line has a shift pattern |
| First line added | a line finished the Add-a-line setup (brief 196) |
| Machine records | every critical (class A, criticality 4 to 5) machine has at least **6 of the 9** record items (brief 197) |
| Team owners set | at least one team, and every critical machine has an owner (brief 200) |
| Data connected | a connection is mapped, signals are mapped to machines, and one has sent a value in the last day (brief 199) |
| One shift of data in | readings exist in enough distinct hours to cover one shift (hours with a reading, divided by the shift length, rounded down: a gap never counts) |
| First downtime number | at least one unplanned downtime event is stored |
| First ticket routed and accepted | a ticket has a team and is accepted (an assignee, or no longer "new") |
| Line book key facts | a line owner, the bottleneck station, and fault codes or documents on a machine |
| People invited with roles | at least two people besides you (members or pending invites) in at least two roles |

## Honest labels

- **Simulated or sample data** is flagged by name: a line set up from the sample, or a mapped connection whose label contains
  "simulated", "plantsim" or "plant in a box". Name the simulator's connection that way. Items it touches show **Simulated**.
- **All ten green on simulated data is a rehearsal, not a live plant.** The page says so and never shows "Live".
- **First numbers are not trusted yet.** One shift shows "First shift, not yet trusted"; 2 to 4 shifts show "N of 5 shifts, not yet
  trusted"; from 5 shifts of data the label drops. Do not quote a number outside the plant before then.

## Rehearsal (before connecting real equipment)

One simulated shift played on **the plant's own stations and mapped tags**. A wrong mapping shows up here, not on the floor.

```sh
# on a laptop that can reach the API (RACKLORE_API_KEY or RACKLORE_API_TOKEN in the environment, never printed)
python -m plantsim rehearse --api https://<api> --plant <plant id> --upload --report out/
# or offline, from a saved setup (GET /go-live/plants/<id>/rehearsal-setup):
python -m plantsim rehearse --setup setup.json --report out/
```

It checks: stations have tags, every tag has a valid role and a unique address, stops and downtime minutes found from the
mapped run state match the simulated shift, output can be counted, faulted stops carry a fault code. Exit code 0 = all pass.
`--upload` stores the report (`POST /go-live/plants/{id}/rehearsal`); the server refuses any report that is not marked
simulated. The page shows the newest one under a "SIMULATED TEST" label. A pass says nothing about the plant's network,
PLC program or tag names.

## Pilot health (admin)

`GET /admin/pilot-health` (scope `admin`). **Quiet** = no reading for 2 days or more, or none ever after the first day.
Simulated pilots are labelled and never flagged quiet. Days since data comes from the connection's and signals' last seen time.

## Day one, hour by hour

Morning: plant, shifts, first line, critical machine records. Midday: rehearsal, then connect read-only with plant IT and map
every signal. Afternoon: teams and owners, invite people, line book, first shift, first ticket. Next day: review the first
downtime number with the line owner. The same schedule is on `/go-live/timeline`, and a test keeps it covering all ten items.

## Tests

`apps/web/features/go-live/*.test.ts` (rules, timeline), `services/api/tests/test_go_live_routes.py`,
`services/plantsim/tests/test_rehearse.py`, `tests/e2e/test_go_live.py` (empty plant to all green on real Postgres with RLS),
`tests/browser/specs/go-live.spec.ts` (checklist, rehearsal, printable page, pilot health, 390 px).
