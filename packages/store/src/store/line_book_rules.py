"""Line book rules (brief 202): which sections are General or Controlled, who must approve, content shape and diffs.

Pure and deterministic: no database, no LLM. A section is General (saved and published at once) or Controlled (a change
request that every required team approves) by its TYPE, never by who edits it. Defaults below; an admin changes them per
plant, but turning a Controlled type into General itself needs approval (``make_general``).

Why a change request for the controlled types: ISO 9001:2015 8.5.6 (control of changes: review and record who authorised
a change that affects production) and IATF 16949 8.5.6.1; safety rules and lockout points follow OSHA 29 CFR 1910.147
(procedures are reviewed and the affected employees are told). The approvals are records and instructions to people:
nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import difflib
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Optional, Sequence

from .errors import StoreInvalidInput, StoreInvalidTransition

RULES_SOURCE = ("Line book approval rules: change control per ISO 9001:2015 8.5.6 and IATF 16949 8.5.6.1; safety and "
                "lockout procedures per OSHA 29 CFR 1910.147. Which teams approve is set per plant.")

CONTENT_KINDS = ("rich_text", "table", "checklist", "gallery", "contacts", "links")
PAGE_KINDS = ("plant", "line", "machine", "free")
LINK_KINDS = ("ticket", "project", "sop", "manual", "url")
DECISIONS = ("approve", "reject", "changes")
OPEN_STATUSES = ("draft", "in_review", "changes_requested", "approved")
MAX_TEXT = 20000
MAX_ROWS = 200
MAX_COLUMNS = 12
MAX_CELL = 300
REMIND_AFTER = timedelta(hours=24)
ESCALATE_AFTER = timedelta(hours=72)

# Stable codes the API maps (docs/error-codes.md): in details.book_code.
CONTROLLED = "BOOK_SECTION_CONTROLLED"
GENERAL = "BOOK_SECTION_GENERAL"
CONTENT_INVALID = "BOOK_CONTENT_INVALID"
VERSION_CONFLICT = "BOOK_VERSION_CONFLICT"
NOT_AN_APPROVER = "BOOK_NOT_AN_APPROVER"
OWN_CHANGE = "BOOK_OWN_CHANGE"
NO_APPROVERS = "BOOK_NO_APPROVERS"
NOT_YOURS = "BOOK_NOT_YOURS"
BAD_STATE = "BOOK_BAD_STATE"
REASON_REQUIRED = "BOOK_REASON_REQUIRED"
NEEDS_APPROVAL = "BOOK_NEEDS_APPROVAL"
NO_CHANGE = "BOOK_NO_CHANGE"
TYPE_UNKNOWN = "BOOK_TYPE_UNKNOWN"


def bad(code: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"book_code": code, **details})


def blocked(code: str, message: str, **details: Any) -> StoreInvalidTransition:
    return StoreInvalidTransition(message, details={"book_code": code, **details})


# ---- section types and the approval matrix --------------------------------------------------------------------------

@dataclass(frozen=True)
class SectionType:
    key: str
    label: str
    content_kind: str
    controlled: bool
    teams: tuple[str, ...] = ()        # default approvers, by team name (brief 200); "all must approve"
    ack: bool = False                  # affected people must acknowledge "read and understood"
    moc_kind: str = "procedure"        # the Management of change kind the request mirrors (brief 125)
    hint: str = ""


SECTION_TYPES: tuple[SectionType, ...] = (
    SectionType("announcements", "Announcements", "rich_text", False, hint="News for everyone on the line."),
    SectionType("contacts", "Contacts", "contacts", False, hint="Who to call, by shift."),
    SectionType("shift_pattern", "Shift pattern", "rich_text", False),
    SectionType("notes", "Notes", "rich_text", False),
    SectionType("how_to", "How-to tips", "rich_text", False),
    SectionType("photos", "Photos", "gallery", False),
    SectionType("lessons", "Lessons learned", "rich_text", False),
    SectionType("links", "Links", "links", False, hint="Tickets, projects, SOPs and manuals."),
    SectionType("faq", "FAQ", "rich_text", False),
    SectionType("settings", "Machine settings and setpoints", "table", True, ("Controls", "Production", "Quality"), True,
                "parameter", "Setpoints with unit, minimum and maximum."),
    SectionType("recipe", "Recipes and changeover parameters", "table", True, ("Production", "Quality"), False, "parameter"),
    SectionType("safety", "Safety rules and LOTO points", "checklist", True, ("EHS", "Production"), True, "procedure"),
    SectionType("quality_spec", "Quality specs and inspection limits", "table", True, ("Quality", "Engineering"), False,
                "parameter"),
    SectionType("sop_steps", "SOP steps", "checklist", True, ("Production", "Quality"), True, "procedure"),
    SectionType("plc_version", "PLC and program versions", "table", True, ("Controls", "Engineering"), True, "plc"),
    SectionType("substitution", "Spare part substitutions", "table", True, ("Maintenance", "Engineering"), False,
                "part_substitution"),
    SectionType("bom", "Bill of materials", "table", True, ("Maintenance", "Engineering"), False, "part_substitution"),
    SectionType("rounds", "Operator round", "table", True, ("Production", "Maintenance"), False, "procedure",
                "Checkpoints in order: clean, inspect, lubricate, tighten."),
)
TYPES: dict[str, SectionType] = {t.key: t for t in SECTION_TYPES}


@dataclass(frozen=True)
class TypeRule:
    """A section type as one plant sees it: defaults plus that plant's overrides, with teams resolved to ids."""
    key: str
    label: str
    content_kind: str
    controlled: bool
    team_ids: tuple[str, ...]
    ack: bool
    moc_kind: str
    hint: str = ""


