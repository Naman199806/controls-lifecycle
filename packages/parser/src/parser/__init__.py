"""Plant file parsers. Import public names from here; module paths may move."""
from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device
from parser.core.errors import AppError
from parser.core.reading import (  # noqa: F401  (brief 394)
    COMMA, DAY_FIRST, MONTH_FIRST, POINT, ColumnNote, DateReading, NumberReading, bare, date_note, decide_dates,
    decide_numbers, file_hint, number_forms, number_note, read_number, read_numeric_date,
)
from parser.formats.mitsubishi_gx import GXParseError, GXResult, parse_gxworks_csv
from parser.formats.rockwell_l5x import L5XParseError, L5XResult, parse_l5x
from parser.formats.rockwell_logic import analyze_logic
from parser.formats.siemens_aml import AMLParseError, AMLResult, parse_aml
from parser.inventory.storeroom import (
    Match,
    StoreroomItem,
    StoreroomParseError,
    StoreroomResult,
    import_storeroom_csv,
    match_installed_base,
)
from parser.workorders import (
    WorkOrder, WorkOrderParseError, WorkOrderResult, detect_format, import_work_orders_csv, match_work_orders,
)

__all__ = [
    "AMLParseError", "AppError", "AMLResult", "Device", "GXParseError", "GXResult", "L5XParseError",
    "L5XResult", "Match", "StoreroomItem", "StoreroomParseError", "StoreroomResult",
    "analyze_logic", "import_storeroom_csv", "match_installed_base", "normalize_catalog_number",
    "parse_aml", "parse_gxworks_csv", "parse_l5x",
    "WorkOrder", "WorkOrderParseError", "WorkOrderResult", "detect_format", "import_work_orders_csv",
    "match_work_orders",
    "parse_robot_file", "parse_fanuc_ls", "parse_fanuc_summary", "parse_abb_rapid", "parse_abb_system",
    "parse_robot_alarm_csv", "looks_like_robot_alarm_csv", "RobotParseError", "RobotProgramSummary", "RobotResult",
    "AlarmResult", "ROBOT_EXTENSIONS", "robots", "mes", "process",
]
from . import mes, process, robots  # noqa: E402  (submodules: parser.mes / parser.process names overlap)
from .robots import (  # noqa: E402
    ROBOT_EXTENSIONS, AlarmResult, RobotParseError, RobotProgramSummary, RobotResult, looks_like_robot_alarm_csv,
    parse_abb_rapid, parse_abb_system, parse_fanuc_ls, parse_fanuc_summary, parse_robot_alarm_csv, parse_robot_file,
)
from .formats.logic_trace import LogicIndex, build_logic_index  # noqa: E402
__all__ += ["LogicIndex", "build_logic_index"]
from .formats.logic_diff import LogicDiff, diff_logic, rung_citations  # noqa: E402
__all__ += ["LogicDiff", "diff_logic", "rung_citations"]
from . import messy  # noqa: E402,F401  (brief 118: tolerant readers)
__all__ += ["COMMA", "DAY_FIRST", "MONTH_FIRST", "POINT", "ColumnNote", "DateReading", "NumberReading", "bare",
            "date_note", "decide_dates", "decide_numbers", "file_hint", "number_forms", "number_note", "read_number",
            "read_numeric_date"]
