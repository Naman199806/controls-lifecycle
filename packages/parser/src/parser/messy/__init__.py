"""Tolerant readers for the plant's files as they are (brief 118): no cleanup asked of the plant.

* ``read_messy_work_orders``: any CMMS work-order export (CSV / XLSX) with junk header rows, merged cells,
  mixed date formats, Excel serial dates, mixed downtime units and duplicated rows.
* ``read_messy_spares``: any spares / storeroom sheet.
* ``match_machine_names``: free-text machine names ("Rbt 4", "ROBOT-04", "robot four") to the line's machines,
  with a score; confirmed aliases win.

Every kept row keeps its source row so a report can cite it. Read-only; no AI.
"""
from .machines import (
    AUTO_SCORE, REVIEW_SCORE, Candidate, MachineRef, NameMatch, match_machine_names, name_score,
    normalise_machine_name, review_list,
)
from .normalise import (
    DateRead, DurationRead, QuantityRead, column_unit, numeric_date_order, parse_date, parse_duration, parse_quantity,
)
from .spares import MessySpare, MessySpares, loose_key, read_messy_spares
from .table import MAX_BYTES, MAX_ROWS, MessyLimitError, MessyParseError, Table, read_table
from .workorders import MessyWorkOrder, MessyWorkOrders, RowIssue, read_messy_work_orders, work_type

__all__ = [
    "AUTO_SCORE", "Candidate", "DateRead", "DurationRead", "MAX_BYTES", "MAX_ROWS", "MachineRef", "MessyLimitError",
    "MessyParseError", "MessySpare", "MessySpares", "MessyWorkOrder", "MessyWorkOrders", "NameMatch", "QuantityRead",
    "REVIEW_SCORE", "RowIssue", "Table", "column_unit", "loose_key", "match_machine_names", "name_score",
    "normalise_machine_name", "numeric_date_order", "parse_date", "parse_duration", "parse_quantity", "read_messy_spares",
    "read_messy_work_orders", "read_table", "review_list", "work_type",
]
