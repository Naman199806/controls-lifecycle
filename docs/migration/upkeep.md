# UpKeep

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to UpKeep: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Assets > Export to CSV. Work orders: Work Orders > Export.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | assetid, id |
| `description` | assetname, name |
| `manufacturer` | make, manufacturer |
| `model` | map it in the mapping step |
| `serial` | serial, serialnumber |
| `location` | location |
| `parent` | map it in the mapping step |
| `criticality` | map it in the mapping step |
| `install_year` | map it in the mapping step |
| `category` | category |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | workorderid, workordernumber, id, workorder |
| `opened_at` | createddate, datecreated, createdat, created, createdon |
| `closed_at` | completeddate, datecompleted, completedat, completed |
| `asset_ref` | asset, assetname, assetid |
| `part_ref` | part, partnumber, partno |
| `description` | title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | worktype, type, category |

## Known pitfalls

- Asset ID is the id; Asset Name is the description.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
