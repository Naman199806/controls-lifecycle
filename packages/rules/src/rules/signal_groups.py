"""Which signals are the same decision (brief 365). Fixed rules only: no model, no clock, no network.

A person approves signals in groups. This module says what may share one approval and what must be looked at alone.
It never approves anything.

Source: Racklore brief 365 (tasks/365-approve-signals-in-groups.md). Tag roles and state codes: brief 113
(rules.signals).

* Role. From the tag's own name (rules.signals.suggest_roles). Certain only when the whole last name is in CERTAIN.
* Machine. The part of the tag's path before its name. Certain only when it is the machine's name (spaces, case and
  punctuation aside) or a person has said before that this spelling is that machine. Anything else is a question.
* Same decision. Same role, same tag name, same kind of value, same kind of machine. Machines of one kind share a name
  but for its number ("Filler 1" ... "Filler 9"). Machines that are the only one of their kind share a group with the
  others built the same way (the same tag name and kind of value).
* Never in a group: a tag named or coded differently from its neighbours, a value the role cannot show, two tags for
  one signal, a name that is not certain.
* A group cannot be approved together while a machine's values disagree with what the tags mean (it says running and
  its counter stands still, or it says stopped and the counter goes on), while a tag has no value yet, or while its
  source is not being read.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Optional

from .signals import DEFAULT_STATE_RULE, StateRule, suggest_roles

SOURCE = "Racklore brief 365 (tasks/365-approve-signals-in-groups.md)"
STILL_AFTER = timedelta(seconds=60)          # or ten ideal cycles, when that is longer
MAX_CANDIDATES = 500
CERTAIN: dict[str, frozenset[str]] = {
    "run_state": frozenset({"state", "status", "run", "running", "runstate", "machinestate", "machinestatus"}),
    "good_count": frozenset({"good", "goodcount", "goodparts", "goodcounter", "goodtotal"}),
    "reject_count": frozenset({"reject", "rejects", "rejectcount", "scrap", "scrapcount", "badcount"}),
    "fault_code": frozenset({"fault", "faultcode", "alarmcode", "errorcode", "stopreason"}),
    "speed": frozenset({"speed", "actualspeed", "linespeed", "machinespeed"}),
}
ROLE_ORDER = tuple(CERTAIN)
_STATE_KEYS = ("running", "stopped", "faulted", "idle")


@dataclass(frozen=True)
class Tag:
    connection_id: str
    address: str
    name: str                    # the browsed path, e.g. "Line/Filler.State"


@dataclass(frozen=True)
class Machine:
    id: str
    name: str


@dataclass(frozen=True)
class Value:
    value: Optional[str]
    read_at: datetime            # when the newest reading arrived
    changed_at: datetime         # when the value now held was first seen
    watched_since: datetime      # when the first reading arrived


@dataclass(frozen=True)
class Approved:
    connection_id: str
    address: str
    machine_id: str
    role: str
    params: Mapping[str, Any] = field(default_factory=dict)
    approval_id: Optional[str] = None


@dataclass(frozen=True)
class Why:
    code: str
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Item:
    connection_id: str
    address: str
    name: str
    tag: str
    role: str
    machine_id: Optional[str]
    value: Optional[Value] = None
    why: tuple[Why, ...] = ()


@dataclass(frozen=True)
class Group:
    key: str
    role: str
    tag: str
    kind: Optional[str]                          # "Filler" when all are of one kind, else None
    items: tuple[Item, ...]
    choices: Mapping[str, Any]                   # what was chosen for the same signal before; offered, not approved


@dataclass(frozen=True)
class NameQuestion:
    """A spelling in the tag paths that is not certainly one of our machines."""
    name: str
    items: tuple[Item, ...]
    closest: Optional[str]                       # machine id, a suggestion for the person


@dataclass(frozen=True)
class Plan:
    names: tuple[NameQuestion, ...]
    singles: tuple[Item, ...]
    groups: tuple[Group, ...]
    disagreements: Mapping[str, Why]             # machine id -> why its values do not fit their meaning


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def split_name(name: str) -> tuple[Optional[str], str]:
    """("Filler", "State") from "Line/Filler.State"; (None, "FillerState") when the name is all one word."""
    parts = [p for p in re.split(r"[/\\.]", name) if p.strip()]
    if not parts:
        return None, name
    return (parts[-2] if len(parts) > 1 else None), parts[-1]


def kind_of(name: str) -> tuple[str, str]:
    """(key, word) of a machine's kind: its name without a trailing number."""
    word = re.sub(r"[\s_#-]*\d+\s*$", "", name).strip() or name
    return _alnum(word), word


