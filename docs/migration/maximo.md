# IBM Maximo

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to IBM Maximo: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: List view of the Assets application > Select Action > Download (or a BIRT/Cognos report of ASSET). Work orders: Work Order Tracking > list view > Download (WORKORDER).

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | assetnum |
| `description` | description |
| `manufacturer` | manufacturer, vendor |
| `model` | modelnum, model, itemnum |
| `serial` | serialnum |
| `location` | location |
| `parent` | parent |
| `criticality` | priority, criticality |
| `install_year` | installdate |
| `category` | assettype, classstructureid, classification |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | wonum, workorderid, workorder, workordernumber |
| `opened_at` | reportdate, actstart, schedstart, targstartdate, createdat |
| `closed_at` | actfinish, schedfinish, completedat, completed, completeddate |
| `asset_ref` | assetnum, location, asset, assetid, assetname |
| `part_ref` | itemnum, part, partnumber, partno |
| `description` | description, title, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | worktype, type, category |

## Known pitfalls

- Export ASSETNUM, not only the description: it is the id every re-sync matches on.
- SITEID scopes ids: export one site per file.
- INSTALLDATE may be a date or a year; both are read.

## API option

Maximo REST/OSLC (read-only API key) can feed the same files; scheduled exports into the collector folder are the usual path.

Back to the [playbook](playbook.md).
