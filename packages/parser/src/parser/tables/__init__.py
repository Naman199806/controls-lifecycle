"""Any table the plant keeps (brief 145): stop logs, work orders and production counts from CSV, TSV, Excel
(every sheet) or a SQL query result saved as CSV or pasted as text, read as they are.

* ``read_tables`` / ``read_pasted``: find the header (in several languages; merged two-row headers
  combined), keep the data rows with their source row, and skip and count everything else with a reason.
* ``values``: cell readers for timestamps in the plant's locale, times of day, durations ("1:30",
  "90 min", "1.5 h", seconds), counts and SQL NULLs.
* ``vocabulary``: header words per concept and language, for ``rules.table_mapping``.

Read-only and deterministic: nothing in a file is executed, nothing is written back, no AI.
"""
from .model import (
    SKIP_REASONS, AnyTable, AnyTableFile, DataRow, SkippedRow, TableLimitError, TableParseError,
)
from .reader import HEADER_SCAN, MAX_BYTES, MAX_COLS, MAX_ROWS, MAX_SHEETS, read_pasted, read_tables
from .values import (
    DateOrder, as_text, column_date_order, combine, date_order_for_locale, duration_unit_for_header,
    guess_plain_unit, has_time, is_blank, read_count, read_datetime, read_duration, read_number, read_time_of_day,
)
from .vocabulary import CONCEPTS, LANGUAGES, concept_of, fold_header, header_hits

__all__ = [
    "CONCEPTS", "HEADER_SCAN", "LANGUAGES", "MAX_BYTES", "MAX_COLS", "MAX_ROWS", "MAX_SHEETS", "SKIP_REASONS",
    "AnyTable", "AnyTableFile", "DataRow", "DateOrder", "SkippedRow", "TableLimitError", "TableParseError",
    "as_text", "column_date_order", "combine", "concept_of", "date_order_for_locale", "duration_unit_for_header",
    "fold_header", "guess_plain_unit", "has_time", "header_hits", "is_blank", "read_count", "read_datetime",
    "read_duration", "read_number", "read_pasted", "read_tables", "read_time_of_day",
]
