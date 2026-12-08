# eMaint

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to eMaint: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Asset list > Export. Work orders: Work Order list > Export.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | assetid, assetno |
| `description` | description |
| `manufacturer` | map it in the mapping step |
| `model` | map it in the mapping step |
| `serial` | map it in the mapping step |
| `location` | map it in the mapping step |
| `parent` | map it in the mapping step |
| `criticality` | map it in the mapping step |
| `install_year` | map it in the mapping step |
| `category` | map it in the mapping step |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | wonumber, wono, workorderid, workorder, workordernumber |
| `opened_at` | requestdate, createdat, created, createdon |
| `closed_at` | completedate, completedat, completed, completeddate |
| `asset_ref` | assetid, assetno, asset, assetname |
| `part_ref` | part, partnumber, partno |
| `description` | title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | worktype, type, category |

## Known pitfalls

- WO Number is the id.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
