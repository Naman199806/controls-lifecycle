"""Search by words, and by meaning when a provider is there (brief 355). Deterministic apart from the vectors.

By words: accents and capitals are dropped, English and Spanish endings are trimmed, and ``plant_words`` joins words
that mean the same. A text answers only when it covers enough of the question, weighing rare words more; a word the
files never use counts against the match, so one shared word is not an answer.

Fault codes and catalog numbers match exactly and come first. A text that carries a different code of the same
family is never offered for a code that was asked.
"""
from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable, Mapping, Optional, Sequence

from parser.documents.fault_codes import normalize_fault_code

from ai.features.troubleshoot import safety
from ai.features.troubleshoot.plant_words import GROUPS

log = logging.getLogger("ai.troubleshoot.search")

MIN_COVERAGE = 0.3        # with two or more matching words
MIN_COVERAGE_ONE = 0.75   # with only one: it has to be nearly the whole question
MAX_RESULTS = 3
PASSAGE_STEP = 3          # one embedded passage per three lines, each with its neighbours

_STOP = frozenset("""
a about after all also an and any are as at back be been before being both but by can cannot come comes could did do
does doing don during each every for from gets get give go goes going got had has have how i if in into is it its
just keep keeps kept like make makes me more most my need needs no not nothing now of off often on once one only or
other our out over please put so some still than that the their them then there these they thing this those through
to too under until up use very was we were what when where which while who why will with won would you your
badly loudly properly really much many time times
again always anything bit cant coming comming could didnt doesnt dont everything going isnt kinda lot never new
plenty said say says sometimes something theres today way well wont down
machine machines stop stops stopped stopping show shows showing error errors fault faults alarm alarms code codes
problem problems issue line

a al algo alguien antes aqui asi aun cada como con contra cual cuando cuanto de del demasiado desde donde dos durante
e el ella ellas ellos en entre era es esa ese eso esta este esto estan estar estoy fue ha hace hacen hacemos hago
han hasta hay la las le les lo los mas me mi mis mucho muy nada ni no nos o otra otro para pero poco por porque
pone ponen puede que queda quedan quedar quien sale salen se ser si sin sobre son su sus tambien tan te tiene
tienen todo todos tu un una unas uno unos usa y ya yo
maquina maquinas falla fallas fallo alarma codigo problema linea detiene para parar parado
abajo ahora bien cosa hacer hoy mal otros otras puedo revisar reviso siempre sigue siguen sube subo unos vez veces
viene vienen chorro poquito
""".split())

_UNIT = re.compile(r"^\d+(?:\.\d+)?(?:v|vac|vdc|a|ma|mm|cm|m|bar|psi|hz|kw|w|ms|s|sec|h|hr|c|f|nm|kg|g|l|rpm)$")
_TOKEN = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)*")
_AFTER_WORD = re.compile(r"\b(?:code|error|alarm|fault|codigo|alarma|falla|fallo)\s*#?\s*(\d{1,6})\b")
_SPLIT_CODE = re.compile(r"\b([A-Z]{1,2}|ERR|ALM)[ ](\d{2,6})\b")


