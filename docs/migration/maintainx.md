# MaintainX

**What we take:** Asset register (ids, names, makers, models, serials, locations) and work-order history.

**How:** CSV or Excel export from its reports, or its read-only API with a scheduled re-sync.

**Never:** We never write back to MaintainX: no work orders, no asset edits, no status changes.

## Export steps (typical; verify on your version)

Assets: Assets > Export. Work orders: Work Orders > Export (CSV).

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | assetid, id |
| `description` | name, assetname |
| `manufacturer` | map it in the mapping step |
| `model` | map it in the mapping step |
| `serial` | map it in the mapping step |
| `location` | location |
| `parent` | parentasset |
| `criticality` | map it in the mapping step |
| `install_year` | map it in the mapping step |
| `category` | map it in the mapping step |

## Work orders (history)

Required fields: external_id; opened_at; asset_ref or part_ref.

| Field | Header words we recognise |
|---|---|
| `external_id` | workorderid, id, workorder, workordernumber |
| `opened_at` | createdat, created, createdon |
| `closed_at` | completedat, completed, completeddate |
| `asset_ref` | asset, assetid, assetname |
| `part_ref` | part, partnumber, partno |
| `description` | title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | categories, category, worktype, type |

## Known pitfalls

- Categories may hold several values; the first is used as work type.

## API option

MaintainX API (read-only token) under Settings > Integrations.

Back to the [playbook](playbook.md).
