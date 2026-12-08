# Canary Historian

**What we take:** Process values per tag over time (temperatures, pressures, speeds) for drift checks.

**How:** Export a time range per machine to CSV (long: tag, time, value; or wide: one column per tag).

**Never:** We never write to Canary Historian or to a PLC: copies of exports only.

## Export steps (typical; verify on your version)

Canary Excel Add-in or Axiom export to CSV.

## Process data (historian)

Required fields: timestamp. Dry run here; import per machine (machine page > Process data).

| Field | Header words we recognise |
|---|---|
| `timestamp` | time, timestamp, ts |
| `tag` | tagname, tag, point |
| `value` | value, val, reading |
| `unit` | unit, units, uom |

## Known pitfalls

- Units in the header, e.g. Temp [degC], are kept.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