def fold(text: str) -> str:
    """Lower case without accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))


def stem(word: str) -> str:
    """A light trim for English and Spanish. It only has to treat both sides alike, not be a dictionary."""
    w = word
    if len(w) > 5 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    for end, keep in (("page", 4), ("ando", 4), ("iendo", 4), ("ing", 3), ("ado", 3), ("ido", 3), ("ed", 3)):
        if w.endswith(end) and len(w) - len(end) >= keep:
            w = w[:-len(end)]
            if len(w) > 2 and w[-1] == w[-2] and w[-1] not in "lsaeiou":
                w = w[:-1]
            break
    return w[:-1] if len(w) > 3 and w[-1] in "aeo" else w


def _lexicon() -> tuple[dict[str, str], dict[str, str], list[tuple[str, str]]]:
    exact: dict[str, str] = {}
    stems: dict[str, set[str]] = {}
    phrases: list[tuple[str, str]] = []
    for name, words in GROUPS.items():
        for raw in words:
            w = fold(raw)
            if " " in w:
                phrases.append((w, name))
                continue
            exact[w] = name
            stems.setdefault(stem(w), set()).add(name)
    # a stem two groups share (tapa / tapada) decides nothing: only the words as written count there
    return exact, {s: next(iter(g)) for s, g in stems.items() if len(g) == 1}, sorted(phrases, key=lambda p: -len(p[0]))


def _slips(a: str, b: str) -> bool:
    """One typing slip that cannot turn one real word into an unrelated one: two letters swapped, or a doubled
    letter typed once or a letter typed twice."""
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]
    short, long = sorted((a, b), key=len)
    return len(long) == len(short) + 1 and any(
        long[:i] + long[i + 1:] == short and long[i] in (long[i - 1:i], long[i + 1:i + 2]) for i in range(len(long)))


_EXACT, _STEMS, _PHRASES = _lexicon()
_PHRASE_RE = [(re.compile(rf"\b{re.escape(p)}(?:e?s)?\b"), name) for p, name in _PHRASES]


def _is_code(token: str) -> bool:
    return (any(c.isdigit() for c in token) and any(c.isalpha() for c in token) and not _UNIT.match(token))


@dataclass(frozen=True)
class Words:
    concepts: frozenset[str]
    codes: frozenset[str]          # normalized (E-101 == e101)


@lru_cache(maxsize=50000)
def _concept(w: str, typed: bool) -> Optional[str]:
    """What one word stands for. ``typed``: a person wrote it just now, so a typing slip is forgiven."""
    for form in (w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith("es") else w):
        if form in _EXACT:
            return _EXACT[form]
    if w.isdigit():
        return w if len(w) >= 2 else None
    if len(w) < 3 or w in _STOP:
        return None
    s = stem(w)
    if s in _STOP:
        return None
    if s in _STEMS:
        return _STEMS[s]
    for form in (w, w[:-1] if w.endswith("s") else w):
        if typed and len(form) >= 5:
            for known, name in _EXACT.items():
                if known[0] == form[0] and _slips(form, known):
                    return name
    return s


def words(text: str, typed: bool = True) -> Words:
    folded = fold(text)
    codes = {normalize_fault_code(m.group(1) + m.group(2)) for m in _SPLIT_CODE.finditer(text or "")}
    codes |= {normalize_fault_code(m.group(1)) for m in _AFTER_WORD.finditer(folded)}
    for m in _SPLIT_CODE.finditer(text or ""):
        folded = folded.replace(fold(m.group(0)), " ")
    found: set[str] = set()
    for pattern, name in _PHRASE_RE:
        folded, n = pattern.subn(" ", folded)
        if n:
            found.add(name)
    for token in _TOKEN.findall(folded):
        if _is_code(token):
            codes.add(normalize_fault_code(token))
            continue
        for w in re.split(r"[-./]", token):
            concept = _concept(w, typed)
            if concept:
                found.add(concept)
    return Words(frozenset(found), frozenset(c for c in codes if c))


def concepts(text: str) -> frozenset[str]:
    return words(text).concepts


def _family(code: str) -> str:
    return re.match(r"[A-Z]*", code).group(0)


@dataclass(frozen=True)
class Match:
    code: bool            # carries a code that was asked
    weight: float         # summed rarity of the matched words
    coverage: float       # share of the question's weight that matched
    count: int

    @property
    def strong(self) -> bool:
        if self.code:
            return True
        if self.count >= 2:
            return self.coverage >= MIN_COVERAGE
        return self.count == 1 and self.coverage >= MIN_COVERAGE_ONE

    @property
    def order(self) -> tuple[bool, float, float]:
        return (self.code, self.weight, self.coverage)


def _union(many: Iterable[Words]) -> Words:
    many = list(many)
    return Words(frozenset().union(*(w.concepts for w in many)), frozenset().union(*(w.codes for w in many)))


class Index:
    """One context's files read once: each manual line, where every word and code stands, and how rare each word is."""

    def __init__(self, ctx: Any):
        self.lines = [[words(ln, False) for ln in p.lines] for p in ctx.manual_pages]
        self.postings: dict[str, list[tuple[int, int]]] = {}
        self.at: dict[tuple[str, int, int], tuple[int, int]] = {}
        for order, (p, lines) in enumerate(zip(ctx.manual_pages, self.lines)):
            for i, w in enumerate(lines):
                self.at[(p.document_id, p.page, i)] = (order, i)
                for key in w.concepts | w.codes:
                    self.postings.setdefault(key, []).append((order, i))
        self.sources = [words(f"{x.title} {x.text or ''}", False) for x in ctx.line_sources]
        self.orders = [words(" ".join(x for x in (w.description, w.failure_code, w.part_ref) if x), False)
                       for w in ctx.work_orders]
        units = [self.window(order, i) for order, lines in enumerate(self.lines)
                 for i in range(0, len(lines), PASSAGE_STEP)] + self.sources + self.orders
        self.count = len(units)
        self.seen: Counter[str] = Counter()
        for unit in units:
            self.seen.update(unit.concepts)

    def window(self, order: int, i: int) -> Words:
        return _union(self.lines[order][max(0, i - 1):i + 2])


