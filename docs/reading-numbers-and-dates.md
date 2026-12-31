# Reading numbers and dates (brief 394)

One module reads them: `packages/parser/src/parser/core/reading.py`. The browser's stop log reader
(`apps/web/features/try/stop-log.ts`) holds the same rules; both are tested against
`packages/parser/tests/fixtures/reading_examples.json`.

## The rules

1. The whole column is read first. One cell that can only be read one way (`12,50`) settles the column.
2. A column that writes both ways reads each clear cell as written.
3. A column that settles nothing follows the rest of the file, else a decimal point. The preview says how a cell was
   read ("1,250 read as one thousand two hundred fifty") and offers the other reading. A choice made at import is
   kept for that file format (same reader, same headers).
4. A value that fits neither way is a rejected row with a reason. It is never zero.
5. Dates: a day above 12 settles the column. Otherwise dotted dates are day first and the rest are month first.
   Days and months are never swapped row by row.

## What each place did before, and what it does now

Every place that turns a file's text into a number or a date. "Refused" means the row was reported, not stored.
**Bold** marks a wrong value that was stored without a word.

| Text | Storeroom | Work orders, MES (comma file) | Work orders, MES (semicolon file) | Process data | Table import: number / count | Messy files: duration | Stop log (browser) | RFQ reader | **Now** (a cell on its own) |
|---|---|---|---|---|---|---|---|---|---|
| `12,50` | 12.50 | **1250** | 12.50 | refused; 12.5 in semicolon files | 12.5 / refused | **13** (min) | 12.5 | **1250** | 12.5 |
| `1,250` | 1250 | 1250 | **1.25** | refused; 1.25 in semicolon files | **1.25** / 1250 | **1** (min) | 1250 | 1250 | 1250, asks (or 1.25) |
| `1.250` | 1.25 | 1.25 | 1.25 | 1.25 | 1.25 / 1250 | 1 (min) | 1.25 | 1.25 | 1.25, asks (or 1250) |
| `1.250,00` | 1250 | **1.25** | **1.25** | refused | refused | refused | refused | **1.25 and 0** | 1250 |
| `1,250.00` | 1250 | 1250 | 1250 | refused | refused | refused | 1250 | 1250 | 1250 |
| `1 250,5` | 1250.5 | **12505** | 1250.5 | refused; 1250.5 in semicolon files | refused | refused | refused | **1 and 2505** | 1250.5 |
| `1'250.50` | refused | refused | refused | refused | refused | refused | refused | **1 and 250.50** | 1250.5 |
| `-3,5` | refused | refused | refused | refused; -3.5 in semicolon files | -3.5 / refused | refused | -3.5 | **35** | -3.5 (refused where negative is impossible) |
| `3,5-` | refused | refused | refused | refused | refused | refused | refused | **35** | -3.5 (same) |
| `(12.50)` | refused | refused | refused | refused | refused | refused | refused | **12.50** | -12.5 (same) |
| `05/06/2026` | (no dates) | May 6 (June 5 if "day first" was ticked) | same | May 6 | May 6 | May 6 | May 6 unless switched | (no dates) | May 6, asks (or June 5) |
| `06.05.26` | (no dates) | refused | refused | refused | **June 5** (month-first files: day first) | June 5 | **June 5** unless switched | (no dates) | May 6, asks (or June 5) |

Also changed:

- **Table import durations** read numbers as the number column does above.
- **Document dimensions** (`documents/dimensions.py`) read only `1,250` and `1.5`; `12,50` was read as its last
  digits. They now accept both marks, deciding over the numbers on the line.
- **Asset register** reads only a year from a date; it now uses the same date rules.

Not changed: ISO dates (`2026-05-06`), spreadsheet serial dates, and numbers written by machines in structured
formats (PLC, robot and HMI exports, tag logs), which have one fixed convention.

## Files read before

Imported files were not kept, and the text of each cell was not stored, so the server cannot tell on its own which
past imports would differ. The import history page lists a company's work order, MES and process imports; giving the
file again shows each stored value that would be read differently. Nothing stored is changed. Storeroom imports leave
no import record, and the asset register keeps only years, so neither is listed.
