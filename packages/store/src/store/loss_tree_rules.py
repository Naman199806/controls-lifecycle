"""Loss tree and fault-code map rules (brief 213): pure functions, no database, no LLM.

A plant's loss tree names its own reasons (up to 3 levels, e.g. Breakdown > Filler > Jam at infeed). Every leaf rolls up to
one of the six big losses, or to *planned stop* (excluded from availability), so KPIs compare across plants. A fault map
sends a PLC fault code to a leaf reason. Everything that decides a roll-up here is a fixed, cited rule.

Node shape (JSON, ids are stable so a rename keeps history)::

    {"id": "<uuid or short key>", "parent_id": null | "<id>", "name": "Jam at infeed",
     "big_loss": "minor_stops" | ... (leaves only), "retired_into": null | "<active leaf id>"}

A node is *retired* when ``retired_into`` is set: it takes no new stops, and its history counts under the leaf it points to.
Nothing is ever deleted, so history never has an orphan reason.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence

from .errors import StoreInvalidInput, StoreInvalidTransition

RULES_SOURCE = ("Six big losses of Total Productive Maintenance (Nakajima, 1988; JIPM): equipment failure, setup and "
                "adjustment, idling and minor stops, reduced speed, startup/process defects, production defects. Planned stops "
                "are excluded from availability: ISO 22400-2:2014 (planned busy time) and OEE practice (SEMI E10 scheduled "
                "downtime).")

PLANNED = "planned_stop"
BIG_LOSSES: tuple[tuple[str, str, str], ...] = (
    ("breakdowns", "Breakdowns", "Equipment failure: the machine stops and needs a repair."),
    ("setup_changeover", "Setup and changeover", "Product change, adjustment and warm-up before the next good run."),
    ("minor_stops", "Minor stops", "Short stops a person clears in a moment: jams, blocked sensors."),
    ("speed_loss", "Speed loss", "Running below the rated speed."),
    ("startup_rejects", "Startup rejects", "Scrap and rework while the machine settles after a start."),
    ("production_rejects", "Production rejects", "Scrap and rework during steady running."),
    (PLANNED, "Planned stops", "Breaks, planned maintenance, no order: excluded from availability."),
)
BIG_KEYS = tuple(k for k, _, _ in BIG_LOSSES)
LOSS_LABEL = {k: label for k, label, _ in BIG_LOSSES}
#: Losses that take away time (availability), speed and quality for the OEE factors they hit.
FACTOR = {"breakdowns": "availability", "setup_changeover": "availability", "minor_stops": "availability",
          "speed_loss": "performance", "startup_rejects": "quality", "production_rejects": "quality", PLANNED: "excluded"}

MAX_DEPTH = 3
MAX_NODES = 300
MAX_NAME = 80
MAX_CSV_ROWS = 2000
UNCLASSIFIED = "unclassified"

# error codes (stable strings; the API returns them under error.details.loss_code)
TREE_INVALID = "LOSS_TREE_INVALID"
ORPHAN = "LOSS_TREE_ORPHAN"
MAP_INVALID = "LOSS_MAP_INVALID"
CSV_INVALID = "LOSS_CSV_INVALID"
CONTROLLED = "LOSS_TREE_CONTROLLED"
NO_CHANGE = "LOSS_NO_CHANGE"
BAD_STATE = "LOSS_BAD_STATE"
NOT_AN_APPROVER = "LOSS_NOT_AN_APPROVER"
NO_APPROVERS = "LOSS_NO_APPROVERS"
REASON_REQUIRED = "LOSS_REASON_REQUIRED"


def bad(loss_code: str, message: str, /, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"loss_code": loss_code, **details})


def blocked(loss_code: str, message: str, /, **details: Any) -> StoreInvalidTransition:
    return StoreInvalidTransition(message, details={"loss_code": loss_code, **details})


def blocked_live(what: str) -> StoreInvalidTransition:
    return blocked(CONTROLLED, f"This plant is live, so {what} changes only through a change request that Production and Quality approve.")


def same_tree(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]]) -> bool:
    norm = lambda t: sorted(((n["id"], n.get("parent_id"), n["name"], n.get("big_loss"), n.get("retired_into")) for n in t), key=str)  # noqa: E731
    return norm(a) == norm(b)


# ---- sample tree ----------------------------------------------------------------------------------------------------

#: (path, big loss) for the labelled sample tree. A starting point only: each plant renames it into its own words.
SAMPLE_PATHS: tuple[tuple[str, str], ...] = (
    ("Breakdown > Filler > Valve or seal failure", "breakdowns"),
    ("Breakdown > Filler > Drive or motor fault", "breakdowns"),
    ("Breakdown > Conveyor > Motor or gearbox", "breakdowns"),
    ("Breakdown > Electrical > Sensor or wiring", "breakdowns"),
    ("Setup > Changeover > Format change", "setup_changeover"),
    ("Setup > Changeover > Cleaning", "setup_changeover"),
    ("Setup > Adjustment > Warm-up", "setup_changeover"),
    ("Minor stop > Infeed > Jam at infeed", "minor_stops"),
    ("Minor stop > Infeed > Blocked sensor", "minor_stops"),
    ("Minor stop > Outfeed > Backed up", "minor_stops"),
    ("Speed > Running slow > Operator set slow", "speed_loss"),
    ("Speed > Running slow > Worn parts", "speed_loss"),
    ("Reject > Startup > Scrap after start", "startup_rejects"),
    ("Reject > Production > Out of spec", "production_rejects"),
    ("Planned > Breaks > Shift break", PLANNED),
    ("Planned > Maintenance > Planned PM", PLANNED),
)


def key_of(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).casefold()


def build_from_paths(paths: Iterable[tuple[Sequence[str], str]], *, existing: Optional[Sequence[Mapping[str, Any]]] = None,
                     new_id: Any = None) -> list[dict[str, Any]]:
    """Make nodes from (names top to bottom, big loss). Same-name siblings are reused; ids come from ``new_id`` (or a counter)."""
    counter = [0]

    def nid() -> str:
        if new_id is not None:
            return str(new_id())
        counter[0] += 1
        return f"n{counter[0]}"

    nodes: list[dict[str, Any]] = [dict(n) for n in (existing or [])]
    index: dict[tuple[Optional[str], str], str] = {(n["parent_id"], key_of(n["name"])): n["id"] for n in nodes}
    for names, big in paths:
        parent: Optional[str] = None
        for depth, raw in enumerate(names):
            name = re.sub(r"\s+", " ", raw.strip())
            k = (parent, key_of(name))
            if k not in index:
                node = {"id": nid(), "parent_id": parent, "name": name, "big_loss": None, "retired_into": None}
                nodes.append(node)
                index[k] = node["id"]
            parent = index[k]
        if parent is not None:
            for n in nodes:
                if n["id"] == parent:
                    n["big_loss"] = big
    return nodes


def sample_tree(new_id: Any = None) -> list[dict[str, Any]]:
    return build_from_paths(((tuple(p.split(" > ")), b) for p, b in SAMPLE_PATHS), new_id=new_id)


# ---- structure ------------------------------------------------------------------------------------------------------

def children_of(nodes: Sequence[Mapping[str, Any]]) -> dict[Optional[str], list[Mapping[str, Any]]]:
    out: dict[Optional[str], list[Mapping[str, Any]]] = {}
    for n in nodes:
        out.setdefault(n.get("parent_id"), []).append(n)
    return out


def is_leaf(node_id: str, kids: Mapping[Optional[str], Any]) -> bool:
    return not kids.get(node_id)


def depth_of(node_id: str, by_id: Mapping[str, Mapping[str, Any]]) -> int:
    d, seen, cur = 1, {node_id}, by_id[node_id].get("parent_id")
    while cur is not None:
        if cur in seen or cur not in by_id:
            return 99
        seen.add(cur)
        d += 1
        cur = by_id[cur].get("parent_id")
    return d


def path_names(node_id: str, by_id: Mapping[str, Mapping[str, Any]]) -> list[str]:
    out: list[str] = []
    cur: Optional[str] = node_id
    seen: set[str] = set()
    while cur is not None and cur in by_id and cur not in seen:
        seen.add(cur)
        out.append(str(by_id[cur]["name"]))
        cur = by_id[cur].get("parent_id")
    return list(reversed(out))


def validate_tree(nodes: Any, *, previous: Optional[Sequence[Mapping[str, Any]]] = None) -> list[dict[str, Any]]:
    """Return the cleaned nodes or raise. Rules: up to 3 levels; no orphan (parent exists, no cycle); sibling names unique;
    every active leaf rolls up to one big loss and a parent has none; a retired node points at an active leaf; and a node of
    the ``previous`` tree can be retired but never dropped (renaming keeps its id, so history keeps its reason)."""
    if not isinstance(nodes, (list, tuple)):
        raise bad(TREE_INVALID, "The loss tree must be a list of reasons.")
    if len(nodes) > MAX_NODES:
        raise bad(TREE_INVALID, f"A loss tree holds up to {MAX_NODES} reasons.")
    clean: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for raw in nodes:
        if not isinstance(raw, Mapping):
            raise bad(TREE_INVALID, "Each reason is an object with an id and a name.")
        nid = str(raw.get("id") or "").strip()
        name = re.sub(r"\s+", " ", str(raw.get("name") or "").strip())
        if not nid or len(nid) > 64:
            raise bad(TREE_INVALID, "Each reason needs an id (up to 64 characters).")
        if nid in by_id:
            raise bad(TREE_INVALID, "Two reasons share an id.", id=nid)
        if not 1 <= len(name) <= MAX_NAME:
            raise bad(TREE_INVALID, f"A reason name is 1 to {MAX_NAME} characters.", id=nid)
        big = raw.get("big_loss") or None
        if big is not None and big not in BIG_KEYS:
            raise bad(TREE_INVALID, "That is not one of the six big losses (or planned stops).", id=nid, big_loss=str(big))
        parent = raw.get("parent_id") or None
        into = raw.get("retired_into") or None
        node = {"id": nid, "parent_id": str(parent) if parent else None, "name": name, "big_loss": big,
                "retired_into": str(into) if into else None}
        by_id[nid] = node
        clean.append(node)
    kids = children_of(clean)
    for n in clean:
        if n["parent_id"] is not None and n["parent_id"] not in by_id:
            raise bad(ORPHAN, f"“{n['name']}” sits under a reason that does not exist.", id=n["id"])
    for n in clean:
        d = depth_of(n["id"], by_id)
        if d > MAX_DEPTH:
            raise bad(TREE_INVALID, f"“{n['name']}” is deeper than {MAX_DEPTH} levels (or loops back on itself).", id=n["id"])
    seen: set[tuple[Optional[str], str]] = set()
    for n in clean:
        k = (n["parent_id"], key_of(n["name"]))
        if k in seen:
            raise bad(TREE_INVALID, f"Two reasons here are called “{n['name']}”.", id=n["id"])
        seen.add(k)
    for n in clean:
        leaf = is_leaf(n["id"], kids)
        if leaf and n["big_loss"] is None:
            raise bad(TREE_INVALID, f"“{n['name']}” needs one of the six big losses (or planned stops).", id=n["id"])
        if not leaf and n["big_loss"] is not None:
            raise bad(TREE_INVALID, f"“{n['name']}” has reasons under it, so the big loss is set on those.", id=n["id"])
    for n in clean:
        if n["retired_into"] is not None:
            target = by_id.get(n["retired_into"])
            if target is None or target["retired_into"] is not None or not is_leaf(target["id"], kids) or target["id"] == n["id"]:
                raise bad(ORPHAN, f"“{n['name']}” is retired into a reason that is not an active leaf.", id=n["id"])
            if not is_leaf(n["id"], kids):
                raise bad(TREE_INVALID, f"“{n['name']}” has reasons under it, so retire those one by one.", id=n["id"])
    if previous is not None:
        missing = [p["name"] for p in previous if str(p["id"]) not in by_id]
        if missing:
            raise bad(ORPHAN, "Reasons are retired, never deleted, so history keeps its reason: " + ", ".join(sorted(missing)[:5]) + ".",
                      ids=[str(p["id"]) for p in previous if str(p["id"]) not in by_id][:20])
    return clean


def active_leaves(nodes: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    kids = children_of(nodes)
    return [n for n in nodes if is_leaf(n["id"], kids) and not n.get("retired_into")]


def resolve_leaf(node_id: Optional[str], by_id: Mapping[str, Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The leaf a reason counts under: itself, or the leaf it was retired into. None if unknown or not a leaf."""
    if node_id is None:
        return None
    n = by_id.get(node_id)
    for _ in range(5):
        if n is None:
            return None
        if n.get("retired_into"):
            n = by_id.get(str(n["retired_into"]))
            continue
        return n if n.get("big_loss") else None
    return None


