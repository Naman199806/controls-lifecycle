# SAP PM

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports; repeat the export (or a watched folder) to stay current.

**Never:** We never write back to SAP PM: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: IE05 / IH08 equipment list > Export > Spreadsheet. Work orders: IW39 / IW49 order list > Export > Spreadsheet.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | equipment |
| `description` | descriptionoftechnicalobject, description, equipmentdescription |
| `manufacturer` | manufacturer |
| `model` | modelnumber, model |
| `serial` | manufserialno, manufacturerserialnumber, serialnumber |
| `location` | functionalloc, functionallocation, location, plantsection |
| `parent` | superordequip, superordinateequipment, superordequipment |
| `criticality` | abcindicator, abcindic, criticality |
| `install_year` | constructyear, constructionyear, startupdate, startup |
| `category` | objecttype, technicalobjecttype |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | order, workorderid, workorder, workordernumber |
| `opened_at` | createdon, malfunctionstart, basicstartdate, basicstart, createdat |
| `closed_at` | actualfinish, actualfinishdate, malfunctionend, refdate, completedat |
| `asset_ref` | equipment, functionalloc, functionallocation, asset, assetid |
| `part_ref` | material, part, partnumber, partno |
| `description` | description, title, summary |
| `failure_code` | damagecode, damage, causecode, failurecode, problemcode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | ordertype, worktype, type, category |

## Known pitfalls

- German-language exports use day-first dates and decimal commas; both are handled.
- Export the Equipment number column, not only the functional location.

## API option

OData services can be read with a read-only user; ask your SAP Basis team.

Back to the [playbook](playbook.md).
