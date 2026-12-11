"""Improvement plan from a stop log (brief 165): what to fix next, how often it stops the line, and what it is worth.

Built only from engines that already exist, plus fixed rules for the free-text notes operators write:

1. **Notes -> words** (``note_words``). Accents dropped, lower case, Greek written in Latin letters
   (``GREEK_TO_LATIN``, one letter -> one or two letters), doubled letters folded ("ΤΕΛΛΑΡΟ" = "ΤΕΛΑΡΟ"), tokens that
   mix letters and digits dropped (product codes such as "9ΚΚ30"), numbers kept ("line 5-6" -> 5, 6), words under
   3 letters and ``STOP_WORDS`` dropped, one inflection ending cut (``ENDINGS``), then the first ``STEM`` (5) letters
   kept and ``SYNONYMS`` folded. "ΣΠΑΣΜΕΝΑ ΤΟΥΒΛΑ" and "σπασμένο τούβλο" give the same words.
2. **Words -> problems**: ``rules.repeat_faults.group_orders`` (brief 118) per location, on the note words; a stop
   with no note ("", "-") is described by its stop name. A problem is a group of at least ``MIN_STOPS`` (2)
   unplanned stops at one location.
3. **Minutes per day** = the problem's unplanned minutes / the working days of the log (the caller gives them).
4. **Recoverable minutes per day** (``RECOVERABLE_RULE``): the minutes of its repeat stops (a stop of the same
   problem at the same location at most ``rules.impact.REPEAT_DAYS`` (14) days after the one before) / working days.
   Those are the stops that would not have happened if the first one had been fixed for good: a ceiling, not a
   promise.
5. **Rank**: recoverable minutes per day, then minutes per day, then location and label.
6. Each problem also carries what the other engines say about its stop category: its place in
   ``rules.kpi.pareto`` by (machine, reason) (the cockpit's "what to fix first", ``rules.today.top_losses``) and the
   ``rules.suggestions`` repeat-stop card that would be open at the end of the log, if any.

Scoring a plan against what happened later (``score``) and the traps (``traps``):

* An after stop belongs to the before problem at its location whose words it shares best (Jaccard of
  ``rules.repeat_faults.jaccard``, at least ``rules.repeat_faults.SIMILARITY``). Its words are its note, or its stop
  name when it has no note.
* **Relabel**: a stop name that is new at a location after (not used there before) is also compared by its own
  words: the cutter's "MECHANICAL FAILURE" with the note "WIRE FAILURE" before is the same problem as a stop named
  "WIRE FAILURE" after. Matched relabelled stops count against the problem, never for it.
* **Note-taking changed** (``thinned``): when the share of a (location, stop name)'s stops with a note falls below
  ``NOTE_DROP`` (half) of what it was, and it was at least ``NOTE_RATE_MIN`` (50%), notes can no longer tell the
  problems in that category apart. The problem is then compared by stop category (all stops of its main stop name
  at its location, before and after, plus its relabelled or note-matched stops elsewhere), and its estimate uses
  the same rule on that set. A silent note is never counted as an improvement.
* **Verdict** (``verdict``): "still open" when the drop is under ``STILL_OPEN_SHARE`` (20%) of before; "close" when
  the minutes per day recovered are within ``CLOSE_FLOOR`` (0.5 min/day) or ``CLOSE_SHARE`` (30%) of the estimate;
  otherwise "overestimated" or "underestimated".

Pure: no clock, no I/O, no LLM. Inputs are sorted first, so the same stops in any order give the same plan. Nothing
here decides that a part is compatible or safe to install. The plan says what the records point at; it never claims
that following it caused a change.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence

from . import repeat_faults as rf
from .impact import REPEAT_DAYS
from .kpi import Stop, pareto
from .suggestions import repeat_stop_suggestions
from .today import top_losses

METHOD_VERSION = "improvement-plan-1"
MIN_STOPS = 2
STEM = 5
PLAN_SIZE = 10
TOP_LOSSES = 5
NOTE_DROP = 0.5
NOTE_RATE_MIN = 0.5
STILL_OPEN_SHARE = 0.2
CLOSE_SHARE = 0.3
CLOSE_FLOOR = 0.5
MAX_NOTES_SHOWN = 3
SILENT = frozenset({"", "-", "--", "n/a", "na", "none"})

GREEK_TO_LATIN = {
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l",
    "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f",
    "χ": "ch", "ψ": "ps", "ω": "o",
}
#: Greek function words (as transliterated and folded) and English ones, 3 letters or more.
STOP_WORDS = frozenset({
    "den", "tis", "tin", "ton", "toy", "tous", "toys", "sto", "sti", "stin", "stis", "ston", "stoys", "sta", "apo",
    "kai", "gia", "logo", "logos", "ena", "enan", "mia", "kata", "meta", "prin", "pano", "mesa", "ochi", "poy",
    "the", "and", "for", "with", "from", "after", "before",
})
ENDINGS = ("oys", "oy", "on", "es", "os", "as", "is", "a", "o", "i", "e", "y")
SYNONYMS = {"xekin": "ekino", "espas": "spasm", "espaz": "spasm", "teler": "telar"}

RECOVERABLE_RULE = (f"Recoverable minutes per day = minutes of the problem's repeat stops (same problem, same "
                    f"location, at most {REPEAT_DAYS} days after the one before: rules.impact's repeat rule) / "
                    f"working days. The first stop of each run is not counted. A ceiling if the cause were fixed "
                    f"for good, not a promise.")
GROUPING_RULE = ("Notes normalised by fixed rules (accents, case, Greek -> Latin letters, doubled letters, product "
                 "codes dropped, one ending cut, first 5 letters) and grouped per location by "
                 f"rules.repeat_faults.group_orders (shared words, Jaccard >= {rf.SIMILARITY}). A stop without a "
                 f"note is described by its stop name. A problem has at least {MIN_STOPS} unplanned stops.")
VERDICT_RULE = (f"'still open' if the drop is under {STILL_OPEN_SHARE:.0%} of before; 'close' if minutes per day "
                f"recovered are within {CLOSE_FLOOR} min/day or {CLOSE_SHARE:.0%} of the estimate; otherwise "
                "'overestimated' or 'underestimated'.")


# ---- inputs ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LogStop:
    ref: str                    # where a person finds the row, e.g. "DowntimeDataset.csv line 12"
    location: str               # the machine / station the cause started at
    stop: str                   # the stop name (category) as logged
    start: datetime
    minutes: float
    note: str = ""              # free text the operator wrote
    planned: bool = False
    group: str = ""             # the stop group (FAILURE, MATERIALS, ...)

    @property
    def has_note(self) -> bool:
        return self.note.strip().lower() not in SILENT


def _order(stops: Iterable[LogStop]) -> list[LogStop]:
    return sorted(stops, key=lambda s: (s.start, s.location, s.stop, s.ref))


def _unplanned(stops: Iterable[LogStop]) -> list[LogStop]:
    return [s for s in _order(stops) if not s.planned]


# ---- notes -> words -------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+")
_HAS_LETTER = re.compile(r"[a-z]")
_HAS_DIGIT = re.compile(r"\d")
_DOUBLE = re.compile(r"(.)\1+")


def _fold(text: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()
    t = "".join(GREEK_TO_LATIN.get(c, c) for c in t)
    return _DOUBLE.sub(r"\1", t)


def stem(word: str) -> str:
    w = word
    if len(w) > 3:
        for e in ENDINGS:
            if w.endswith(e) and len(w) - len(e) >= 3:
                w = w[: -len(e)]
                break
    w = w[:STEM]
    return SYNONYMS.get(w, w)


def note_words(text: Optional[str]) -> tuple[str, ...]:
    """The words of a note (or a stop name), in text order, no repeats."""
    out: list[str] = []
    for tok in _TOKEN.findall(_fold(text or "")):
        if _HAS_LETTER.search(tok) and _HAS_DIGIT.search(tok):
            continue                                    # a product or part code, not the problem
        if tok.isdigit():
            w = str(int(tok))
        else:
            if len(tok) < 3 or tok in STOP_WORDS:
                continue
            w = stem(tok)
        if w not in out:
            out.append(w)
    return tuple(out)


def describe(s: LogStop) -> tuple[str, tuple[str, ...]]:
    """(basis, words): the note when there is one, else the stop name."""
    return ("note", note_words(s.note)) if s.has_note else ("stop_name", note_words(s.stop))


def _as_grouped(words: Sequence[str], location: str) -> tuple[str, ...]:
    """Words as rules.repeat_faults sees them (its stop words and the location's own name dropped)."""
    return rf.description_words(" ".join(words), machine=location)


# ---- grouping ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Order:
    id: str
    machine: str
    description: str
    opened_at: datetime


@dataclass(frozen=True)
class Group:
    key: str
    location: str
    label: str
    words: tuple[str, ...]
    basis: str                  # "note" | "stop_name" | "mixed"
    stops: tuple[LogStop, ...]  # in time order

    @property
    def minutes(self) -> float:
        return sum(s.minutes for s in self.stops)

    @property
    def main_category(self) -> str:
        acc: dict[str, float] = defaultdict(float)
        for s in self.stops:
            acc[s.stop] += s.minutes
        return sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def group_stops(stops: Iterable[LogStop]) -> list[Group]:
    """Every group of unplanned stops (single stops included), largest minutes first."""
    un = _unplanned(stops)
    by_ref = {s.ref: s for s in un}
    if len(by_ref) != len(un):
        raise ValueError("stop refs must be unique")
    basis = {}
    orders = []
    for s in un:
        b, words = describe(s)
        basis[s.ref] = b
        orders.append(_Order(s.ref, s.location, " ".join(words), s.start))
    out: list[Group] = []
    seen: Counter[str] = Counter()
    for g in rf.group_orders(orders):
        members = tuple(_order(by_ref[i] for i in g.order_ids))
        bases = {basis[s.ref] for s in members}
        label = g.label if g.label != "no description" else (members[0].stop or "no description").lower()
        key = f"{g.machine} · {label}"
        seen[key] += 1
        if seen[key] > 1:
            key = f"{key} ({seen[key]})"
        out.append(Group(key, g.machine, label, tuple(g.words), bases.pop() if len(bases) == 1 else "mixed",
                         members))
    out.sort(key=lambda g: (-g.minutes, g.key))
    return out


def repeat_minutes(stops: Sequence[LogStop]) -> tuple[int, float]:
    """(repeat stops, their minutes): a stop at most REPEAT_DAYS after the one before it in the same set."""
    n, m, prev = 0, 0.0, None
    for s in _order(stops):
        if prev is not None and s.start - prev <= timedelta(days=REPEAT_DAYS):
            n += 1
            m += s.minutes
        prev = s.start
    return n, m


def _per_day(minutes: float, days: int) -> float:
    return round(minutes / days, 2) if days else 0.0


# ---- the plan ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Problem:
    rank: int
    key: str
    location: str
    label: str
    words: tuple[str, ...]
    basis: str
    stops: int
    minutes: float
    minutes_per_day: float
    repeat_stops: int
    recoverable_per_day: float
    main_category: str
    categories: tuple[tuple[str, int], ...]        # (stop name, stops), most first
    notes: tuple[tuple[str, int], ...]             # the most written notes, as written
    first: str
    last: str
    evidence: tuple[str, ...]                      # every stop's ref, in time order
    pareto_rank: Optional[int]                     # (location, main category) in rules.kpi.pareto
    suggestion: Optional[str]                      # rules.suggestions card on that category at the end of the log


@dataclass(frozen=True)
class Plan:
    items: tuple[Problem, ...]
    problems_found: int                            # groups with at least MIN_STOPS stops
    groups: tuple[Group, ...]                      # every group, for scoring
    working_days: int
    top_losses: tuple[dict, ...]                   # rules.kpi.pareto + rules.today.top_losses, by (location, stop)
    suggestions: tuple[dict, ...]                  # rules.suggestions repeat-stop cards at the end of the log
    rules: dict = field(default_factory=dict)
    method_version: str = METHOD_VERSION


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _kpi_stops(stops: Sequence[LogStop]) -> list[Stop]:
    return [Stop(line_id="line", machine_id=s.location, start=_utc(s.start),
                 end=_utc(s.start) + timedelta(minutes=s.minutes), planned=s.planned, reason_code=s.stop,
                 reason_text=None, ref=s.ref) for s in stops]


def build_plan(stops: Iterable[LogStop], *, working_days: int, limit: int = PLAN_SIZE) -> Plan:
    if working_days <= 0:
        raise ValueError("working_days must be positive")
    all_stops = _order(stops)
    groups = group_stops(all_stops)
    kstops = _kpi_stops(all_stops)

    rows = pareto(kstops, "machine_reason")
    rank_of = {r.key: i for i, r in enumerate(rows, start=1)}
    losses = top_losses([{"key": r.key, "label": r.label, "minutes": float(r.minutes), "stops": r.events}
                         for r in rows], cost_per_hour=0.0, limit=TOP_LOSSES)
    loss_rows = tuple({"rank": i, "location": x["key"].split("|", 1)[0], "stop": x["key"].split("|", 1)[1],
                       "stops": x["stops"], "minutes": round(x["minutes"], 1),
                       "minutes_per_day": _per_day(x["minutes"], working_days)}
                      for i, x in enumerate(losses, start=1))

    as_of = max((_utc(s.start) for s in all_stops), default=datetime(1970, 1, 1, tzinfo=timezone.utc))
    as_of = as_of.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    names = {s.location: s.location for s in all_stops}
    cards = repeat_stop_suggestions("line", kstops, names, as_of=as_of)
    card_of = {d.dedupe_key.removeprefix("repeat_stop:").upper(): d.title for d in cards}
    card_rows = tuple({"title": d.title, "why": d.why, "stops_cited": len(d.citations)} for d in cards)

    problems = []
    for g in groups:
        if len(g.stops) < MIN_STOPS:
            continue
        n_rep, m_rep = repeat_minutes(g.stops)
        cats = Counter(s.stop for s in g.stops)
        notes = Counter(" ".join(s.note.split()) for s in g.stops if s.has_note)
        main = g.main_category
        problems.append(dict(
            key=g.key, location=g.location, label=g.label, words=g.words, basis=g.basis, stops=len(g.stops),
            minutes=round(g.minutes, 1), minutes_per_day=_per_day(g.minutes, working_days), repeat_stops=n_rep,
            recoverable_per_day=_per_day(m_rep, working_days), main_category=main,
            categories=tuple(sorted(cats.items(), key=lambda kv: (-kv[1], kv[0]))),
            notes=tuple(sorted(notes.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_NOTES_SHOWN]),
            first=g.stops[0].start.date().isoformat(), last=g.stops[-1].start.date().isoformat(),
            evidence=tuple(s.ref for s in g.stops), pareto_rank=rank_of.get(f"{g.location}|{main}"),
            suggestion=card_of.get(f"{g.location}:{main}".upper())))
    problems.sort(key=lambda p: (-p["recoverable_per_day"], -p["minutes_per_day"], p["location"], p["label"]))
    items = tuple(Problem(rank=i, **p) for i, p in enumerate(problems[:limit], start=1))
    return Plan(items=items, problems_found=len(problems), groups=tuple(groups), working_days=working_days,
                top_losses=loss_rows, suggestions=card_rows,
                rules={"grouping": GROUPING_RULE, "recoverable": RECOVERABLE_RULE,
                       "rank": "Recoverable minutes per day, then minutes per day, then location and label.",
                       "per_day": "Minutes / working days of the log (one shift a day)."})


# ---- traps --------------------------------------------------------------------------------------------------------

def _note_rate(stops: Sequence[LogStop]) -> Optional[float]:
    return round(sum(s.has_note for s in stops) / len(stops), 3) if stops else None


@dataclass(frozen=True)
class Thinned:
    location: str
    stop: str
    before_stops: int
    before_note_rate: float
    after_stops: int
    after_note_rate: float


@dataclass(frozen=True)
class Relabel:
    location: str
    after_stop: str                                # a stop name new at this location
    after_stops: int
    after_minutes: float
    before_problems: tuple[str, ...]               # keys of the before groups whose words it shares
    before_logged_as: tuple[tuple[str, int], ...]  # their stop names before, with counts
    before_stops: int
    before_minutes: float


@dataclass(frozen=True)
class Traps:
    note_rate_before: Optional[float]
    note_rate_after: Optional[float]
    thinned: tuple[Thinned, ...]
    relabels: tuple[Relabel, ...]


def thinned_categories(before: Iterable[LogStop], after: Iterable[LogStop]) -> tuple[Thinned, ...]:
    b, a = defaultdict(list), defaultdict(list)
    for s in _unplanned(before):
        b[(s.location, s.stop)].append(s)
    for s in _unplanned(after):
        a[(s.location, s.stop)].append(s)
    out = []
    for k in sorted(set(b) & set(a)):
        rb, ra = _note_rate(b[k]), _note_rate(a[k])
        if len(b[k]) >= MIN_STOPS and rb is not None and ra is not None and rb >= NOTE_RATE_MIN \
                and ra < rb * NOTE_DROP:
            out.append(Thinned(k[0], k[1], len(b[k]), rb, len(a[k]), ra))
    return tuple(out)


def _assign(after: Sequence[LogStop], groups: Sequence[Group], before_names: dict[str, set[str]]
            ) -> dict[str, tuple[str, str]]:
    """after ref -> (group key, how: 'note' | 'stop_name' | 'relabel')."""
    by_loc: dict[str, list[Group]] = defaultdict(list)
    for g in groups:
        by_loc[g.location].append(g)
    out = {}
    for s in after:
        basis, words = describe(s)
        words = _as_grouped(words, s.location)
        new_name = s.stop not in before_names.get(s.location, set())
        name_words = _as_grouped(note_words(s.stop), s.location)
        best: Optional[tuple[float, int, str, str]] = None
        for i, g in enumerate(by_loc.get(s.location, ())):
            score, how = rf.jaccard(words, g.words) if words or g.words else 0.0, basis
            if new_name:
                r = rf.jaccard(name_words, g.words) if name_words or g.words else 0.0
                if r >= score and r >= rf.SIMILARITY:     # a new name that says the problem: a relabel
                    score, how = r, "relabel"
            if score >= rf.SIMILARITY and (best is None or (score, -i) > (best[0], best[1])):
                best = (score, -i, g.key, how)
        if best:
            out[s.ref] = (best[2], best[3])
    return out


def traps(before: Iterable[LogStop], after: Iterable[LogStop], *, groups: Optional[Sequence[Group]] = None) -> Traps:
    b, a = _unplanned(before), _unplanned(after)
    gs = list(groups) if groups is not None else group_stops(b)
    names: dict[str, set[str]] = defaultdict(set)
    for s in b:
        names[s.location].add(s.stop)
    by_key = {g.key: g for g in gs}
    assigned = _assign(a, gs, names)
    rel: dict[tuple[str, str], list[LogStop]] = defaultdict(list)
    for s in a:
        if s.stop not in names.get(s.location, set()):
            rel[(s.location, s.stop)].append(s)
    relabels = []
    for (loc, name), ss in sorted(rel.items()):
        keys = sorted({assigned[s.ref][0] for s in ss if s.ref in assigned and assigned[s.ref][1] == "relabel"})
        if not keys:
            continue
        was = [x for k in keys for x in by_key[k].stops]
        relabels.append(Relabel(loc, name, len(ss), round(sum(s.minutes for s in ss), 1), tuple(keys),
                                tuple(sorted(Counter(x.stop for x in was).items(), key=lambda kv: (-kv[1], kv[0]))),
                                len(was), round(sum(x.minutes for x in was), 1)))
    return Traps(_note_rate(b), _note_rate(a), thinned_categories(b, a), tuple(relabels))


# ---- scoring a plan against what happened ------------------------------------------------------------------------

@dataclass(frozen=True)
class Score:
    rank: int
    key: str
    measured_by: str                               # "notes" | "stop category"
    why: str
    before_stops: int
    before_per_day: float
    after_stops: int
    after_per_day: float
    change_per_day: float
    change_pct: Optional[float]
    estimate_per_day: float                        # the recoverable rule on the measured before set
    recovered_per_day: float                       # before - after
    verdict: str
    relabelled_after_stops: int                    # matched only through a stop name that is new after
    naive_after_per_day: float                     # same stop name, matching notes only: what a naive read sees
    compared_with: tuple[str, ...]                 # other plan items measured on the same stop category
    after_evidence: tuple[str, ...]


def verdict(before: float, after: float, estimate: float) -> str:
    drop = before - after
    if before <= 0 or drop < STILL_OPEN_SHARE * before:
        return "still open"
    if abs(drop - estimate) <= max(CLOSE_FLOOR, CLOSE_SHARE * estimate):
        return "close"
    return "overestimated" if drop < estimate else "underestimated"


def score(plan: Plan, before: Iterable[LogStop], after: Iterable[LogStop], *, after_days: int,
          found: Optional[Traps] = None) -> tuple[Score, ...]:
    if after_days <= 0:
        raise ValueError("after_days must be positive")
    b, a = _unplanned(before), _unplanned(after)
    days = plan.working_days
    names: dict[str, set[str]] = defaultdict(set)
    for s in b:
        names[s.location].add(s.stop)
    assigned = _assign(a, plan.groups, names)
    t = found or traps(b, a, groups=plan.groups)
    thin = {(x.location, x.stop): x for x in t.thinned}
    by_key = {g.key: g for g in plan.groups}
    cat_items: dict[tuple[str, str], list[str]] = defaultdict(list)
    for p in plan.items:
        if (p.location, p.main_category) in thin:
            cat_items[(p.location, p.main_category)].append(p.key)
    out = []
    for p in plan.items:
        g = by_key[p.key]
        mine = [s for s in a if assigned.get(s.ref, ("",))[0] == p.key]
        relabelled = sum(1 for s in mine if assigned[s.ref][1] == "relabel")
        naive = [s for s in mine if s.stop == p.main_category and assigned[s.ref][1] == "note"]
        cat = (p.location, p.main_category)
        if cat in thin:
            x = thin[cat]
            bset = {s.ref: s for s in b if (s.location, s.stop) == cat}
            bset.update({s.ref: s for s in g.stops})
            aset = {s.ref: s for s in a if (s.location, s.stop) == cat}
            aset.update({s.ref: s for s in mine})
            bs, as_ = _order(bset.values()), _order(aset.values())
            measured = "stop category"
            why = (f"Notes on {x.location} · {x.stop} fell from {x.before_note_rate:.0%} of stops to "
                   f"{x.after_note_rate:.0%}: compared by stop category, not by notes.")
            others = tuple(k for k in cat_items[cat] if k != p.key)
        else:
            bs, as_ = list(g.stops), _order(mine)
            measured = "notes"
            why = "Same problem by its notes at the same location" + (
                f"; {relabelled} after stops matched through a new stop name (relabel)." if relabelled else ".")
            others = ()
        bpd = _per_day(sum(s.minutes for s in bs), days)
        apd = _per_day(sum(s.minutes for s in as_), after_days)
        est = _per_day(repeat_minutes(bs)[1], days)
        out.append(Score(
            rank=p.rank, key=p.key, measured_by=measured, why=why, before_stops=len(bs), before_per_day=bpd,
            after_stops=len(as_), after_per_day=apd, change_per_day=round(apd - bpd, 2),
            change_pct=round((apd - bpd) / bpd * 100, 0) if bpd else None, estimate_per_day=est,
            recovered_per_day=round(bpd - apd, 2), verdict=verdict(bpd, apd, est),
            relabelled_after_stops=relabelled,
            naive_after_per_day=_per_day(sum(s.minutes for s in naive), after_days),
            compared_with=others, after_evidence=tuple(s.ref for s in as_)))
    return tuple(out)


__all__ = [
    "CLOSE_FLOOR", "CLOSE_SHARE", "ENDINGS", "GREEK_TO_LATIN", "GROUPING_RULE", "METHOD_VERSION", "MIN_STOPS",
    "NOTE_DROP", "NOTE_RATE_MIN", "PLAN_SIZE", "RECOVERABLE_RULE", "STEM", "STILL_OPEN_SHARE", "STOP_WORDS",
    "SYNONYMS", "VERDICT_RULE", "Group", "LogStop", "Plan", "Problem", "Relabel", "Score", "Thinned", "Traps",
    "build_plan", "describe", "group_stops", "note_words", "repeat_minutes", "score", "stem", "thinned_categories",
    "traps", "verdict",
]
