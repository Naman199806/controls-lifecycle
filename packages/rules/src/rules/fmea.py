"""Deterministic FMEA rules for the engineering library (brief 106): PFMEA, DFMEA and equipment FMEA documents.

* ``action_priority`` / ``rpn``: brief 94's ``rules.pfmea`` (AIAG-VDA 2019 action priority table; the DFMEA and
  PFMEA tables are the same). ``score_row`` scores one row.
* ``check_row`` / ``check_document``: completeness checks before a revision may be released: core fields and the
  three ratings set, a High row has an action or a justification, an action has an owner and a due date. A
  severity of 9-10 (safety or regulatory) is flagged for a person to confirm (not blocking).
* ``rows_from_table`` / ``xlsx_table``: header mapping for common AIAG-VDA and AIAG 4th-edition sheet layouts, and
  this app's export layout (which imports back unchanged). The API reads and writes the XLSX bytes.

Nothing here calls a model, reads the clock or touches I/O.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from . import pfmea as _pf

POLICY_VERSION = "fmea-1.0"
SOURCE = _pf.SOURCE + " DFMEA and equipment FMEA use the same S / O / D scales and AP table in this app."
MAX_TEXT = 1000
MAX_ROWS = 2000
HEADER_SCAN_ROWS = 20

FmeaType = Literal["pfmea", "dfmea", "efmea"]
AP = Literal["H", "M", "L"]
TYPES: tuple[str, ...] = ("pfmea", "dfmea", "efmea")
TYPE_LABEL = {"pfmea": "Process FMEA", "dfmea": "Design FMEA", "efmea": "Equipment FMEA"}
ITEM_LABEL = {"pfmea": "Process step", "dfmea": "Item / component", "efmea": "Machine / subsystem"}
FIELDS: tuple[str, ...] = ("item", "function", "failure_mode", "effect", "severity", "cause", "prevention_control",
                           "occurrence", "detection_control", "detection", "actions", "owner", "due", "justification")
RATINGS = ("severity", "occurrence", "detection")
REQUIRED_TEXT = ("item", "failure_mode", "effect", "cause")

action_priority = _pf.action_priority
rpn = _pf.rpn


class FmeaInputError(ValueError):
    """A sheet or rating these rules cannot use. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FmeaRow(_M):
    item: str = Field(default="", max_length=300, description="Process step, component or subsystem")
    function: str = Field(default="", max_length=MAX_TEXT)
    failure_mode: str = Field(default="", max_length=MAX_TEXT)
    effect: str = Field(default="", max_length=MAX_TEXT)
    severity: Optional[int] = Field(default=None, ge=1, le=10)
    cause: str = Field(default="", max_length=MAX_TEXT)
    prevention_control: str = Field(default="", max_length=MAX_TEXT)
    occurrence: Optional[int] = Field(default=None, ge=1, le=10)
    detection_control: str = Field(default="", max_length=MAX_TEXT)
    detection: Optional[int] = Field(default=None, ge=1, le=10)
    actions: str = Field(default="", max_length=MAX_TEXT)
    owner: str = Field(default="", max_length=200)
    due: str = Field(default="", max_length=10, description="YYYY-MM-DD")
    justification: str = Field(default="", max_length=MAX_TEXT, description="Why a High row needs no action")


class RowScore(_M):
    rpn: Optional[int]
    action_priority: Optional[AP]
    complete: bool


class FmeaIssue(_M):
    code: str
    field: str
    message: str
    blocking: bool = True
    row: Optional[int] = Field(default=None, description="0-based row index (document checks)")


class RowCheck(_M):
    ok: bool
    issues: list[FmeaIssue]


class DocumentCheck(_M):
    ok: bool
    issues: list[FmeaIssue]
    counts: dict[str, int]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


class ImportResult(_M):
    header_row: int = Field(description="1-based sheet row of the header")
    rows: list[FmeaRow]
    skipped: int
    mapped: dict[str, str] = Field(description="field -> the sheet header it came from")
    unmapped: list[str]
    warnings: list[str]


def score_row(row: FmeaRow) -> RowScore:
    if row.severity is None or row.occurrence is None or row.detection is None:
        return RowScore(rpn=None, action_priority=None, complete=False)
    return RowScore(rpn=rpn(row.severity, row.occurrence, row.detection),
                    action_priority=action_priority(row.severity, row.occurrence, row.detection), complete=True)