def index_of(ctx: Any) -> Index:
    if ctx.index is None:
        ctx.index = Index(ctx)
    return ctx.index


class Query:
    """One question against one set of files."""

    def __init__(self, question: str, index: Index):
        self.words = words(question)
        self.weight = {c: math.log(1 + (index.count + 1) / (index.seen[c] + 1)) for c in self.words.concepts}
        self.total = sum(self.weight.values())

    @property
    def empty(self) -> bool:
        return not (self.words.concepts or self.words.codes)

    def near_code(self, have: Words) -> bool:
        """It carries a sibling of an asked code and not the code itself."""
        if not self.words.codes or have.codes & self.words.codes:
            return False
        families = {_family(c) for c in self.words.codes}
        return any(_family(c) in families for c in have.codes)

    def match(self, have: Words, own: Optional[Words] = None) -> Match:
        """``own``: where an asked code has to stand (a passage's own line), else anywhere in ``have``."""
        hit = bool(self.words.codes & (own or have).codes)
        got = self.words.concepts & have.concepts
        weight = sum(self.weight[c] for c in got)
        return Match(hit, weight, weight / self.total if self.total else 0.0, len(got))


# ---- passages ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Passage:
    document_id: str
    page: int
    line: int              # index of the centre line on its page, from 0
    text: str

    @property
    def key(self) -> tuple[str, int, int]:
        return (self.document_id, self.page, self.line)


def window(lines: Sequence[str], i: int) -> str:
    return "\n".join(ln.strip() for ln in lines[max(0, i - 1):i + 2] if ln.strip())


def passages(pages: Iterable[Any], document_id: Optional[str] = None) -> list[Passage]:
    """What is embedded when a manual is read: every third line with the line on each side."""
    out = []
    for p in pages:
        for start in range(0, len(p.lines), PASSAGE_STEP):
            i = min(start + 1, len(p.lines) - 1)
            text = window(p.lines, i)
            if text:
                number = p.page if hasattr(p, "page") else p.number
                out.append(Passage(document_id or str(p.document_id), int(number), i, text))
    return out


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


def _meaning(ctx: Any, question: str) -> Mapping[tuple[str, int, int], float]:
    if ctx.meaning is None:
        return {}
    try:
        return ctx.meaning(question)
    except Exception as exc:  # noqa: BLE001 - AI off or a provider outage leaves the word search
        log.warning("meaning_search_failed", extra={"error_class": type(exc).__name__})
        return {}


@dataclass(frozen=True)
class Hit:
    page: Any              # the ManualPage
    line: int
    score: float


