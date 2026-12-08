# AVEVA / Wonderware MES

**What we take:** Downtime events (start, end, machine, reason) and production counts per shift.

**How:** Scheduled CSV report into a watched folder, or allow-listed SELECT queries on its database.

**Never:** We never write to AVEVA / Wonderware MES or to a PLC: copies of exports only.

## Export steps (typical; verify on your version)

MES Client / Wonderware Reports > Export CSV, or read-only SQL on the MES database.

## Downtime events (MES)

Required fields: start; end or duration_minutes; machine_ref or line_ref.

| Field | Header words we recognise |
|---|---|
| `start` | starttime, start, startdatetime |
| `end` | endtime, end, enddatetime |
| `duration_minutes` | durationmin, durationminutes, durationmins |
| `machine_ref` | equipment, entity, machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `reason_code` | faultcode, reasoncode, stopcode, downtimecode |
| `reason_text` | description, reasondescription, reason, reasontext |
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
| `machine_ref` | entity, equipment, machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `good` | goodqty, good, goodcount, goodparts |
| `scrap` | scrap, scrapcount, scrapqty |
| `total` | total, totalcount, totalparts |
| `ideal_cycle_seconds` | idealcycletimes, idealcycletime, idealcycletimesec |
| `ideal_rate_per_hour` | ratedspeedperhour, ratedspeed, idealrateperhour |

## Known pitfalls

- Planned flag: Yes/No, Planned/Unplanned are both read.

## API option

Read-only SQL through the collector.

Back to the [playbook](playbook.md).
