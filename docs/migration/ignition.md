# Ignition (Inductive Automation)

**What we take:** Downtime events (start, end, machine, reason) and production counts per shift.

**How:** Scheduled CSV report into a watched folder, or allow-listed SELECT queries on its database.

**Never:** We never write to Ignition (Inductive Automation) or to a PLC: copies of exports only.

## Export steps (typical; verify on your version)

Downtime: a Reporting module report (or a Named Query) to CSV on a schedule. Production: the OEE module's run table to CSV.

## Downtime events (MES)

Required fields: start; end or duration_minutes; machine_ref or line_ref.

| Field | Header words we recognise |
|---|---|
| `start` | starttime, start, startdatetime |
| `end` | endtime, end, enddatetime |
| `duration_minutes` | durationmin, durationminutes, durationmins |
| `machine_ref` | equipment, equipmentpath, machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `reason_code` | reasoncode, stopcode, downtimecode |
| `reason_text` | reason, statename, reasontext, reasondescription |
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
| `machine_ref` | equipment, machine, machinename, machineid |
| `line_ref` | line, linename, lineid |
| `good` | goodcount, infeedcount, good, goodparts |
| `scrap` | scrap, scrapcount, scrapqty |
| `total` | total, totalcount, totalparts |
| `ideal_cycle_seconds` | idealcycletimes, idealcycletime, idealcycletimesec |
| `ideal_rate_per_hour` | ratedspeedperhour, ratedspeed, idealrateperhour |

## Known pitfalls

- Equipment path or name must match Racklore machine names (or their external ids).

## API option

Read-only SQL against Ignition's database through the collector.

Back to the [playbook](playbook.md).
