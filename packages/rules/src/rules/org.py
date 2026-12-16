"""Org chart rules (brief 223): CSV import validation and Org health. Pure and deterministic, no AI, no database."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence

REQUIRED_COLUMNS = ("email", "title", "department", "plant", "manager_email")
LEVELS = ("director", "manager", "lead", "individual")
MAX_ROWS = 2000
MAX_DIRECT_REPORTS = 25
MAX_LISTED = 200
_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


@dataclass(frozen=True)
class ImportContext:
    departments: Sequence[tuple[str, str]]                 # (key, name)
    plants: Sequence[str]
    lines: Mapping[str, str] = field(default_factory=dict)  # line name -> plant name
    projects: Sequence[str] = ()
    managers: Mapping[str, Optional[str]] = field(default_factory=dict)  # everyone in the chart: email -> manager email


@dataclass
class Row:
    line: int                                              # line number in the file (the header is line 1)
    email: str
    title: str
    department: Optional[str] = None                       # department key
    plant: Optional[str] = None                            # plant name; None = company level
    manager_email: Optional[str] = None
    level: Optional[str] = None
    name: Optional[str] = None
    dotted: Optional[list[tuple[str, str]]] = None         # None = the column is absent: leave dotted lines alone
    action: str = "create"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Preview:
    rows: list[Row]
    file_errors: list[str]

    @property
    def error_count(self) -> int:
        return len(self.file_errors) + sum(1 for r in self.rows if r.errors)

    @property
    def ok(self) -> bool:
        return not self.error_count and bool(self.rows)


def find_loops(parents: Mapping[str, Optional[str]]) -> set[str]:
    """Every key that is part of a reporting loop."""
    looped: set[str] = set()
    done: set[str] = set()
    for start in parents:
        path: dict[str, int] = {}
        node: Optional[str] = start
        while node is not None and node not in done and node not in path:
            path[node] = len(path)
            node = parents.get(node)
        if node is not None and node in path:
            looped.update(k for k, i in path.items() if i >= path[node])
        done.update(path)
    return looped


def _dotted(cell: str, ctx: ImportContext, errors: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    lines = {n.lower(): n for n in ctx.lines}
    projects = {n.lower(): n for n in ctx.projects}
    for part in (p.strip() for p in cell.split(";")):
        if not part:
            continue
        kind, _, target = part.partition(":")
        kind, target = kind.strip().lower(), target.strip()
        if kind not in ("line", "project", "area") or not target:
            errors.append(f"Dotted line '{part}' must look like line:Name, project:Title or area:Name")
            continue
        if kind == "line" and target.lower() not in lines:
            errors.append(f"Dotted line: no line called '{target}'")
        elif kind == "project" and target.lower() not in projects:
            errors.append(f"Dotted line: no project called '{target}'")
        else:
            found = lines if kind == "line" else projects if kind == "project" else {}
            out.append((kind, found.get(target.lower(), target)))
    return list(dict.fromkeys(out))


def validate_csv(text: str, ctx: ImportContext) -> Preview:
    """Check a whole file before anything is written. Every problem is reported on its row."""
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        header = [h.strip().lower() for h in (reader.fieldnames or [])]
        reader.fieldnames = header
        raw = []
        for r in reader:
            raw.append((reader.line_num, r))
            if len(raw) > MAX_ROWS:
                return Preview([], [f"At most {MAX_ROWS} rows in one file"])
    except csv.Error as e:
        return Preview([], [f"The file is not readable CSV: {e}"])
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        return Preview([], [f"Missing column(s): {', '.join(missing)}"])
    if not raw:
        return Preview([], ["The file has no rows"])

    depts = {k.lower(): k for k, _ in ctx.departments} | {n.lower(): k for k, n in ctx.departments}
    plants = {p.lower(): p for p in ctx.plants}
    managers = {e.lower(): (m.lower() if m else None) for e, m in ctx.managers.items()}
    rows: list[Row] = []
    seen: set[str] = set()
    for num, r in raw:
        cell = lambda k: (r.get(k) or "").strip()  # noqa: E731
        row = Row(line=num, email=cell("email").lower(), title=cell("title"), manager_email=cell("manager_email").lower() or None,
                  name=cell("name") or None)
        if not _EMAIL.match(row.email) or len(row.email) > 320:
            row.errors.append("Not a valid email address")
        elif row.email in seen:
            row.errors.append("This email appears twice in the file")
        seen.add(row.email)
        if not row.title:
            row.errors.append("Title is empty")
        elif len(row.title) > 120:
            row.errors.append("Title is longer than 120 characters")
        if len(row.name or "") > 120:
            row.errors.append("Name is longer than 120 characters")
        if dept := cell("department"):
            row.department = depts.get(dept.lower())
            if row.department is None:
                row.errors.append(f"Unknown department '{dept}'")
        else:
            row.warnings.append("No department: Org health will list this person")
        if plant := cell("plant"):
            row.plant = plants.get(plant.lower())
            if row.plant is None:
                row.errors.append(f"Unknown plant '{plant}'")
        if level := cell("level").lower():
            if level in LEVELS:
                row.level = level
            else:
                row.errors.append(f"Level must be one of {', '.join(LEVELS)}")
        if "dotted_line" in header:
            row.dotted = _dotted(cell("dotted_line"), ctx, row.errors)
        row.action = "update" if row.email in managers else "create"
        rows.append(row)

    emails = {r.email for r in rows}
    merged = dict(managers)
    placed: set[str] = set()                               # a repeated email never overrides its first row
    for row in rows:
        m = row.manager_email
        if m == row.email:
            row.errors.append("A person cannot report to themselves")
            continue
        if m and m not in emails and m not in managers:
            row.errors.append(f"Manager '{m}' is not in this file or the org chart")
        if row.email not in placed:
            merged[row.email] = m
            placed.add(row.email)
    looped = find_loops(merged)
    for row in rows:
        if row.email in looped and row.manager_email != row.email:
            row.errors.append("Reporting loop: this person ends up reporting to themselves")
    return Preview(rows, [])


def health(*, people_without_department: Sequence[Mapping[str, Any]], lines: Iterable[tuple[str, str]],
           machines: Iterable[tuple[str, str, str]], owned: Iterable[tuple[str, str]], direct_reports: Mapping[str, int],
           names: Mapping[str, str], vacant: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The Org health panel. A machine is covered when it, or its line, has an owner."""
    have = set(owned)
    no_line = [{"id": i, "name": n} for i, n in lines if ("line", i) not in have]
    no_machine = [{"id": i, "name": n, "line_id": ln} for i, n, ln in machines
                  if ("machine", i) not in have and ("line", ln) not in have]
    wide = sorted(({"user_id": u, "name": names.get(u, u), "direct_reports": n}
                   for u, n in direct_reports.items() if n > MAX_DIRECT_REPORTS),
                  key=lambda x: (-x["direct_reports"], x["name"]))
    out = {"people_without_department": list(people_without_department), "lines_without_owner": no_line,
           "machines_without_owner": no_machine, "wide_spans": wide, "vacant_positions": list(vacant)}
    counts = {k: len(v) for k, v in out.items()}
    return {**{k: v[:MAX_LISTED] for k, v in out.items()}, "counts": counts, "max_direct_reports": MAX_DIRECT_REPORTS}


__all__ = ["ImportContext", "LEVELS", "MAX_DIRECT_REPORTS", "MAX_ROWS", "Preview", "REQUIRED_COLUMNS", "Row",
           "find_loops", "health", "validate_csv"]
