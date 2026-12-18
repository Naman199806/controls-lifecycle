"""Bulk without pain (brief 261): the fixed rules behind bulk edit, copy line to line and paste import. No database, no AI.

Everything here is a plain function over plain dicts, so the preview a person sees and the change the server makes come from
the same code. Nothing is written to a PLC, MES or CMMS.

* ``plan_edit``   one change applied to many rows -> per row: before, after, or why it is skipped.
* ``diff_fields`` the fields that differ between two versions of a row (what a preview shows).
* ``plan_pm_copy`` / ``plan_checkpoint_copy`` / ``plan_map_copy``  what copying a line's PM plan, round checklist or fault-code
  reason map to another line would add, change or leave alone, item by item.
* ``read_paste``  rows pasted from Excel (tab separated, or comma separated) -> headers and rows.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

MAX_ROWS = 200            # rows one bulk edit may touch
MAX_PASTE_ROWS = 500
MAX_PASTE_CHARS = 200_000
MAX_COPY_ITEMS = 500

EDIT_FIELDS = {"pm_task": ("interval_days", "interval_hours", "owner"), "machine": ("criticality",)}
#: The matrix action (brief 206) each editable field needs. A field its caller may not change is left out and listed.
FIELD_ACTION = {"owner": "tickets.assign"}


class BulkInvalid(ValueError):
    """The request itself is wrong (nothing to change, a value out of range). A 4xx, not a per-row skip."""


@dataclass
class RowPlan:
    id: str
    label: str
    before: dict[str, Any]
    after: dict[str, Any]
    skipped: Optional[str] = None
    #: the fields that really differ; empty and not skipped = "already that way"
    changes: list[dict[str, Any]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return self.skipped is None and bool(self.changes)


def diff_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    """[{field, before, after}] for every field in ``after`` whose value differs from ``before``."""
    return [{"field": k, "before": before.get(k), "after": v} for k, v in after.items() if before.get(k) != v]


def _int(v: Any, name: str, lo: int, hi: int) -> Optional[int]:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise BulkInvalid(f"{name} must be a whole number from {lo} to {hi}.")
    return v


def check_changes(entity: str, changes: Mapping[str, Any]) -> dict[str, Any]:
    """The change, validated. Only fields the caller named are kept; ``None`` clears a field that may be empty."""
    allowed = EDIT_FIELDS.get(entity)
    if allowed is None:
        raise BulkInvalid("That cannot be edited in bulk.")
    out: dict[str, Any] = {}
    for k, v in changes.items():
        if k not in allowed:
            raise BulkInvalid(f"{k} cannot be changed in bulk on this list.")
        if k == "interval_days":
            out[k] = _int(v, "Interval in days", 1, 3650)
        elif k == "interval_hours":
            out[k] = _int(v, "Interval in hours", 1, 200000)
        elif k == "criticality":
            if v is None:
                raise BulkInvalid("Criticality is 1 to 5; it cannot be cleared here.")
            out[k] = _int(v, "Criticality", 1, 5)
        elif k == "owner":
            if v is not None and not (isinstance(v, (tuple, list)) and len(v) == 2 and str(v[1]).strip()):
                raise BulkInvalid("Pick a person for the owner.")
            out[k] = None if v is None else [str(v[0]), str(v[1]).strip()]
    if not out:
        raise BulkInvalid("Pick something to change.")
    return out


def plan_edit(entity: str, rows: Sequence[Mapping[str, Any]], changes: Mapping[str, Any], *,
              blocked: Mapping[str, str] = {}) -> list[RowPlan]:
    """One plan per row. ``rows`` carry ``id``, ``label``, the editable fields and optionally ``locked`` (a reason the row
    cannot be edited). ``blocked`` maps a field to the reason the caller may not change it (left out for every row)."""
    live = {k: v for k, v in changes.items() if k not in blocked}
    out: list[RowPlan] = []
    for r in rows:
        before = {k: r.get(k) for k in changes}
        plan = RowPlan(id=str(r["id"]), label=str(r.get("label") or r["id"]), before=before, after={**before, **live})
        if r.get("locked"):
            plan.skipped = str(r["locked"])
        else:
            plan.changes = diff_fields(before, live)
        out.append(plan)
    return out


def summarise(plans: Sequence[RowPlan]) -> dict[str, int]:
    return {"will_change": sum(p.changed for p in plans), "already": sum(p.skipped is None and not p.changes for p in plans),
            "skipped": sum(p.skipped is not None for p in plans)}


def changed_since(fields: Sequence[str], after: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
    """Undo leaves a row alone when a field the batch set has been changed by someone else since."""
    return any(after.get(f) != current.get(f) for f in fields)


# ---- copy line to line -----------------------------------------------------------------------------------------------

def _key(text: Any) -> str:
    return " ".join(str(text or "").lower().split())


@dataclass
class CopyItem:
    key: str                 # stable id the browser sends back to say "copy this one"
    label: str
    status: str              # new | differs | same | blocked
    changes: list[dict[str, Any]] = field(default_factory=list)
    why: Optional[str] = None
    payload: dict[str, Any] = field(default_factory=dict)


def plan_pm_copy(src: Sequence[Mapping[str, Any]], dst: Sequence[Mapping[str, Any]], dst_machines: Mapping[str, Any]) -> list[CopyItem]:
    """The PM tasks of one line against another. A task goes to the machine with the same name on the target line; the
    same title on that machine is the same task. ``src``/``dst`` rows: id, machine_name, machine_id, title, kind,
    interval_days, interval_hours. ``dst_machines``: folded machine name -> machine id."""
    have = {(_key(t["machine_name"]), _key(t["title"])): t for t in dst}
    out: list[CopyItem] = []
    for t in src:
        label = f"{t['machine_name']}: {t['title']}"
        mid = dst_machines.get(_key(t["machine_name"]))
        if mid is None:
            out.append(CopyItem(str(t["id"]), label, "blocked", why=f"The other line has no machine called {t['machine_name']}."))
            continue
        want = {"kind": t["kind"], "interval_days": t.get("interval_days"), "interval_hours": t.get("interval_hours")}
        payload = {"machine_id": str(mid), "title": t["title"], **want, "failure_mode": t.get("failure_mode")}
        cur = have.get((_key(t["machine_name"]), _key(t["title"])))
        if cur is None:
            out.append(CopyItem(str(t["id"]), label, "new", payload=payload))
            continue
        ch = diff_fields({k: cur.get(k) for k in want}, want)
        out.append(CopyItem(str(t["id"]), label, "differs" if ch else "same", changes=ch, payload={**payload, "task_id": str(cur["id"])}))
    return out


_CP_FIELDS = ("type", "machine", "area", "unit", "min", "max", "choices", "normal")


def plan_checkpoint_copy(src_rows: Sequence[Mapping[str, Any]], dst_rows: Sequence[Mapping[str, Any]]) -> list[CopyItem]:
    """Checkpoints (rows of a ``rounds`` table section) against another section. The same check text on the same machine is
    the same checkpoint. ``rows`` are the section's rows: ``{"id", "cells": {...}}``."""
    def cells(r: Mapping[str, Any]) -> dict[str, str]:
        return {k: str(v or "").strip() for k, v in (r.get("cells") or {}).items()}
    have = {(_key(cells(r).get("check")), _key(cells(r).get("machine"))): cells(r) for r in dst_rows}
    out: list[CopyItem] = []
    for r in src_rows:
        c = cells(r)
        if not c.get("check"):
            continue
        label = f"{c['machine']}: {c['check']}" if c.get("machine") else c["check"]
        cur = have.get((_key(c["check"]), _key(c.get("machine"))))
        if cur is None:
            out.append(CopyItem(str(r.get("id")), label, "new", payload={"cells": c}))
            continue
        ch = [d for d in diff_fields({k: cur.get(k, "") for k in _CP_FIELDS}, {k: c.get(k, "") for k in _CP_FIELDS})
              if _key(d["before"]) != _key(d["after"])]       # capital letters alone are not a difference
        out.append(CopyItem(str(r.get("id")), label, "differs" if ch else "same", changes=ch, payload={"cells": c}))
    return out


