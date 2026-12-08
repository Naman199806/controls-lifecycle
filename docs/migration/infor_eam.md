# Infor EAM

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to Infor EAM: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Equipment > list view > Export to Excel. Work orders: Work Orders > list > Export. Or the reporting database via read-only SQL.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | equipment, equipmentcode |
| `description` | map it in the mapping step |
| `manufacturer` | map it in the mapping step |
| `model` | map it in the mapping step |
| `serial` | map it in the mapping step |
| `location` | department, location |
| `parent` | parentequipment |
| `criticality` | map it in the mapping step |
| `install_year` | map it in the mapping step |
| `category` | class |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | workorder, workorderid, workordernumber |
| `opened_at` | datereported, createdat, created, createdon |
| `closed_at` | datecompleted, completedat, completed, completeddate |
| `asset_ref` | equipment, asset, assetid, assetname |
| `part_ref` | part, partnumber, partno |
| `description` | title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | type, worktype, category |

## Known pitfalls

- Its export looks like SAP's (Equipment + Manufacturer): we read it with the Infor profile, not SAP.

## API option

Read-only SQL through the collector (see sql-database.md).

Back to the [playbook](playbook.md).