def resolve_type(key: str, overrides: Mapping[str, Any], teams: Sequence[Mapping[str, Any]]) -> TypeRule:
    """The plant's rule for a section type. ``overrides`` is book_setting.types; ``teams`` the plant's teams (id, name)."""
    base = TYPES.get(key)
    if base is None:
        raise bad(TYPE_UNKNOWN, "That section type does not exist.", type=key)
    o = overrides.get(key) or {}
    by_name = {str(t["name"]).strip().lower(): str(t["id"]) for t in teams}
    known = {str(t["id"]) for t in teams}
    if "team_ids" in o:
        ids = tuple(i for i in (str(x) for x in o["team_ids"]) if i in known)      # a deleted team drops out
    else:
        ids = tuple(by_name[n.lower()] for n in base.teams if n.lower() in by_name)
    return TypeRule(key=key, label=base.label, content_kind=base.content_kind,
                    controlled=bool(o.get("controlled", base.controlled)), team_ids=ids,
                    ack=bool(o.get("ack", base.ack)), moc_kind=base.moc_kind, hint=base.hint)


def required_teams(rule: TypeRule, teams: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The teams that must all approve a change to this type, as stored on the request."""
    names = {str(t["id"]): str(t["name"]) for t in teams}
    return [{"team_id": i, "name": names[i]} for i in rule.team_ids if i in names]


def check_matrix_edit(controlled: Optional[bool], was_controlled: bool, team_ids: Optional[Sequence[str]]) -> None:
    """Admins may make a type Controlled at once and change its teams; Controlled -> General needs approval."""
    if controlled is False and was_controlled:
        raise blocked(NEEDS_APPROVAL, "Turning a Controlled section type into General needs approval from the teams that "
                                      "approve it today. Request it instead.")
    if team_ids is not None and len(set(team_ids)) != len(list(team_ids)):
        raise bad(CONTENT_INVALID, "A team is listed twice.")


# ---- who decides, and what the decisions add up to ------------------------------------------------------------------

@dataclass(frozen=True)
class TeamState:
    team_id: str
    name: str
    state: str                 # pending | approved | rejected | changes
    by_name: Optional[str] = None
    comment: Optional[str] = None
    at: Optional[datetime] = None


@dataclass(frozen=True)
class Evaluation:
    state: str                 # pending | approved | rejected | changes | unrouted
    teams: list[TeamState]
    pending: list[str]


def evaluate(required: Sequence[Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]]) -> Evaluation:
    """All required teams must approve; any team can reject or ask for changes. A team's latest answer counts.

    ``decisions`` are the current round's answers, oldest first. No required team is ``unrouted``: nobody can approve it.
    """
    if not required:
        return Evaluation("unrouted", [], [])
    latest: dict[str, Mapping[str, Any]] = {}
    for d in decisions:
        latest[str(d["team_id"])] = d
    out: list[TeamState] = []
    for r in required:
        d = latest.get(str(r["team_id"]))
        out.append(TeamState(str(r["team_id"]), str(r["name"]), "pending" if d is None else
                             {"approve": "approved", "reject": "rejected", "changes": "changes"}[d["decision"]],
                             None if d is None else d.get("by_name"), None if d is None else d.get("comment"),
                             None if d is None else d.get("created_at")))
    states = {t.state for t in out}
    state = ("rejected" if "rejected" in states else "changes" if "changes" in states else
             "approved" if states == {"approved"} else "pending")
    return Evaluation(state, out, [t.name for t in out if t.state == "pending"])


def can_decide(*, user_id: str, requester_id: Optional[str], is_lead_or_member: bool, team_has_people: bool,
               is_admin: bool) -> Optional[str]:
    """None when allowed, else the reason. The requester never decides their own change (as in Management of change).
    A team nobody belongs to can be decided by an admin, so an empty team cannot block a change forever."""
    if requester_id is not None and user_id == requester_id:
        return "You asked for this change, so another person decides it."
    if is_lead_or_member:
        return None
    if is_admin and not team_has_people:
        return None
    return "Only the team's lead or members decide for the team."


def publish_state(effective_on: Optional[date], today: date) -> str:
    """An approved change publishes on its effective date, or at once when none is set or it has come."""
    return "publish" if effective_on is None or effective_on <= today else "wait"


def reminders_due(submitted_at: Optional[datetime], now: datetime) -> str:
    """none | remind | escalate for a request still in review."""
    if submitted_at is None:
        return "none"
    age = now - submitted_at
    return "escalate" if age >= ESCALATE_AFTER else "remind" if age >= REMIND_AFTER else "none"


# ---- content --------------------------------------------------------------------------------------------------------

def new_id() -> str:
    return uuid.uuid4().hex[:12]


def empty_content(kind: str) -> dict[str, Any]:
    if kind == "rich_text":
        return {"text": ""}
    if kind == "table":
        return {"columns": [{"key": "name", "label": "Name", "unit": ""}, {"key": "value", "label": "Value", "unit": ""}],
                "rows": []}
    return {"items": []} if kind in ("checklist", "gallery", "links") else {"people": []}


def _s(v: Any, hi: int, name: str) -> str:
    if v is None:
        return ""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        raise bad(CONTENT_INVALID, f"{name} must be text")
    t = str(v).strip()
    if len(t) > hi:
        raise bad(CONTENT_INVALID, f"{name} can be up to {hi} characters")
    return t


def validate_content(kind: str, content: Any) -> dict[str, Any]:
    """Normalise a section's content for its kind (ids added, text trimmed). Raises ``BOOK_CONTENT_INVALID``."""
    if kind not in CONTENT_KINDS:
        raise bad(CONTENT_INVALID, "Unknown content kind", kind=kind)
    if not isinstance(content, Mapping):
        raise bad(CONTENT_INVALID, "Content must be an object")
    if kind == "rich_text":
        return {"text": _s(content.get("text"), MAX_TEXT, "text")}
    if kind == "table":
        cols_in = content.get("columns")
        if not isinstance(cols_in, list) or not 1 <= len(cols_in) <= MAX_COLUMNS:
            raise bad(CONTENT_INVALID, f"A table has 1 to {MAX_COLUMNS} columns")
        cols, seen = [], set()
        for c in cols_in:
            if not isinstance(c, Mapping):
                raise bad(CONTENT_INVALID, "A column is an object with a key and a label")
            key = _s(c.get("key"), 40, "column key")
            if not key or key in seen or key == "id":
                raise bad(CONTENT_INVALID, "Every column needs its own key")
            seen.add(key)
            cols.append({"key": key, "label": _s(c.get("label"), 60, "column label") or key, "unit": _s(c.get("unit"), 20, "unit")})
        rows_in = content.get("rows", [])
        if not isinstance(rows_in, list) or len(rows_in) > MAX_ROWS:
            raise bad(CONTENT_INVALID, f"A table has up to {MAX_ROWS} rows")
        rows, ids = [], set()
        for r in rows_in:
            if not isinstance(r, Mapping):
                raise bad(CONTENT_INVALID, "A row is an object")
            rid = _s(r.get("id"), 40, "row id") or new_id()
            if rid in ids:
                raise bad(CONTENT_INVALID, "Two rows share an id")
            ids.add(rid)
            cells_in = r.get("cells") if isinstance(r.get("cells"), Mapping) else {}
            rows.append({"id": rid, "cells": {c["key"]: _s(cells_in.get(c["key"]), MAX_CELL, "cell") for c in cols}})
        return {"columns": cols, "rows": rows}
    field = "people" if kind == "contacts" else "items"
    items_in = content.get(field, [])
    if not isinstance(items_in, list) or len(items_in) > MAX_ROWS:
        raise bad(CONTENT_INVALID, f"A list has up to {MAX_ROWS} entries")
    spec = {"checklist": {"text": 300, "done": None}, "gallery": {"name": 200, "url": 500, "caption": 300},
            "contacts": {"name": 120, "role": 120, "phone": 40, "email": 200, "shift": 60},
            "links": {"label": 200, "kind": 20, "ref": 120, "url": 500}}[kind]
    out, ids = [], set()
    for it in items_in:
        if not isinstance(it, Mapping):
            raise bad(CONTENT_INVALID, "An entry is an object")
        iid = _s(it.get("id"), 40, "id") or new_id()
        if iid in ids:
            raise bad(CONTENT_INVALID, "Two entries share an id")
        ids.add(iid)
        e: dict[str, Any] = {"id": iid}
        for k, hi in spec.items():
            e[k] = bool(it.get(k)) if hi is None else _s(it.get(k), hi, k)
        if kind == "links" and e["kind"] and e["kind"] not in LINK_KINDS:
            raise bad(CONTENT_INVALID, "A link is a ticket, project, sop, manual or url")
        primary = {"checklist": "text", "gallery": "name", "contacts": "name", "links": "label"}[kind]
        if not e[primary]:
            raise bad(CONTENT_INVALID, f"Every entry needs its {primary}")
        out.append(e)
    return {field: out}


def content_text(kind: str, content: Mapping[str, Any]) -> str:
    """All the words of a section, for search and snippets."""
    if kind == "rich_text":
        return str(content.get("text", ""))
    if kind == "table":
        cols = [c["key"] for c in content.get("columns", [])]
        return "\n".join(" · ".join(str(r["cells"].get(k, "")) for k in cols) for r in content.get("rows", []))
    field = "people" if kind == "contacts" else "items"
    return "\n".join(" · ".join(str(v) for k, v in it.items() if k != "id" and isinstance(v, str) and v)
                     for it in content.get(field, []))


def is_blank(kind: str, content: Mapping[str, Any]) -> bool:
    return not content_text(kind, content).strip()


# ---- diff -----------------------------------------------------------------------------------------------------------

def _rows_of(kind: str, content: Mapping[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    if kind == "table":
        return list(content.get("columns", [])), [{"id": r["id"], "cells": dict(r["cells"])} for r in content.get("rows", [])]
    field = "people" if kind == "contacts" else "items"
    its = content.get(field, [])
    keys: list[str] = []
    for it in its:
        for k in it:
            if k != "id" and k not in keys:
                keys.append(k)
    return ([{"key": k, "label": k.replace("_", " ").title(), "unit": ""} for k in keys],
            [{"id": it["id"], "cells": {k: str(it.get(k, "")) for k in keys}} for it in its])


def diff_content(kind: str, old: Optional[Mapping[str, Any]], new: Mapping[str, Any]) -> dict[str, Any]:
    """Old against new. Text by line; tables and lists by row with the changed cells marked."""
    old = old or empty_content(kind)
    if kind == "rich_text":
        a, b = str(old.get("text", "")).splitlines(), str(new.get("text", "")).splitlines()
        lines: list[dict[str, str]] = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
            if tag == "equal":
                lines += [{"op": "same", "text": t} for t in a[i1:i2]]
            else:
                lines += [{"op": "del", "text": t} for t in a[i1:i2]] + [{"op": "add", "text": t} for t in b[j1:j2]]
        added, removed = sum(x["op"] == "add" for x in lines), sum(x["op"] == "del" for x in lines)
        return {"kind": kind, "changed": bool(added or removed), "lines": lines, "columns": [], "rows": [],
                "summary": f"{added} line{'s' if added != 1 else ''} added, {removed} removed" if added or removed else "No change"}
    cols_new, rows_new = _rows_of(kind, new)
    cols_old, rows_old = _rows_of(kind, old)
    cols = list(cols_new) + [c for c in cols_old if c["key"] not in {x["key"] for x in cols_new}]
    old_by = {r["id"]: r for r in rows_old}
    new_ids = {r["id"] for r in rows_new}
    out: list[dict[str, Any]] = []
    changed_cells = added = removed = 0
    for r in rows_new:
        o = old_by.get(r["id"])
        cells = {}
        row_changed = False
        for c in cols:
            nv, ov = r["cells"].get(c["key"], ""), (o["cells"].get(c["key"], "") if o else "")
            ch = o is not None and nv != ov
            cells[c["key"]] = {"old": ov if o else None, "new": nv, "changed": ch}
            row_changed = row_changed or ch
            changed_cells += ch
        status = "added" if o is None else "changed" if row_changed else "same"
        added += o is None
        out.append({"id": r["id"], "status": status, "cells": cells})
    for r in rows_old:
        if r["id"] not in new_ids:
            removed += 1
            out.append({"id": r["id"], "status": "removed", "cells": {
                c["key"]: {"old": r["cells"].get(c["key"], ""), "new": None, "changed": True} for c in cols}})
    parts = [f"{changed_cells} cell{'s' if changed_cells != 1 else ''} changed" if changed_cells else "",
             f"{added} row{'s' if added != 1 else ''} added" if added else "",
             f"{removed} row{'s' if removed != 1 else ''} removed" if removed else ""]
    return {"kind": kind, "changed": bool(changed_cells or added or removed), "lines": [], "columns": cols, "rows": out,
            "summary": ", ".join(p for p in parts if p) or "No change"}


def same_content(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def snippet(text: str, q: str, width: int = 80) -> str:
    i = text.lower().find(q.lower())
    if i < 0:
        return text[:width * 2].replace("\n", " ")
    lo = max(0, i - width // 2)
    return ("…" if lo else "") + text[lo:lo + width * 2].replace("\n", " ")
