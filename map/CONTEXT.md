# How to walk the map, the universes, and names that collide

One job: tell a cold reader how to use the map and which words mean two things.

## Inputs
- Reference (every run): `_meta/schema.md`

## Walk
1. Entry file `AGENTS.md` (repo root) routes here; this folder's `AGENTS.md` lists clusters.
2. Open a cluster `_index.md`, then one card. A card's "If you change this" is the first-order waterfall.
3. Before a change open `effects/CONTEXT.md`. Entry file plus one hub plus one card stays under about 8,000 tokens.

## Universes
| Universe | Meaning | Examples here |
|---|---|---|
| live | In force. Implement and cite against these. | `connection_signal` path, `ticket`, `fault_fix` |
| leftover | Present and served, no longer the main path. Touch only if in scope. | `live_source` and `POST /collector/samples` (0024): installed collectors still call it and `GET /lines/{id}/live` still reads it: [reading](objects/live-data/reading.md) |
| ghost | Named, not wired. Do not build on it. | `NotImplementedYet` and the 501 branch of `/ingest/file` (`services/api/src/api/routes/ingest_registry.py:32`, `routes/ingest.py:31`); nothing raises it. `rules.live_kpi.live_numbers` (`packages/rules/src/rules/live_kpi.py:294`): tested, no service calls it: [oee](objects/numbers/oee.md) |

## Name collisions (product word vs code word)
| Product says | Code says | Card |
|---|---|---|
| Handover (line tab, daily meeting) | route segment `shift`, `shift_report` | [handover](objects/work/handover.md) |
| handover (a person leaves, items move) | table `handover`, `/line-hub/members/{id}/handover` | [handover](objects/work/handover.md) |
| Machine, asset, equipment | table `machine`, `machine_record`, route `machines`, web `equipment` | [machine](objects/plant-model/machine.md) |
| Stop, downtime | table `downtime_event`, type `Stop` | [stop](objects/live-data/stop.md) |
| Alarm (the machine said it) | `alarm_event`, `alarm_map` | [alarm](objects/live-data/alarm.md) |
| Alert (a person is told) | `alert`, `alert_rule`, `alert_event`, `alert_fire` | [alert](objects/work/alert.md) |
| Tag map, signal map | `signal_map`, `load_signal_map`; also `parser.tagmap` | [signal-map](objects/live-data/signal-map.md) |
| Work order (imported) vs ticket (native) | `work_order` vs `ticket` | [work-order](objects/work/work-order.md), [ticket](objects/work/ticket.md) |
| Fix, fault history | `fault_fix`, route `fault_history` | [fix](objects/work/fix.md) |
| Department (org) vs department (screen) | `org_department` vs web `departments/` | [department](objects/plant-model/department.md) |
| User | `auth.users` plus `tenant_member`, `line_member`, `org_person` | [person-and-role](objects/plant-model/person-and-role.md) |

## Check
`python -I map/_tools/links.py .` from the repo root.
