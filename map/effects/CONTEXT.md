# effects: changing X? open these cards

One job: say which cards to open before a change. It points; it does not copy waterfalls. If it and a card disagree, fix the card.

## Inputs
- Reference (every run): `../objects/CONTEXT.md`

## Changing a noun
| If you are changing | Open first | Then check |
|---|---|---|
| A tenant table, an RLS policy, a role | [tenant](../objects/plant-model/tenant.md), [person-and-role](../objects/plant-model/person-and-role.md) | [sign-in-and-tenancy](../processes/sign-in-and-tenancy.md) |
| The floor drawing of a line (positions, footprints, links) | [line-layout](../objects/plant-model/line-layout.md), [line](../objects/plant-model/line.md) | [machine](../objects/plant-model/machine.md) |
| Plant, line or machine shape | [line](../objects/plant-model/line.md), [machine](../objects/plant-model/machine.md) | [connection](../objects/live-data/connection.md), [ticket](../objects/work/ticket.md) |
| Departments or the org seat model | [department](../objects/plant-model/department.md) | [kpi-definition](../objects/numbers/kpi-definition.md) |
| A collector endpoint, batch format or auth | [connection](../objects/live-data/connection.md), [edge-buffer-batch](../objects/live-data/edge-buffer-batch.md) | [live-data-flow](../processes/live-data-flow.md) |
| The signal map or a role (run state, count, fault) | [signal-map](../objects/live-data/signal-map.md) | [stop](../objects/live-data/stop.md), [oee](../objects/numbers/oee.md) |
| Stored readings or ingest guards | [reading](../objects/live-data/reading.md) | [live-data-flow](../processes/live-data-flow.md) |
| Stops or stop reasons | [stop](../objects/live-data/stop.md) | [oee](../objects/numbers/oee.md), [fix](../objects/work/fix.md), [weekly-review](../objects/numbers/weekly-review.md) |
| Alarm handling | [alarm](../objects/live-data/alarm.md) | [alert](../objects/work/alert.md), [fix](../objects/work/fix.md) |
| Tickets, close flow, fault history | [ticket](../objects/work/ticket.md), [fix](../objects/work/fix.md) | [handover](../objects/work/handover.md) |
| Alerts, quiet hours, routing | [alert](../objects/work/alert.md) | [alarm](../objects/live-data/alarm.md) (usually not) |
| The Handover tab or ownership handover | [handover](../objects/work/handover.md) | [person-and-role](../objects/plant-model/person-and-role.md) |
| Work orders, CMMS import, PM | [work-order](../objects/work/work-order.md), [pm](../objects/work/pm.md) | [file-ingest](../processes/file-ingest.md) |
| OEE or a KPI formula | [oee](../objects/numbers/oee.md), [kpi-definition](../objects/numbers/kpi-definition.md) | [kpi-compute-and-explain](../processes/kpi-compute-and-explain.md) |
| Weekly review or the pilot scorecard | [weekly-review](../objects/numbers/weekly-review.md), [pilot-scorecard](../objects/numbers/pilot-scorecard.md) | [oee](../objects/numbers/oee.md) |
| An uploaded file format | [file-ingest](../processes/file-ingest.md) | `packages/parser/CONTEXT.md` |
| Release, rollback, migrations | [deploy-and-rollback](../processes/deploy-and-rollback.md) | `db/CONTEXT.md` |

## What points into the repo from outside
Nothing in the tree names these, so each is recorded on the card it hits (section "Points in from outside").

| Outside consumer | Recorded on |
|---|---|
| Supabase (Postgres, Auth, JWT secret, SSO and SCIM at the customer IdP) | [tenant](../objects/plant-model/tenant.md), [person-and-role](../objects/plant-model/person-and-role.md), [sign-in-and-tenancy](../processes/sign-in-and-tenancy.md) |
| Collector installer and installed collectors on plant PCs; plant PLC, OPC UA, MQTT servers | [connection](../objects/live-data/connection.md), [edge-buffer-batch](../objects/live-data/edge-buffer-batch.md), [live-data-flow](../processes/live-data-flow.md) |
| The old `/collector/samples` path still used by installed collectors | [reading](../objects/live-data/reading.md) |
| Browsers' Web Push subscriptions | [alert](../objects/work/alert.md) |
| Render, Netlify, GitHub Actions secrets and dashboards | [deploy-and-rollback](../processes/deploy-and-rollback.md), [tenant](../objects/plant-model/tenant.md) |
| Customers and developers calling the public API v1 or webhooks (brief 296) | not mapped yet; start at `services/api/README.md` |

## Check
`python -I map/_tools/links.py .` passes. Re-verify a row against the cards when a card changes.
