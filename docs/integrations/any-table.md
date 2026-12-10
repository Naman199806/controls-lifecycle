# Bring any table: stop logs from Excel, SQL or a homegrown dashboard (brief 145)

Many plants do not keep stops in a CMMS. They keep them in an Excel sheet, a SQL Server table behind an in-house
dashboard, an MES export or a historian report. This is how those plants start a pilot without an IT review:
**we never connect to their database.** They give us an export or a saved query result; we read it as it is.

Page: **Add data > Bring any table** (`/add-data/table?line=<line id>`). API: `POST /lines/{id}/table-import/preview`,
`POST /lines/{id}/table-import`, `GET /lines/{id}/table-mappings`, `DELETE /table-mappings/{id}`.

## What we accept

| Source | How to give it to us |
|---|---|
| Excel workbook (.xlsx, any number of sheets) | Upload as it is. Every sheet with a table is offered; the biggest is picked first. Formulas are read as their saved values, never run; macros are never opened. Old .xls: save as .xlsx. |
| CSV / TSV | Upload as it is. Comma, semicolon, tab or pipe; UTF-8, UTF-16 (SSMS) or Windows-1252. |
| SQL query result, saved | SSMS "Save Results As" CSV (NULLs, millisecond timestamps). |
| SQL query result, pasted | Copy from SSMS grid (tab separated), SSMS "results to text" (fixed-width with a dashed line), psql / MySQL tables with borders. |
| MES / historian report | Upload as it is: report titles, subtotal and total rows, blank lines and footers are skipped and counted. |

Limits are the existing upload limits: 20 MB, 50,000 rows, 200 columns, 20 sheets.

## One upload, one target

| Target | Fields | Stored in |
|---|---|---|
| **Stops / downtime events** | start, end or duration, date (when start/end are times only), machine, line, fault code, reason, action taken, shift, planned | `downtime_event` (the line's stop history: KPIs, pilot report, brief 140's impact rule) and, when the log says what fixed the stop, a resolved `incident` ("seen before") |
| **Work orders** | number, opened, closed, machine, description, failure code, downtime, type, part | `work_order` (upserted by number; a synthetic stable number `T-…` when the table has none) |
| **Production counts** | start / end or date, shift, machine, good, bad, total, interval, ideal cycle time or rated speed | `production_run` |

Every record keeps the file name and the row it came from.

## How columns are placed (`rules.table_mapping`, deterministic)

1. **Saved mapping**: the same source name on the same line with the same headers (same signature: folded headers
   in order) maps exactly as a person confirmed last time. Nothing to confirm. **A changed header asks again**
   (the preview lists the headers added and removed; the old choices are offered, to be confirmed).
2. **Header words** in English, Spanish, German, French and Portuguese (`parser.tables.vocabulary`): "Fecha
   inicio", "Código de falla", "Störungscode", "Durée", "StartTime", "Work Center", "Good Count"…
   Merged two-row headers are combined first ("Stop" over "Start | End" → "Stop Start", "Stop End").
3. **Value shapes** for what the headers did not place: timestamps (first free start, then end), times of day next
   to a date column, durations written with a unit ("90 min", "1.5 h"), short fault codes ("E-102"), and machine
   names that match the line's machines (60% of the distinct values).

The **AI** (`ai.features.table_mapping`) proposes a field only for columns no rule could place, with its reason,
labelled "AI suggestion · needs review". Checks drop a proposal for a column we did not ask about, a field that is
not the target's or already taken, a missing reason, or a time / count / duration field the sample values do not
support. Without a provider, the person chooses.

**A person confirms every column** in the preview, which shows the first 20 rows exactly as they will be stored.
Unknown columns are kept as notes on each record (never dropped silently); a person may skip a column, and the
import summary lists it.

## How values are read (`parser.tables.values`)

- **Dates in the plant's locale.** a/b/yyyy dates: the values decide when they can (13/11 means day first); when
  nothing tells them apart, the plant's locale does (US: month first; Mexico, Spain, UK, Germany: day first).
  ISO, Excel serials, "02-dic-2026" and Excel date cells are read as they are.
- **Durations**: "1:30" (h:mm), "90 min", "90 minutos", "1.5 h", "1,5 Std", Excel time cells, and plain numbers in
  the header's unit ("DurationSec" seconds, "Downtime (min)" minutes, "hrs" hours). A plain number in a column
  whose header names no unit: minutes when the median is above 12, else hours (shown in the preview).
- **Stops**: end = the end column; else start + duration; a time-only end before the start crossed midnight. A
  stop with no end and no duration is an **open stop: not counted** (as in `docs/impact-method.md`). A stop longer
  than 7 days is reported, not imported. Two rows with the same machine and start: the second is skipped.
- **Counts**: "41,250" / "41.250" / 41250.0; good = total − bad when only the total is given.
- `NULL`, `#N/A`, `-` and blanks are empty, never zero.

## Messy data is handled and counted, never hidden

The import summary lists every row not imported, with its reason and row numbers:

| Code | Stage | Reason |
|---|---|---|
| `above_header` | file | title or export information above the header |
| `blank` | file | blank line |
| `note` | file | a single value: page footer, "End of report", "(4 rows affected)" |
| `separator` | file | dashes or borders |
| `repeated_header` | file | the header repeated (page break) |
| `totals` | file | a totals, subtotal or average row |
| `duplicate` | file | the same values as an earlier row |
| `no_start` / `unreadable_start` | rules | no / unreadable start time |
| `no_end` | rules | no end time and no duration (an open stop) |
| `unreadable_end` / `unreadable_duration` / `end_before_start` / `too_long` | rules | as named |
| `other_line` | rules | the line column names another line |
| `duplicate_event` | rules | same machine and start as an earlier row |
| `no_counts` / `bad_count` / `no_interval` / `no_opened` | rules | production / work-order rows that cannot be stored |

## Machines

Names are matched inside the line only (never another line's "Filler 1"), with brief 118's fixed scoring: a
person's confirmed alias wins; a high score applies; the rest are kept on the line as written and listed for review.
Confirm an alias once (day-one review) and every later import reuses it.

## Next week's export

Import with the same source name. If the headers are the same, `POST /lines/{id}/table-import` without a mapping
imports with the saved one (locale, sheet, duration units and ideal cycle time included). Stops and counts are
upserted by natural key (machine | line | start), work orders by number: re-importing a file that overlaps last
week's updates rows instead of duplicating them, and never creates a second incident for the same stop.

## Fixtures (synthetic)

`tests/fixtures/tables/` (written by `make_fixtures.py`): an Excel downtime sheet with merged headers, a SQL Server
export (CSV and pasted results-to-text), an MES shift report with totals rows, a Spanish stop log.