def candidates(tags: Sequence[Tag]) -> list[tuple[Tag, str]]:
    """The tags whose names read like a signal, with that role."""
    roles = {s.address: s.role for s in suggest_roles([t.name for t in tags], [])}
    return [(t, roles[t.name]) for t in tags if t.name in roles][:MAX_CANDIDATES]


def _number(text: Optional[str]) -> Optional[float]:
    try:
        n = float(str(text).strip())
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def state_rule(params: Mapping[str, Any]) -> StateRule:
    if any(params.get(k) for k in _STATE_KEYS):
        return StateRule(**{k: tuple(params.get(k) or ()) for k in _STATE_KEYS})
    return DEFAULT_STATE_RULE


def _state_of(value: Optional[str], rule: StateRule) -> Optional[str]:
    if value is None:
        return None
    n = _number(value)
    return rule.classify(n if n is not None else value)


def _text(value: str) -> str:
    n = _number(value)
    return str(int(n)) if n is not None and n.is_integer() else value


def bad_value(role: str, value: Optional[str], params: Mapping[str, Any]) -> bool:
    """A value the role cannot show. No value is not a bad value."""
    if value is None or not str(value).strip():
        return False
    n = _number(value)
    if role == "run_state":
        return _state_of(value, state_rule(params)) is None
    if role in ("good_count", "reject_count"):
        return n is None or n < 0 or not n.is_integer()
    if role == "fault_code":
        return n is not None and (n < 0 or not n.is_integer())
    return n is None or n < 0


def disagreement(state: Optional[Value], count: Optional[Value], params: Mapping[str, Any], now: datetime,
                 ideal_cycle_seconds: float = 0) -> Optional[str]:
    """"still": says running, the counter stands still. "counting": says not running, the counter goes on."""
    if state is None or count is None:
        return None
    now_is = _state_of(state.value, state_rule(params))
    if now_is is None:
        return None
    wait = max(STILL_AFTER, timedelta(seconds=10 * ideal_cycle_seconds))
    if now_is == "running":
        still = min(now - state.changed_at, now - count.changed_at, now - count.watched_since)
        return "still" if still >= wait else None
    moved = count.changed_at > count.watched_since
    return "counting" if moved and count.changed_at - state.changed_at >= wait else None


def _closest(token: str, machines: Sequence[Machine]) -> Optional[str]:
    mine = _alnum(token)
    scored = sorted(((SequenceMatcher(None, mine, _alnum(m.name)).ratio(), m.name, m.id) for m in machines),
                    key=lambda x: (-x[0], x[1], x[2]))
    return scored[0][2] if scored and scored[0][0] >= 0.5 else None


def _value_kind(value: Optional[Value]) -> Optional[str]:
    if value is None or value.value is None:
        return None
    return "number" if _number(value.value) is not None else "text"


def _choices(peers: Sequence[Approved]) -> dict[str, Any]:
    """The choices every approved peer agrees on."""
    out: dict[str, Any] = {}
    for key in (*_STATE_KEYS, "reasons", "planned_codes", "ideal_cycle_seconds"):
        seen = [p.params.get(key) for p in peers]
        if seen and seen[0] not in (None, "", [], {}) and all(v == seen[0] for v in seen):
            out[key] = seen[0]
    return out


