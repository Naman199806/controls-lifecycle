# Limble CMMS

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to Limble CMMS: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Assets > Export. Tasks: Tasks > Export (completed tasks).

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | assetid |
| `description` | assetname |
| `manufacturer` | map it in the mapping step |
| `model` | map it in the mapping step |
| `serial` | map it in the mapping step |
| `location` | location |
| `parent` | map it in the mapping step |
| `criticality` | map it in the mapping step |
| `install_year` | map it in the mapping step |
| `category` | map it in the mapping step |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | taskid, workorderid, workorder, workordernumber |
| `opened_at` | createddate, createdat, created, createdon |
| `closed_at` | completeddate, completedat, completed |
| `asset_ref` | assetname, asset, assetid |
| `part_ref` | part, partnumber, partno |
| `description` | taskname, title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | worktype, type, category |

## Known pitfalls

- Limble calls work orders Tasks; Task ID is the id.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
