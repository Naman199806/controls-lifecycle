# System map: what is where, and what else moves

Racklore has about 140 API route files, 8 packages, 4 services and 300 briefs. This map answers "where is X, and what
else moves if I change it" in two hops. It cites the tree (`path:line`); it never copies it and never replaces it.
Subject tree: this repo. Entry for the code: [../AGENTS.md](../AGENTS.md).

Colliding words in one line: the Handover tab is the `shift` route; Alert (a person is told) is not Alarm (the machine said it);
asset = machine = equipment; stop = `downtime_event`. Full table in [CONTEXT.md](CONTEXT.md).

## Where to go
| You want to... | Open |
|---|---|
| Know what a word means (Handover, Alert, Alarm, Asset) | [CONTEXT.md](CONTEXT.md) |
| Understand one noun (tenant, line, stop, ticket, OEE...) | the cluster index below, then one card |
| Follow a flow (live data, file ingest, sign-in, KPI, deploy) | [processes/](processes/) |
| Know what a change hits | [effects/CONTEXT.md](effects/CONTEXT.md) |
| Know a folder's contract (reads, writes, imports, CI job) | its `CONTEXT.md`, e.g. [../packages/rules/CONTEXT.md](../packages/rules/CONTEXT.md) |
| See the map walked cold | [walk-test.md](walk-test.md) |
| Start on your first day (run it, one flow, first change) | [../docs/onboarding/first-day.md](../docs/onboarding/first-day.md) |

## Noun clusters (each has a generated `_index.md`)
| Cluster | Holds |
|---|---|
| [plant-model](objects/plant-model/_index.md) | tenant, plant, line, machine, department, person and role |
| [live-data](objects/live-data/_index.md) | connection, signal map, reading, edge buffer batch, alarm, stop |
| [work](objects/work/_index.md) | work order, PM, ticket, handover, alert, fix |
| [numbers](objects/numbers/_index.md) | KPI definition, OEE, weekly review, pilot scorecard |

## Verbs (processes that run)
[live-data-flow](processes/live-data-flow.md), [file-ingest](processes/file-ingest.md),
[sign-in-and-tenancy](processes/sign-in-and-tenancy.md), [kpi-compute-and-explain](processes/kpi-compute-and-explain.md),
[deploy-and-rollback](processes/deploy-and-rollback.md).

## Rules for this folder
- Cards cite source files; if a card and the code disagree, the code wins and the card is wrong. Fix the card.
- `status: verified` carries a date and a commit. Cards were verified at `4e71a511`.
- Never edit `_index.md` by hand: `python -I map/_tools/index.py map/objects/<cluster>`.
- CI (`map.yml`) runs `python -I map/_tools/links.py .` and fails if a package or service has no `CONTEXT.md`.
- Schema: [_meta/schema.md](_meta/schema.md). Templates: [_templates/](_templates/).
