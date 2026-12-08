# SQL database (behind Power BI)

**What we take:** The tables your Power BI reports already read: assets, work orders, downtime, counts.

**How:** The on-site collector runs allow-listed SELECT queries with a read-only login and uploads CSV.

**Never:** We never write: no INSERT, UPDATE, DELETE or DDL; SELECT only, allow-listed, read-only login.

## Export steps (typical; verify on your version)

Plant IT writes the allow list (queries.toml) and gives the collector a read-only login.

## Assets (equipment master)

Required fields: external_id; description or manufacturer or model.

| Field | Header words we recognise |
|---|---|
| `external_id` | map it in the mapping step |
| `description` | map it in the mapping step |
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
| `external_id` | workorderid, workorder, workordernumber |
| `opened_at` | createdat, created, createdon |
| `closed_at` | completedat, completed, completeddate |
| `asset_ref` | asset, assetid, assetname |
| `part_ref` | part, partnumber, partno |
| `description` | title, description, summary |
| `failure_code` | failurecode, problemcode, causecode |
| `downtime_minutes` | downtimemin, downtimeminutes, downtimemins |
| `downtime_hours` | downtimehours, downtimeh, downtime |
| `type` | worktype, type, category |

## Downtime events (MES)

Required fields: start; end or duration_minutes; machine_ref or line_ref.

| Field | Header words we recognise |
|---|---|
| `start` | starttime, start, startdatetime |
| `end` | endtime, end, enddatetime |
| `duration_minutes` | durationmin, durationminutes, durationmins |
| `machine_ref` | machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `reason_code` | reasoncode, stopcode, downtimecode |
| `reason_text` | reason, reasontext, reasondescription |
| `planned` | planned, plannedunplanned, isplanned |

## Production counts (MES)

Required fields: date or start; good or total; machine_ref or line_ref; ideal_cycle_seconds or ideal_rate_per_hour.

| Field | Header words we recognise |
|---|---|
| `date` | date, productiondate, shiftdate |
| `shift` | shift, shiftname, shiftid |
| `start` | shiftstart, starttime, start |
| `end` | shiftend, endtime, end |
| `shift_minutes` | shiftminutes, shiftlength, shiftlengthmin |
| `machine_ref` | machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `good` | good, goodcount, goodparts |
| `scrap` | scrap, scrapcount, scrapqty |
| `total` | total, totalcount, totalparts |
| `ideal_cycle_seconds` | idealcycletimes, idealcycletime, idealcycletimesec |
| `ideal_rate_per_hour` | ratedspeedperhour, ratedspeed, idealrateperhour |

## Known pitfalls

- Alias columns to readable names in the SELECT; the mapping step uses them.
- Keep max_rows tight; a query returning more is refused, not truncated.

## API option

This is the read-only API path for systems behind Power BI.

Back to the [playbook](playbook.md).
