"""Names we know (brief 329): what a plant's files call its lines and machines.

Fixed rules, no model. A file name that is not exactly ours is never merged by itself: ``check`` says which of our
lines or machines it might be, a person answers, and ``remember`` keeps the answer (yes or no) for every later file.
``aliases`` is what the imports read.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("line", "machine")
MAX_OPTIONS = 2000
_GENERIC = {"line", "machine", "cell", "area", "station", "unit"}


@dataclass(frozen=True)
class Option:
    id: str
    name: str
    line_id: str
    line_name: str
    plant_id: str


@dataclass(frozen=True)
class Checked:
    kind: str
    name: str
    status: str                 # exact | known | ask | none
    target: Optional[Option]     # the one it is (exact, known) or might be (ask)
    options: list[Option]


def key(name: str) -> str:
    """"LINE3", "Line-03" and "line 3" share a key."""
    return " ".join(str(int(t)) if t.isdigit() else t for t in re.findall(r"[^\W\d_]+|\d+", name.casefold()))


def is_exact(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _score(mine: set[str], theirs: set[str]) -> int:
    """Tokens shared when one name sits inside the other; 0 when they cannot be the same thing."""
    short, long = (mine, theirs) if len(mine) <= len(theirs) else (theirs, mine)
    if not short or not short <= long or short <= _GENERIC:
        return 0
    a, b = ({t for t in s if t.isdigit()} for s in (mine, theirs))
    # A number on only one side is a model or size ("Capper 12 head"); two different ones are two things.
    if a and b and not (a <= b or b <= a):
        return 0
    return len(short)


def candidate(name: str, options: Sequence[tuple[str, str]]) -> Optional[str]:
    """The one option the name might be, or None when there is none or more than one as likely."""
    mine = key(name)
    same = [i for i, n in options if key(n) == mine]
    if same:
        return same[0] if len(same) == 1 else None
    scored = sorted(((_score(set(mine.split()), set(key(n).split())), i) for i, n in options), reverse=True)
    if not scored or scored[0][0] == 0 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def options(s: TenantSession, kind: str, *, line_id: UUID | None = None,
            plant_id: UUID | None = None) -> list[Option]:
    """The tenant's lines or machines, optionally of one line or plant."""
    where, params = ["true"], {"n": MAX_OPTIONS}
    if line_id is not None:
        where.append("l.id = :l")
        params["l"] = line_id
    if plant_id is not None:
        where.append("l.plant_id = :p")
        params["p"] = plant_id
    if kind == "line":
        sql = ("select l.id, l.name, l.id as line_id, l.name as line_name, l.plant_id from line l "
               f"where {' and '.join(where)} order by l.name, l.id limit :n")
    else:
        sql = ("select m.id, m.name, l.id as line_id, l.name as line_name, l.plant_id from machine m "
               f"join line l on l.id = m.line_id where {' and '.join(where)} order by m.name, m.id limit :n")
    return [Option(str(r.id), r.name, str(r.line_id), r.line_name, str(r.plant_id)) for r in rows(s, sql, **params)]


def _answers(s: TenantSession, kind: str) -> dict[str, list[tuple[str, bool]]]:
    """normalised name -> [(target id, same)] for every answer a person gave."""
    out: dict[str, list[tuple[str, bool]]] = {}
    for r in rows(s, "select normalised, coalesce(machine_id, line_id) as target, same from known_name "
                     "where kind = :k order by id limit :n", k=kind, n=MAX_OPTIONS * 5):
        out.setdefault(r.normalised, []).append((str(r.target), r.same))
    return out


def check(s: TenantSession, kind: str, names: Sequence[str], *, line_id: UUID | None = None,
          plant_id: UUID | None = None) -> list[Checked]:
    """What each file name is: ours exactly, known from an answer, a question to ask, or nothing we have."""
    if kind not in KINDS:
        raise StoreInvalidInput(f"unknown kind {kind!r}", details={"allowed": list(KINDS)})
    opts = options(s, kind, line_id=line_id, plant_id=plant_id)
    by_id = {o.id: o for o in opts}
    answers = _answers(s, kind)
    out: list[Checked] = []
    for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
        said = answers.get(key(name), [])
        yes = [by_id[t] for t, same in said if same and t in by_id]
        exact = [o for o in opts if is_exact(o.name, name)]
        if exact:
            status, target = "exact", exact[0]
        elif len(yes) == 1:
            status, target = "known", yes[0]
        else:
            no = {t for t, same in said if not same}
            found = candidate(name, [(o.id, o.name) for o in opts if o.id not in no])
            status, target = ("ask", by_id[found]) if found else ("none", None)
        out.append(Checked(kind=kind, name=name, status=status, target=target, options=opts))
    return out


def remember(s: TenantSession, kind: str, name: str, target_id: UUID, same: bool) -> None:
    """A person's answer: ``name`` is (or is not) this line or machine."""
    if kind not in KINDS:
        raise StoreInvalidInput(f"unknown kind {kind!r}", details={"allowed": list(KINDS)})
    raw, norm = name.strip()[:200], key(name)[:200]
    if not norm:
        raise StoreInvalidInput("the name has no letters or digits")
    require_visible(s, kind, target_id)
    machine_id = target_id if kind == "machine" else None
    line_id = target_id if kind == "line" else one_or_none(
        s, "select line_id from machine where id = :id", id=target_id).line_id
    if same:    # one answer per name: on this line for a machine, anywhere for a line
        execute(s, "delete from known_name where kind = :k and normalised = :n and same "
                   "and (:k = 'line' or line_id = :l)", k=kind, n=norm, l=line_id)
    execute(s, "insert into known_name (id, tenant_id, kind, line_id, machine_id, raw_name, normalised, same, "
               "confirmed_by) values (:id, :t, :k, :l, :m, :r, :n, :s, :u) on conflict on constraint known_name_uniq "
               "do update set raw_name = excluded.raw_name, same = excluded.same, "
               "confirmed_by = excluded.confirmed_by",
            id=uuid7(), t=s.tenant_id, k=kind, l=line_id, m=machine_id, r=raw, n=norm, s=same, u=s.user_id)


@dataclass(frozen=True)
class Aliases:
    """The answered "yes" names, for an import to look up."""
    lines: dict[str, list[str]]                      # key -> line ids
    machines: dict[str, list[tuple[str, str]]]       # key -> (line id, machine id)

    def line(self, name: str | None, among: Sequence[str] | None = None) -> Optional[str]:
        got = [i for i in self.lines.get(key(name or ""), []) if among is None or i in among]
        return got[0] if len(got) == 1 else None

    def machine(self, name: str | None, line_id: str | None = None) -> Optional[str]:
        got = [m for ln, m in self.machines.get(key(name or ""), []) if line_id is None or ln == line_id]
        return got[0] if len(got) == 1 else None


def aliases(s: TenantSession) -> Aliases:
    lines: dict[str, list[str]] = {}
    machines: dict[str, list[tuple[str, str]]] = {}
    for r in rows(s, "select kind, normalised, line_id, machine_id from known_name where same order by id limit :n",
                  n=MAX_OPTIONS * 5):
        if r.kind == "line":
            lines.setdefault(r.normalised, []).append(str(r.line_id))
        else:
            machines.setdefault(r.normalised, []).append((str(r.line_id), str(r.machine_id)))
    return Aliases(lines, machines)


__all__ = ["KINDS", "Aliases", "Checked", "Option", "aliases", "candidate", "check", "is_exact", "key", "options",
           "remember"]
