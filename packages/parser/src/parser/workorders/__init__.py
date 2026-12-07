"""CMMS work-order exports (Maximo, SAP PM, Fiix, generic CSV): parse and match. Read-only."""
from .csv_import import MAX_ROWS, import_work_orders_csv, preview_csv
from .formats import GENERIC_FIELDS, PROFILES, detect_format
from .matching import (
    DEFAULT_THRESHOLD, DeviceCandidate, MachineCandidate, WorkOrderMatch, WorkOrderMatcher, match_work_orders,
)
from .model import RejectedRow, WorkOrder, WorkOrderLimitError, WorkOrderParseError, WorkOrderResult

__all__ = [
    "DEFAULT_THRESHOLD", "DeviceCandidate", "GENERIC_FIELDS", "MAX_ROWS", "MachineCandidate", "PROFILES",
    "RejectedRow", "WorkOrder", "WorkOrderLimitError", "WorkOrderMatch", "WorkOrderMatcher",
    "WorkOrderParseError", "WorkOrderResult", "detect_format", "import_work_orders_csv", "match_work_orders",
    "preview_csv",
]
