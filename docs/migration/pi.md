# AVEVA PI (OSIsoft PI)

**What we take:** Process values per tag over time (temperatures, pressures, speeds) for drift checks.

**How:** Export a time range per machine to CSV (long: tag, time, value; or wide: one column per tag).

**Never:** We never write to AVEVA PI (OSIsoft PI) or to a PLC: copies of exports only.

## Export steps (typical; verify on your version)

PI DataLink in Excel (Compressed or Sampled Data) or PI Vision export, one time range per machine.

## Process data (historian)

Required fields: timestamp. Dry run here; import per machine (machine page > Process data).

| Field | Header words we recognise |
|---|---|
| `timestamp` | timestamp, time, ts |
| `tag` | tag, pointname, tagname, point |
| `value` | value, val, reading |
| `unit` | unit, units, uom |

## Known pitfalls

- Long (tag, time, value) or wide (one column per tag) both work.

## API option

None needed: repeat the export (or schedule it into the collector's watched folder) for the parallel run.

Back to the [playbook](playbook.md).
