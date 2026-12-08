# Spreadsheets and Access

**What we take:** Whatever the sheet holds: asset lists, breakdown logs, shift counts.

**How:** Upload the .xlsx or .csv (Access: export the table to Excel first); map the columns once.

**Never:** We never write to or edit your sheets or databases: we read a copy.

## Export steps (typical; verify on your version)

Save each sheet as .xlsx or .csv. Access: right-click the table > Export > Excel.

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

- One table per file, header in the first row.
- Merged cells and totals rows are rejected with a reason.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
