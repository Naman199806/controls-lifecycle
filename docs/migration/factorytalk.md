# FactoryTalk (Rockwell Automation)

**What we take:** Downtime events (start, end, machine, reason) and production counts per shift.

**How:** Scheduled CSV report into a watched folder.

**Never:** We never write to FactoryTalk (Rockwell Automation) or to a PLC: copies of exports only.

## Export steps (typical; verify on your version)

FactoryTalk Metrics / ProductionCentre reports > Export CSV.

## Downtime events (MES)

Required fields: start; end or duration_minutes; machine_ref or line_ref.

| Field | Header words we recognise |
|---|---|
| `start` | starttime, start, startdatetime |
| `end` | endtime, end, enddatetime |
| `duration_minutes` | durationmin, durationminutes, durationmins |
| `machine_ref` | equipment, asset, machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `reason_code` | reasoncode, stopcode, downtimecode |
| `reason_text` | reason, eventreason, reasontext, reasondescription |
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
| `good` | goodcount, goodparts, good |
| `scrap` | scrapcount, wastecount, scrap, scrapqty |
| `total` | total, totalcount, totalparts |
| `ideal_cycle_seconds` | idealcycletimes, idealcycletime, idealcycletimesec |
| `ideal_rate_per_hour` | ratedspeedperhour, ratedspeed, idealrateperhour |

## Known pitfalls

- Shift start and end, or the shift length, are needed for counts.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