def apply_checkpoint_copy(dst_rows: Sequence[Mapping[str, Any]], items: Sequence[CopyItem]) -> list[dict[str, Any]]:
    """The target section's rows after copying ``items``: new ones are added at the end, differing ones are replaced in place."""
    rows = [{"id": r.get("id"), "cells": dict(r.get("cells") or {})} for r in dst_rows]
    index = {(_key(r["cells"].get("check")), _key(r["cells"].get("machine"))): i for i, r in enumerate(rows)}
    for it in items:
        c = it.payload["cells"]
        k = (_key(c.get("check")), _key(c.get("machine")))
        if k in index:
            rows[index[k]]["cells"] = dict(c)
        else:
            rows.append({"cells": dict(c)})
    return rows


def plan_map_copy(src: Sequence[Mapping[str, Any]], dst: Sequence[Mapping[str, Any]], dst_machines: Mapping[str, Any]) -> list[CopyItem]:
    """Fault-code -> stop-reason lines of a line's machines against the target line's. Each goes to the machine with the same
    name. ``src``/``dst`` lines: code, code_key, reason_id, machine_id, machine_name."""
    have = {(str(e["machine_id"]), e["code_key"]): e for e in dst if e.get("machine_id")}
    out: list[CopyItem] = []
    for e in src:
        label = f"{e['machine_name']}: {e['code']}"
        mid = dst_machines.get(_key(e["machine_name"]))
        if mid is None:
            out.append(CopyItem(str(e["id"]), label, "blocked", why=f"The other line has no machine called {e['machine_name']}."))
            continue
        payload = {"machine_id": str(mid), "code": e["code"], "reason_id": e["reason_id"]}
        cur = have.get((str(mid), e["code_key"]))
        if cur is None:
            out.append(CopyItem(str(e["id"]), label, "new", payload=payload))
        else:
            ch = diff_fields({"reason_id": cur["reason_id"]}, {"reason_id": e["reason_id"]})
            out.append(CopyItem(str(e["id"]), label, "differs" if ch else "same", changes=ch, payload=payload))
    return out


