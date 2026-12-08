# Fiix

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports, or its read-only API with a scheduled re-sync.

**Never:** We never write back to Fiix: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Assets > list > Export CSV. Work orders: Work Orders > list > Export.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | code, assetcode |
| `description` | name, assetname, description |
| `manufacturer` | make |
| `model` | model |
| `serial` | serialnumber |
| `location` | location, facility, site |
| `parent` | parentasset, parent, parentcode |
| `criticality` | priority, criticality |
| `install_year` | yearinstalled, installdate, dateinservice |
| `category` | assetcategory, category |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | workordercode, code, workorderid, workorder, workordernumber |
| `opened_at` | datecreated, createdat, created, createdon |
| `closed_at` | datecompleted, completedat, completed, completeddate |
| `asset_ref` | asset, assets, assetid, assetname |
| `part_ref` | partnumber, parts, part, partno |
| `description` | summaryofissue, description, title, summary |
| `failure_code` | problemcode, failurecode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | maintenancetype, worktype, type, category |

## Known pitfalls

- Asset Code is the id; names repeat across sites.

## API option

Fiix API (read-only key) under Settings > Integrations, with scheduled sync.

Back to the [playbook](playbook.md).