def check_row(row: FmeaRow, fmea_type: FmeaType) -> RowCheck:
    issues: list[FmeaIssue] = []
    for f in REQUIRED_TEXT:
        if not getattr(row, f).strip():
            label = ITEM_LABEL[fmea_type] if f == "item" else f.replace("_", " ").capitalize()
            issues.append(FmeaIssue(code="missing_field", field=f, message=f"{label} is empty"))
    for f in RATINGS:
        if getattr(row, f) is None:
            issues.append(FmeaIssue(code="missing_field", field=f, message=f"Set the {f} rating (1-10)"))
    sc = score_row(row)
    if sc.action_priority == "H" and not row.actions.strip() and not row.justification.strip():
        issues.append(FmeaIssue(code="high_priority_without_action", field="actions",
                                message="Action priority High: add an action or record why none is needed"))
    if row.actions.strip():
        if not row.owner.strip():
            issues.append(FmeaIssue(code="action_without_owner", field="owner", message="The action has no owner"))
        if not row.due.strip():
            issues.append(FmeaIssue(code="action_without_due", field="due", message="The action has no due date"))
        elif not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.due.strip()):
            issues.append(FmeaIssue(code="bad_due", field="due", message="Due date must be YYYY-MM-DD"))
    if row.severity is not None and row.severity >= 9 and not row.justification.strip():
        issues.append(FmeaIssue(code="safety_severity", field="severity", blocking=False,
                                message=f"Severity {row.severity} is a safety or regulatory effect: a person "
                                        "confirms the rating"))
    return RowCheck(ok=not any(i.blocking for i in issues), issues=issues)


def check_document(rows: Sequence[FmeaRow], fmea_type: FmeaType) -> DocumentCheck:
    """Whether a revision may be released, and its H / M / L counts (complete rows only)."""
    counts = {"H": 0, "M": 0, "L": 0, "incomplete": 0, "rows": len(rows)}
    issues: list[FmeaIssue] = []
    if not rows:
        issues.append(FmeaIssue(code="empty", field="rows", message="Add at least one row"))
    for i, r in enumerate(rows):
        res = check_row(r, fmea_type)
        issues.extend(x.model_copy(update={"row": i}) for x in res.issues)
        if any(x.code == "missing_field" for x in res.issues):
            counts["incomplete"] += 1
        else:
            ap = score_row(r).action_priority
            if ap:
                counts[ap] += 1
    return DocumentCheck(ok=not any(i.blocking for i in issues), issues=issues, counts=counts)


# ---- XLSX layouts -----------------------------------------------------------------------------------

def columns(fmea_type: FmeaType) -> list[str]:
    return [ITEM_LABEL[fmea_type], "Function", "Failure mode", "Effect", "S", "Cause", "Prevention control", "O",
            "Detection control", "D", "RPN", "AP", "Actions", "Owner", "Due", "Justification"]


def xlsx_table(rows: Sequence[FmeaRow], fmea_type: FmeaType) -> list[list[Any]]:
    """Header plus one list per row in this app's layout; computed RPN and AP included."""
    out: list[list[Any]] = [columns(fmea_type)]
    for r in rows:
        sc = score_row(r)
        out.append([r.item, r.function, r.failure_mode, r.effect, r.severity, r.cause, r.prevention_control,
                    r.occurrence, r.detection_control, r.detection, sc.rpn, sc.action_priority, r.actions, r.owner,
                    r.due, r.justification])
    return out


def _norm(v: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).split())