def manual_hits(ctx: Any, question: str, limit: int) -> list[Hit]:
    """Best places in the manuals: exact codes first, then words and meaning fused by rank."""
    index = index_of(ctx)
    q = Query(question, index)
    if q.empty:
        return []
    near = {index.at[k]: s for k, s in _meaning(ctx, question).items() if s >= ctx.min_similarity and k in index.at}
    candidates = set(near)
    for key in q.words.concepts | q.words.codes:
        candidates.update(index.postings.get(key, ()))
    by_words: list[tuple[tuple, int, Any, int, Match]] = []
    by_meaning: list[tuple[float, int, Any, int]] = []
    for order, i in sorted(candidates):
        p, here = ctx.manual_pages[order], index.lines[order][i]
        around = index.window(order, i)
        if q.near_code(around):
            continue
        m = q.match(around, here)
        if m.strong:
            # the line with more of the match itself wins over a neighbour that only borrows it
            own = sum(q.weight[c] for c in q.words.concepts & here.concepts)
            by_words.append(((not m.code, -m.weight, -own), order, p, i, m))
        if (order, i) in near:
            by_meaning.append((-near[(order, i)], order, p, i))
    by_words.sort(key=lambda h: (h[0], h[1], h[3]))
    by_meaning.sort(key=lambda h: (h[0], h[1], h[3]))

    found: dict[tuple[str, int, int], list[Any]] = {}       # block -> [code, fused score, page, line]
    for ranked, is_words in ((by_words, True), (by_meaning, False)):
        counted: set[tuple[str, int, int]] = set()
        for rank, h in enumerate(ranked):
            p, i = h[2], h[3]
            block = (p.document_id, p.page, i // PASSAGE_STEP)
            if block in counted:
                continue
            counted.add(block)
            row = found.setdefault(block, [False, 0.0, p, i])
            row[1] += 1.0 / (60 + rank)
            row[0] = row[0] or (is_words and h[4].code)
    out: list[Hit] = []
    for code, score, p, i in sorted(found.values(), key=lambda r: (not r[0], -r[1])):
        # windows of neighbouring blocks can show the same lines twice
        if not any(h.page is p and abs(h.line - i) < 2 for h in out):
            out.append(Hit(p, i, round(score, 4)))
        if len(out) >= limit:
            break
    return out


# ---- what a person sees without a model ---------------------------------------------------

@dataclass(frozen=True)
class Found:
    """One place the answer may be, with the page and the exact words."""
    source_id: str
    kind: str              # manual | line_main | draft
    label: str
    quote: str
    document_id: Optional[str] = None
    page: Optional[int] = None


def find(ctx: Any, question: str) -> list[Found]:
    """Line main (and the asker's drafts) first, then the manuals. A passage that advises a bypass, a controller
    write or a compatibility verdict is not offered. Past work orders are the answer's "last time" list."""
    from ai.features.troubleshoot import tools

    out: list[Found] = []
    for s in tools.matching_line_sources(ctx, question)[:MAX_RESULTS]:
        text = (s.text or s.title)[:tools.MAX_PASSAGE_CHARS]
        c = tools.line_source_citation(s)
        out.append(Found(c.id, c.kind, c.label, text))
    for h in manual_hits(ctx, question, MAX_RESULTS):
        c = tools.manual_citation(h.page)
        out.append(Found(c.id, c.kind, c.label, window(h.page.lines, h.line)[:tools.MAX_PASSAGE_CHARS],
                         c.document_id, c.page))
    return [f for f in out if not safety.unsafe_step(f.quote)]


_SAFETY_ORDER = ("loto", "high_voltage", "stored_energy", "guards", "read_only")


def attach(ctx: Any, answer: Any) -> list[Found]:
    """What the files hold for this question, for the screen: found with or without a model. When there is something,
    the answer no longer says the files do not cover it, and a hands-on passage brings its safety lines."""
    question = " ".join(x for x in (answer.question, answer.fault_code) if x)
    if answer.refused or not question:
        return []
    got = find(ctx, question)
    if not got:
        return []
    answer.not_covered = answer.not_covered_translated = None
    lines = {s.key: s for s in answer.safety}
    for s in safety.safety_lines(hands_on=any(safety.is_hands_on(f.quote) for f in got),
                                 texts=[question, *(f.quote for f in got)]):
        lines.setdefault(s.key, s)
    answer.safety = sorted(lines.values(), key=lambda s: _SAFETY_ORDER.index(s.key))
    return got


__all__ = ["Found", "Index", "Match", "Passage", "Query", "Words", "attach", "concepts", "cosine", "find", "fold", "index_of",
           "manual_hits", "passages", "stem", "window", "words"]