def pick(items: Sequence[CopyItem], keys: Optional[Sequence[str]]) -> list[CopyItem]:
    """What gets copied: the picked items, or every new/differing one when nothing was picked. Blocked and same are never copied."""
    chosen = set(keys) if keys is not None else None
    return [i for i in items if i.status in ("new", "differs") and (chosen is None or i.key in chosen)]


def copy_summary(items: Sequence[CopyItem]) -> dict[str, int]:
    out = {"new": 0, "differs": 0, "same": 0, "blocked": 0}
    for i in items:
        out[i.status] += 1
    return out


# ---- paste from Excel ------------------------------------------------------------------------------------------------

def read_paste(text: str) -> tuple[list[str], list[list[str]]]:
    """Rows pasted from a spreadsheet: tab separated (what Excel puts on the clipboard), or comma separated. The first row is
    the headers. Blank rows are dropped. Raises ``BulkInvalid`` for nothing, too much, or only a header."""
    if not text or not text.strip():
        raise BulkInvalid("Paste the rows first, with the column headings on top.")
    if len(text) > MAX_PASTE_CHARS:
        raise BulkInvalid(f"That is too much to paste at once (up to {MAX_PASTE_CHARS // 1000} KB). Import the file instead.")
    t = text.lstrip("\ufeff")
    first = t.split("\n", 1)[0]
    delim = "\t" if "\t" in first else ","
    grid = [[c.strip() for c in r] for r in csv.reader(io.StringIO(t), delimiter=delim) if any(c.strip() for c in r)]
    if len(grid) < 2:
        raise BulkInvalid("Paste at least one row under the column headings.")
    if len(grid) - 1 > MAX_PASTE_ROWS:
        raise BulkInvalid(f"Up to {MAX_PASTE_ROWS} rows at a time; this has {len(grid) - 1}.")
    return grid[0], grid[1:]