def _field_for(h: str) -> tuple[Optional[str], int]:
    """(field, priority) for a normalised header; computed columns map to '_skip'."""
    if not h:
        return None, 0
    if h in ("ap", "action priority") or h.endswith(" ap") or h.startswith("action priority") or h in ("rpn", "r p n"):
        return "_skip", 1
    if "control" in h and "detection" in h:
        return "detection_control", 2
    if "control" in h and "prevention" in h:
        return "prevention_control", 2
    if "responsib" in h or h == "owner" or h.startswith("owner"):
        return "owner", 2
    if "justification" in h:
        return "justification", 2
    if "action" in h and "detection action" not in h:
        return "actions", 2
    if h in ("sev", "s") or h.startswith("severity"):
        return "severity", 2
    if h in ("occ", "o") or h.startswith("occurrence"):
        return "occurrence", 2
    if h in ("det", "d") or h.startswith("detection"):
        return "detection", 2
    if "failure mode" in h or h == "fm":
        return "failure_mode", 2
    if "effect" in h:
        return "effect", 2
    if "cause" in h:
        return "cause", 2
    if h.startswith("function"):
        return "function", 2
    if "process step" in h:
        return "item", 3
    if any(w in h for w in ("item", "component", "subsystem", "system element", "operation")):
        return "item", 2
    if h == "due" or "completion date" in h or h.startswith("due"):
        return "due", 2
    return None, 0


def _map_header(cells: Sequence[Any]) -> dict[str, int]:
    best: dict[str, tuple[int, int]] = {}
    for idx, c in enumerate(cells):
        f, prio = _field_for(_norm(c))
        if f is None or f == "_skip":
            continue
        if f not in best or prio > best[f][1]:
            best[f] = (idx, prio)
    return {f: i for f, (i, _) in best.items()}


def _text(v: Any, limit: int) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())[:limit]


def _rating(v: Any) -> tuple[Optional[int], bool]:
    """(rating, ok). Blank is (None, True); anything not a whole number 1-10 is (None, False)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, True
    try:
        f = float(str(v).strip())
    except ValueError:
        return None, False
    if not f.is_integer() or not 1 <= f <= 10:
        return None, False
    return int(f), True


def rows_from_table(table: Sequence[Sequence[Any]], fmea_type: FmeaType) -> ImportResult:
    """Map a sheet (list of rows of cell values) to FMEA rows. The header is the row, within the first
    HEADER_SCAN_ROWS, that maps the most fields and includes the failure mode."""
    best_idx, best_map = -1, {}
    for i, cells in enumerate(table[:HEADER_SCAN_ROWS]):
        m = _map_header(cells)
        if "failure_mode" in m and len(m) >= 4 and len(m) > len(best_map):
            best_idx, best_map = i, m
    if best_idx < 0:
        raise FmeaInputError("No FMEA header found: the sheet needs columns like Failure mode, Effect, Severity, "
                             "Cause, Occurrence and Detection", field="file")
    header = list(table[best_idx])
    mapped = {f: _text(header[i], 200) for f, i in best_map.items()}
    used = set(best_map.values())
    unmapped = [_text(h, 200) for j, h in enumerate(header) if j not in used and _text(h, 200)]
    rows: list[FmeaRow] = []
    warnings: list[str] = []
    skipped = 0
    for n, cells in enumerate(table[best_idx + 1:], start=best_idx + 2):
        get = lambda f: cells[best_map[f]] if f in best_map and best_map[f] < len(cells) else None  # noqa: E731
        if not any(_text(get(f), 10) for f in ("item", "failure_mode", "effect", "cause")):
            skipped += 1
            continue
        if len(rows) >= MAX_ROWS:
            warnings.append(f"Only the first {MAX_ROWS} rows were imported")
            break
        data: dict[str, Any] = {}
        for f in FIELDS:
            if f in RATINGS:
                val, ok = _rating(get(f))
                if not ok:
                    warnings.append(f"row {n}: {f} {_text(get(f), 20)!r} is not a whole number 1-10; left blank")
                data[f] = val
            else:
                limit = 300 if f == "item" else 200 if f == "owner" else 10 if f == "due" else MAX_TEXT
                data[f] = _text(get(f), limit)
        rows.append(FmeaRow(**data))
    return ImportResult(header_row=best_idx + 1, rows=rows, skipped=skipped, mapped=mapped, unmapped=unmapped,
                        warnings=warnings)


__all__ = [
    "AP", "FIELDS", "ITEM_LABEL", "MAX_ROWS", "POLICY_VERSION", "SOURCE", "TYPES", "TYPE_LABEL", "DocumentCheck",
    "FmeaInputError", "FmeaIssue", "FmeaRow", "FmeaType", "ImportResult", "RowCheck", "RowScore", "action_priority",
    "check_document", "check_row", "columns", "rows_from_table", "rpn", "score_row", "xlsx_table",
]