def build(tags: Sequence[Tag], machines: Sequence[Machine], approved: Sequence[Approved],
          values: Mapping[tuple[str, str], Value], *, now: datetime,
          known: Callable[[str], Optional[str]] = lambda name: None) -> Plan:
    """What is left to approve on one line. ``values`` is keyed by (connection id, address); ``known`` gives the
    machine a person has said a spelling means."""
    by_id = {m.id: m for m in machines}
    exact: dict[str, list[str]] = {}
    for m in machines:
        exact.setdefault(_alnum(m.name), []).append(m.id)
    kinds = {m.id: kind_of(m.name) for m in machines}
    size: dict[str, int] = {}
    for key, _word in kinds.values():
        size[key] = size.get(key, 0) + 1

    def bucket(machine_id: str) -> str:
        key = kinds[machine_id][0]
        return key if size[key] > 1 else ""

    def machine_of(token: Optional[str]) -> Optional[str]:
        if token is None:
            return None
        same = exact.get(_alnum(token), [])
        if len(same) == 1:
            return same[0]
        said = known(token)
        return said if said in by_id else None

    found = candidates(sorted(tags, key=lambda t: (t.name, t.address, t.connection_id)))
    taken_address = {(a.connection_id, a.address) for a in approved}
    taken_signal = {(a.machine_id, a.role) for a in approved}
    tag_at = {(t.connection_id, t.address): t for t in tags}

    # How each role is usually named and coded on this line, approved signals included.
    shapes: dict[tuple[str, str], tuple[str, str, Optional[str]]] = {}      # (machine, role) -> leaf, text, kind
    peers: dict[tuple[str, str], list[Approved]] = {}                        # (role, leaf) -> approved rows
    for a in approved:
        t = tag_at.get((a.connection_id, a.address))
        if t is None or a.machine_id not in by_id:
            continue
        leaf = split_name(t.name)[1]
        shapes[(a.machine_id, a.role)] = (_alnum(leaf), leaf, _value_kind(values.get((a.connection_id, a.address))))
        peers.setdefault((a.role, _alnum(leaf)), []).append(a)

    questions: dict[str, list[Item]] = {}
    spelled: dict[str, str] = {}
    mine: dict[tuple[str, str], list[Item]] = {}                             # (machine, role) -> pending tags
    singles: list[Item] = []
    for t, role in found:
        if (t.connection_id, t.address) in taken_address:
            continue
        token, leaf = split_name(t.name)
        item = Item(t.connection_id, t.address, t.name, leaf, role, machine_of(token),
                    values.get((t.connection_id, t.address)))
        if item.machine_id is None:
            if token is None:
                singles.append(_with(item, Why("no_machine")))
            else:
                spelled.setdefault(_alnum(token), token)
                questions.setdefault(_alnum(token), []).append(item)
        elif (item.machine_id, role) not in taken_signal:
            mine.setdefault((item.machine_id, role), []).append(item)

    for (machine_id, role), items in mine.items():
        if len(items) == 1:
            leaf = items[0].tag
            shapes[(machine_id, role)] = (_alnum(leaf), leaf, _value_kind(items[0].value))

    usual: dict[str, tuple[tuple[str, Optional[str]], str, int]] = {}
    held: dict[str, dict[tuple[str, Optional[str]], int]] = {}
    name_of: dict[tuple[str, str], str] = {}
    for (_machine, role), (leaf_key, leaf, value_kind) in shapes.items():
        counts = held.setdefault(role, {})
        counts[(leaf_key, value_kind)] = counts.get((leaf_key, value_kind), 0) + 1
        name_of.setdefault((role, leaf_key), leaf)
    for role, counts in held.items():
        shape, n = sorted(counts.items(), key=lambda x: (-x[1], x[0][0], str(x[0][1])))[0]
        usual[role] = (shape, name_of[(role, shape[0])], n)

    grouped: dict[tuple[str, str, str, str], list[Item]] = {}
    for (machine_id, role), items in mine.items():
        if len(items) > 1:
            others = [i.tag for i in items]
            singles.extend(_with(i, Why("two_candidates", {"tags": others})) for i in items)
            continue
        item = items[0]
        leaf_key, value_kind = _alnum(item.tag), _value_kind(item.value)
        choices = _choices(peers.get((role, leaf_key), []))
        why: list[Why] = []
        if leaf_key not in CERTAIN[role]:
            why.append(Why("uncertain_name", {"tag": item.tag}))
        if bad_value(role, item.value.value if item.value else None, choices):
            why.append(Why("bad_value", {"value": _text(item.value.value or "")}))   # type: ignore[union-attr]
        shape, usual_tag, n = usual[role]
        if n > 1 and held[role][(leaf_key, value_kind)] == 1 and (leaf_key, value_kind) != shape:
            code = "differs_name" if leaf_key != shape[0] else "differs_value"
            why.append(Why(code, {"tag": item.tag, "usual": usual_tag, "count": n}))
        if why:
            singles.append(_with(item, *why))
        else:
            # a tag with no value yet waits with the others of its name, and holds the group until it has one
            grouped.setdefault((role, leaf_key, value_kind or "", bucket(machine_id)), []).append(item)

    # A tag with no value yet joins the group of its name that has one.
    for key in [k for k in grouped if not k[2]]:
        role, leaf_key, _none, kind_key = key
        home = next((k for k in grouped if k[2] and (k[0], k[1], k[3]) == (role, leaf_key, kind_key)), None)
        if home:
            grouped[home].extend(grouped.pop(key))

    disagreements: dict[str, Why] = {}
    signal_value: dict[tuple[str, str], Optional[Value]] = {}
    signal_params: dict[tuple[str, str], Mapping[str, Any]] = {}
    for (machine_id, role), items in mine.items():
        if len(items) == 1:
            signal_value[(machine_id, role)] = items[0].value
            signal_params[(machine_id, role)] = _choices(peers.get((role, _alnum(items[0].tag)), []))
    for a in approved:
        signal_value[(a.machine_id, a.role)] = values.get((a.connection_id, a.address))
        signal_params[(a.machine_id, a.role)] = a.params
    for machine_id in by_id:
        ideal = signal_params.get((machine_id, "good_count"), {}).get("ideal_cycle_seconds") or 0
        code = disagreement(signal_value.get((machine_id, "run_state")), signal_value.get((machine_id, "good_count")),
                            signal_params.get((machine_id, "run_state"), {}), now, float(ideal))
        if code:
            disagreements[machine_id] = Why(code)

    order = {m.id: (m.name.casefold(), m.id) for m in machines}
    groups = []
    for (role, leaf_key, value_kind, kind_key), items in grouped.items():
        items.sort(key=lambda i: order[i.machine_id])                        # type: ignore[index]
        words = {kinds[i.machine_id][1] for i in items}                      # type: ignore[index]
        key = "|".join((role, leaf_key, value_kind, kind_key))
        groups.append(Group(key=key, role=role, tag=items[0].tag, kind=words.pop() if kind_key else None,
                            items=tuple(items), choices=_choices(peers.get((role, leaf_key), []))))
    groups.sort(key=lambda g: (ROLE_ORDER.index(g.role), g.kind or "", g.tag.casefold(), g.key))
    names = tuple(NameQuestion(spelled[k], tuple(v), _closest(spelled[k], machines))
                  for k, v in sorted(questions.items()))
    singles.sort(key=lambda i: (order.get(i.machine_id or "", ("", "")), ROLE_ORDER.index(i.role), i.name, i.address))
    return Plan(names=names, singles=tuple(singles), groups=tuple(groups), disagreements=disagreements)


def _with(item: Item, *why: Why) -> Item:
    return Item(item.connection_id, item.address, item.name, item.tag, item.role, item.machine_id, item.value, why)


def held_back(group: Group, plan: Plan, machines: set[str], down: set[str]) -> list[tuple[str, str]]:
    """Why the machines of ``group`` in ``machines`` cannot be approved together: (machine id, code)."""
    out: list[tuple[str, str]] = []
    for i in group.items:
        if i.machine_id not in machines:
            continue
        if i.connection_id in down:
            out.append((i.machine_id, "not_read"))                           # type: ignore[arg-type]
        elif i.value is None or i.value.value is None:
            out.append((i.machine_id, "no_value"))                           # type: ignore[arg-type]
        elif group.role in ("run_state", "good_count") and i.machine_id in plan.disagreements:
            out.append((i.machine_id, plan.disagreements[i.machine_id].code))  # type: ignore[index,arg-type]
    return out


__all__ = ["Approved", "CERTAIN", "Group", "Item", "Machine", "NameQuestion", "Plan", "SOURCE", "STILL_AFTER", "Tag",
           "Value", "Why", "bad_value", "build", "candidates", "disagreement", "held_back", "kind_of", "split_name",
           "state_rule"]