#: What a pasted column heading may be called, per target (folded). Picked by the browser's mapping step; the server uses the
#: same table when no mapping is sent, so a clean paste needs no questions.
SYNONYMS: dict[str, dict[str, tuple[str, ...]]] = {
    "pm": {
        "machine": ("machine", "equipment", "asset", "machine name", "equipment name"),
        "title": ("title", "task", "pm", "pm task", "description", "job", "job plan", "task description"),
        "kind": ("kind", "type", "task type", "pm type"),
        "interval_days": ("interval days", "interval (days)", "days", "frequency days", "frequency (days)", "interval", "every days", "every (days)", "every"),
        "interval_hours": ("interval hours", "interval (hours)", "hours", "operating hours"),
        "external_id": ("id", "pm id", "pm number", "job plan id", "external id"),
        "failure_mode": ("failure mode", "failure"),
    },
    "spares": {
        "catalog_number": ("catalog number", "catalog", "catalogue number", "part number", "part", "part no", "pn", "item"),
        "on_hand": ("on hand", "qty", "quantity", "stock", "on hand qty"),
        "min_qty": ("min", "min qty", "minimum", "reorder point"),
        "max_qty": ("max", "max qty", "maximum"),
        "bin": ("bin", "location", "shelf"),
        "unit_cost": ("unit cost", "cost", "price"),
        "lead_time_days": ("lead time", "lead time days", "lead time (days)"),
        "vendor": ("vendor", "supplier", "manufacturer"),
        "description": ("description", "name", "part description"),
    },
    "machines": {
        "name": ("name", "machine", "machine name", "equipment", "asset", "asset name"),
        "criticality": ("criticality", "critical", "priority"),
        "category": ("category", "type", "class"),
        "oem": ("oem", "manufacturer", "make", "vendor"),
        "model": ("model", "model number"),
        "downtime_cost_per_hour": ("downtime cost", "downtime cost per hour", "cost per hour", "downtime $/h"),
    },
}
REQUIRED = {"pm": ("machine", "title"), "spares": ("catalog_number",), "machines": ("name",)}


def guess_mapping(target: str, headers: Sequence[str]) -> dict[str, str]:
    """Header -> field, from the fixed synonym table. A heading it does not know maps to "" (skipped), never a guess."""
    table = SYNONYMS[target]
    lookup = {_key(s): f for f, names in table.items() for s in names}
    out, used = {}, set()
    for h in headers:
        f = lookup.get(_key(h), "")
        if f in used:
            f = ""
        if f:
            used.add(f)
        out[h] = f
    return out


def mapping_problems(target: str, headers: Sequence[str], mapping: Mapping[str, str]) -> list[str]:
    known = set(SYNONYMS[target])
    out, seen = [], {}
    for h in headers:
        f = mapping.get(h, "")
        if not f:
            continue
        if f not in known:
            out.append(f'"{f}" is not a field you can paste into here.')
        elif f in seen:
            out.append(f'{f} is fed by both "{seen[f]}" and "{h}". One column per field.')
        seen.setdefault(f, h)
    for f in REQUIRED[target]:
        if f not in seen:
            out.append(f"Pick a column for {f.replace('_', ' ')}. Nothing can be pasted without it.")
    return out


def mapped_rows(target: str, headers: Sequence[str], rows: Sequence[Sequence[str]], mapping: Mapping[str, str]) -> list[dict[str, Any]]:
    """Each pasted row as {field: text}, with its 1-based row number under ``row``. Empty cells are left out."""
    out = []
    for n, r in enumerate(rows, start=1):
        d: dict[str, Any] = {"row": n}
        for c, h in enumerate(headers):
            f = mapping.get(h, "")
            v = (r[c] if c < len(r) else "").strip()
            if f and v:
                d[f] = v
        out.append(d)
    return out


def whole_number(v: Any, name: str, lo: int, hi: int) -> Optional[int]:
    """Text from a sheet -> an int ("30", "30.0", "1,200"), None when blank. Raises ValueError with a plain sentence."""
    if v is None or str(v).strip() == "":
        return None
    try:
        f = float(str(v).strip().replace(",", ""))
    except ValueError:
        raise ValueError(f'{name} "{v}" is not a number.') from None
    if f != int(f) or not lo <= int(f) <= hi:
        raise ValueError(f"{name} must be a whole number from {lo} to {hi} (it says {v}).")
    return int(f)