def roll_up(nodes: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Reason id -> big loss, for every leaf (a retired reason takes the big loss of the leaf it points to)."""
    by_id = {str(n["id"]): n for n in nodes}
    out: dict[str, str] = {}
    for n in nodes:
        leaf = resolve_leaf(str(n["id"]), by_id)
        if leaf is not None:
            out[str(n["id"])] = str(leaf["big_loss"])
    return out


def reason_view(nodes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Active leaves for pickers (brief 211): id, path, big loss. Order follows the tree."""
    by_id = {str(n["id"]): n for n in nodes}
    return [{"id": str(n["id"]), "path": path_names(str(n["id"]), by_id), "label": " › ".join(path_names(str(n["id"]), by_id)),
             "big_loss": str(n["big_loss"]), "big_loss_label": LOSS_LABEL[str(n["big_loss"])],
             "excluded_from_availability": n["big_loss"] == PLANNED} for n in active_leaves(nodes)]


# ---- fault-code map -------------------------------------------------------------------------------------------------

def code_key(code: str) -> str:
    """Fault codes compare without case, spaces or leading zeros: ' F021 ' and 'f21' are the same code."""
    c = re.sub(r"\s+", "", (code or "")).casefold()
    m = re.fullmatch(r"([a-z\-_.]*)0*(\d+)", c)
    return f"{m.group(1)}{m.group(2)}" if m else c


def validate_map_entry(code: Any, reason_id: Any, *, machine_id: Any = None, model: Any = None,
                       active_ids: Optional[set[str]] = None) -> dict[str, Any]:
    c = re.sub(r"\s+", " ", str(code or "").strip())
    if not 1 <= len(c) <= 60:
        raise bad(MAP_INVALID, "A fault code is 1 to 60 characters.")
    if bool(machine_id) == bool(model):
        raise bad(MAP_INVALID, "A fault map line belongs to one machine or one machine model, not both and not neither.", code=c)
    m = re.sub(r"\s+", " ", str(model or "").strip())
    if model and not 1 <= len(m) <= 120:
        raise bad(MAP_INVALID, "A model name is 1 to 120 characters.", code=c)
    rid = str(reason_id or "").strip()
    if not rid:
        raise bad(MAP_INVALID, f"Fault code {c} needs a reason.", code=c)
    if active_ids is not None and rid not in active_ids:
        raise bad(ORPHAN, f"Fault code {c} points at a reason that is not an active leaf of the loss tree.", code=c, reason_id=rid)
    return {"code": c, "code_key": code_key(c), "reason_id": rid, "machine_id": str(machine_id) if machine_id else None,
            "model": key_of(m) if model else None, "model_label": m or None}


def resolve_fault(code: str, *, machine_id: Optional[str], model: Optional[str],
                  entries: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The map line for a fault code: the machine's own line wins over its model's. None when unmapped."""
    k = code_key(code)
    mk = key_of(model) if model else None
    best: Optional[Mapping[str, Any]] = None
    for e in entries:
        if e["code_key"] != k:
            continue
        if machine_id is not None and e.get("machine_id") and str(e["machine_id"]) == str(machine_id):
            return e
        if mk is not None and e.get("model") and e["model"] == mk:
            best = e
    return best


# ---- CSV ------------------------------------------------------------------------------------------------------------

def _read_csv(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    text = (text or "").lstrip("﻿")
    if len(text) > 2_000_000:
        raise bad(CSV_INVALID, "That file is too large: split it (up to 2000 rows).")
    sample = text[:2000]
    delim = ";" if sample.count(";") > sample.count(",") else ("\t" if sample.count("\t") > sample.count(",") else ",")
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    got = [(reader.line_num, r) for r in reader if any(c.strip() for c in r)]
    if len(got) < 2:
        raise bad(CSV_INVALID, "The file needs a header row and at least one row.")
    if len(got) - 1 > MAX_CSV_ROWS:
        raise bad(CSV_INVALID, f"Up to {MAX_CSV_ROWS} rows per file.")
    return [h.strip().casefold() for h in got[0][1]], got[1:]


def _col(header: Sequence[str], *names: str) -> Optional[int]:
    for n in names:
        if n in header:
            return header.index(n)
    return None


_BIG_ALIASES = {k: k for k in BIG_KEYS}
_BIG_ALIASES.update({label.casefold(): k for k, label, _ in BIG_LOSSES})
_BIG_ALIASES.update({"breakdown": "breakdowns", "setup": "setup_changeover", "changeover": "setup_changeover",
                     "setup and changeover": "setup_changeover", "setup/changeover": "setup_changeover",
                     "minor stop": "minor_stops", "minor stops": "minor_stops", "speed": "speed_loss",
                     "startup reject": "startup_rejects", "production reject": "production_rejects",
                     "planned": PLANNED, "planned stops": PLANNED, "planned stop": PLANNED})


def big_loss_of(text: str) -> Optional[str]:
    return _BIG_ALIASES.get(re.sub(r"[\s_-]+", " ", (text or "").strip().casefold())) or _BIG_ALIASES.get((text or "").strip().casefold())


def parse_tree_csv(text: str, *, new_id: Any = None) -> list[dict[str, Any]]:
    """Columns: ``level 1``, ``level 2``, ``level 3`` (or one ``path`` column with ' > '), and ``big loss``."""
    header, body = _read_csv(text)
    big_i = _col(header, "big loss", "big_loss", "loss", "six big losses")
    if big_i is None:
        raise bad(CSV_INVALID, "Add a “big loss” column: breakdowns, setup_changeover, minor_stops, speed_loss, startup_rejects, production_rejects or planned_stop.")
    path_i = _col(header, "path", "reason")
    lvl = [i for i in (_col(header, f"level {n}", f"level{n}", f"level_{n}") for n in (1, 2, 3)) if i is not None]
    if path_i is None and not lvl:
        raise bad(CSV_INVALID, "Add “level 1”, “level 2”, “level 3” columns (or one “path” column with ›, > or / between levels).")
    paths: list[tuple[list[str], str]] = []
    for n, row in body:
        get = lambda i: row[i].strip() if i is not None and i < len(row) else ""  # noqa: E731
        names = ([p for p in re.split(r"\s*(?:>|›|/)\s*", get(path_i)) if p] if path_i is not None and not lvl
                 else [get(i) for i in lvl if get(i)])
        if not names:
            continue
        big = big_loss_of(get(big_i))
        if big is None:
            raise bad(CSV_INVALID, f"Row {n}: “{get(big_i)}” is not one of the six big losses (or planned stops).", row=n)
        if len(names) > MAX_DEPTH:
            raise bad(CSV_INVALID, f"Row {n}: a reason has up to {MAX_DEPTH} levels.", row=n)
        paths.append((names, big))
    if not paths:
        raise bad(CSV_INVALID, "No reasons found in the file.")
    return validate_tree(build_from_paths(paths, new_id=new_id))


def parse_map_csv(text: str) -> list[dict[str, Any]]:
    """Columns: ``code``, ``reason`` (the leaf's path, e.g. ``Minor stop > Infeed > Jam at infeed``), and ``machine`` or ``model``.
    Returns raw rows ``{row, code, reason, machine, model}``; the store resolves names to ids and reports every miss."""
    header, body = _read_csv(text)
    ci, ri = _col(header, "code", "fault code", "fault"), _col(header, "reason", "path", "loss reason")
    if ci is None or ri is None:
        raise bad(CSV_INVALID, "The file needs a “code” column and a “reason” column (the reason's full path in the loss tree).")
    mi, di = _col(header, "machine", "machine name"), _col(header, "model", "machine model")
    out: list[dict[str, Any]] = []
    for n, row in body:
        g = lambda i: row[i].strip() if i is not None and i < len(row) else ""  # noqa: E731
        if not g(ci) and not g(ri):
            continue
        out.append({"row": n, "code": g(ci), "reason": g(ri), "machine": g(mi) or None, "model": g(di) or None})
    if not out:
        raise bad(CSV_INVALID, "No fault codes found in the file.")
    return out


def find_by_path(text: str, nodes: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """An active leaf by its path (›, > or / between levels) or, if unique, by its last name."""
    want = [key_of(p) for p in re.split(r"\s*(?:>|›|/)\s*", text or "") if p.strip()]
    if not want:
        return None
    by_id = {str(n["id"]): n for n in nodes}
    leaves = active_leaves(nodes)
    exact = [n for n in leaves if [key_of(x) for x in path_names(str(n["id"]), by_id)] == want]
    if exact:
        return exact[0]
    tail = [n for n in leaves if key_of(str(n["name"])) == want[-1]]
    return tail[0] if len(tail) == 1 and len(want) == 1 else None


# ---- classify and re-roll-up ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Stop:
    """One stop for the roll-up. ``reason`` is the recorded reason (a node id, a reason path or text) and ``fault`` the PLC code."""
    minutes: float
    reason: Optional[str] = None
    fault: Optional[str] = None
    machine_id: Optional[str] = None
    model: Optional[str] = None
    planned: bool = False


def classify(stop: Stop, nodes: Sequence[Mapping[str, Any]], entries: Sequence[Mapping[str, Any]]) -> str:
    """The big loss a stop counts under. Order: a reason recorded on the stop, then its fault code through the map, then a
    stop flagged planned, else ``unclassified``. Fixed order, so the same stop always lands in the same place."""
    by_id = {str(n["id"]): n for n in nodes}
    if stop.reason:
        leaf = resolve_leaf(stop.reason, by_id)
        if leaf is None:
            hit = find_by_path(stop.reason, nodes)
            leaf = hit if hit is not None else _retired_by_path(stop.reason, nodes, by_id)
        if leaf is not None:
            return str(leaf["big_loss"])
    if stop.fault:
        e = resolve_fault(stop.fault, machine_id=stop.machine_id, model=stop.model, entries=entries)
        if e is not None:
            leaf = resolve_leaf(str(e["reason_id"]), by_id)
            if leaf is not None:
                return str(leaf["big_loss"])
    return PLANNED if stop.planned else UNCLASSIFIED


def _retired_by_path(text: str, nodes: Sequence[Mapping[str, Any]], by_id: Mapping[str, Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    want = [key_of(p) for p in re.split(r"\s*(?:>|›|/)\s*", text or "") if p.strip()]
    for n in nodes:
        if n.get("retired_into") and [key_of(x) for x in path_names(str(n["id"]), by_id)] == want:
            return resolve_leaf(str(n["id"]), by_id)
    return None


def minutes_by_loss(stops: Sequence[Stop], nodes: Sequence[Mapping[str, Any]], entries: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    out = {k: 0.0 for k in (*BIG_KEYS, UNCLASSIFIED)}
    for s in stops:
        out[classify(s, nodes, entries)] += max(0.0, float(s.minutes))
    return {k: round(v, 1) for k, v in out.items()}


def reroll_diff(stops: Sequence[Stop], *, old_nodes: Sequence[Mapping[str, Any]], new_nodes: Sequence[Mapping[str, Any]],
                old_entries: Sequence[Mapping[str, Any]], new_entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """History run through both versions: minutes per big loss before and after, what moved, and the availability effect.
    This is what approvers read before they approve (a change here changes past KPIs)."""
    before = minutes_by_loss(stops, old_nodes, old_entries)
    after = minutes_by_loss(stops, new_nodes, new_entries)
    moved = 0
    moved_min = 0.0
    for s in stops:
        if classify(s, old_nodes, old_entries) != classify(s, new_nodes, new_entries):
            moved += 1
            moved_min += max(0.0, float(s.minutes))
    rows = [{"loss": k, "label": LOSS_LABEL.get(k, "Not classified"), "before": before[k], "after": after[k],
             "change": round(after[k] - before[k], 1)} for k in (*BIG_KEYS, UNCLASSIFIED)]
    avail = lambda m: round(sum(m[k] for k in BIG_KEYS if FACTOR[k] == "availability"), 1)  # noqa: E731
    return {"rows": rows, "stops": len(stops), "stops_moved": moved, "minutes_moved": round(moved_min, 1),
            "availability_loss_before": avail(before), "availability_loss_after": avail(after),
            "excluded_before": before[PLANNED], "excluded_after": after[PLANNED], "source": RULES_SOURCE}


def unmapped_faults(stops: Sequence[Stop], nodes: Sequence[Mapping[str, Any]], entries: Sequence[Mapping[str, Any]], *,
                    limit: int = 200) -> list[dict[str, Any]]:
    """Fault codes no map line and no recorded reason covers, biggest minutes first, so the largest get mapped first."""
    agg: dict[tuple[Optional[str], str], dict[str, Any]] = {}
    for s in stops:
        if not s.fault or s.planned:
            continue
        if classify(Stop(s.minutes, s.reason, s.fault, s.machine_id, s.model), nodes, entries) != UNCLASSIFIED:
            continue
        k = (s.machine_id, code_key(s.fault))
        a = agg.setdefault(k, {"code": s.fault.strip(), "code_key": k[1], "machine_id": s.machine_id, "model": s.model,
                               "minutes": 0.0, "stops": 0})
        a["minutes"] += max(0.0, float(s.minutes))
        a["stops"] += 1
    out = sorted(agg.values(), key=lambda a: (-a["minutes"], a["code_key"]))
    total = sum(a["minutes"] for a in out) or 1.0
    run = 0.0
    for a in out:
        a["minutes"] = round(a["minutes"], 1)
        run += a["minutes"]
        a["cumulative_share"] = round(min(1.0, run / total), 3)
    return out[:limit]


# ---- fault-map changes -----------------------------------------------------------------------------------------------

def _scope_key(e: Mapping[str, Any]) -> tuple[Optional[str], Optional[str], str]:
    return (str(e["machine_id"]) if e.get("machine_id") else None, e.get("model") or None, e["code_key"])


def apply_map_ops(entries: Sequence[Mapping[str, Any]], ops: Sequence[Mapping[str, Any]], *,
                  active_ids: Optional[set[str]]) -> list[dict[str, Any]]:
    """The map after a list of lines: ``reason_id`` set = add or change, ``reason_id`` empty = remove. Every kept line is
    validated against the active leaves, so a map can never point at a reason that is gone."""
    cur = {_scope_key(e): dict(e) for e in entries}
    if len(ops) > MAX_CSV_ROWS:
        raise bad(MAP_INVALID, f"Up to {MAX_CSV_ROWS} fault map lines per change.")
    for o in ops:
        if not o.get("reason_id"):
            ck = code_key(str(o.get("code") or ""))
            cur.pop((str(o["machine_id"]) if o.get("machine_id") else None,
                     key_of(str(o["model"])) if o.get("model") else None, ck), None)
            continue
        e = validate_map_entry(o.get("code"), o.get("reason_id"), machine_id=o.get("machine_id"), model=o.get("model"),
                               active_ids=active_ids)
        old = cur.get(_scope_key(e))
        if old is not None and "id" in old:
            e["id"] = old["id"]
        cur[_scope_key(e)] = e
    out = list(cur.values())
    return sorted(out, key=lambda e: (e["code_key"], str(e.get("machine_id") or ""), str(e.get("model") or "")))
