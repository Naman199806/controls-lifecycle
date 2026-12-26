"""Search by words, and by meaning when a provider is there (brief 355). Deterministic apart from the vectors.

By words: accents and capitals are dropped, English and Spanish endings are trimmed, and ``plant_words`` joins words
that mean the same. A text answers only when it covers enough of the question, weighing rare words more; a word the
files never use counts against the match, so one shared word is not an answer.

Fault codes and catalog numbers match exactly and come first. A text that carries a different code of the same
family is never offered for a code that was asked.

A manual's words are worked out once, when it is read, and stored (``encode_pages``; brief 356). A weak match is
never an answer; ``attach_might_be`` offers its page apart, as "might be this page".
"""
from __future__ import annotations

import hashlib
import inspect
import json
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
MIN_MIGHT_COVERAGE = 0.15 # below this a shared word says nothing about the page
MAX_MIGHT = 2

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


def words_version() -> str:
    """Changes whenever the rules that turn a line into words change, so stored words are worked out again."""
    rules = [inspect.getsource(f) for f in (fold, stem, _lexicon, _slips, _is_code, _concept, words, normalize_fault_code,
                                            PageWords, encode_page)]
    data = [rules, {k: list(v) for k, v in GROUPS.items()}, sorted(_STOP),
            [p.pattern for p in (_UNIT, _TOKEN, _AFTER_WORD, _SPLIT_CODE)], PASSAGE_STEP]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


# ---- one page's words, worked out once ---------------------------------------------------

class PageWords:
    """What the search knows about one page's lines, as it is stored. Only a question's own words are looked up, so
    a big manual is never unpacked line by line."""

    def __init__(self, data: Mapping[str, Any]):
        self._concepts, self._codes = data["w"], data["k"]     # per line, separated by spaces
        self.df: Mapping[str, int] = data["df"]                # in how many of the page's passages a word stands
        self.keys = frozenset(data["keys"])

    def __len__(self) -> int:
        return len(self._concepts)

    def places(self, key: str, codes: bool = False) -> list[int]:
        """The lines that hold ``key``, as a word or (``codes``) as a fault code or catalog number."""
        if key not in self.keys:
            return []
        return [i for i, line in enumerate(self._codes if codes else self._concepts)
                if key in line and key in line.split()]

    def codes_at(self, i: int) -> list[str]:
        return self._codes[i].split() if 0 <= i < len(self) else []


def _clean(line: str) -> str:
    """Postgres keeps no NUL and no half of a character pair."""
    return line.replace("\x00", " ").encode("utf-8", "replace").decode("utf-8")


def encode_page(lines: Sequence[str]) -> dict[str, Any]:
    found = [words(ln, False) for ln in lines]
    df: Counter[str] = Counter()
    for i in range(0, len(found), PASSAGE_STEP):
        df.update(_union(found[max(0, i - 1):i + 2]).concepts)
    return {"w": [" ".join(sorted(w.concepts)) for w in found], "k": [" ".join(sorted(w.codes)) for w in found],
            "df": dict(df), "keys": sorted(set().union(*(w.concepts | w.codes for w in found)))}


def encode_pages(pages: Iterable[Any]) -> list[dict[str, Any]]:
    """What is stored for one manual: each page's lines and their words. JSON-serializable."""
    out = []
    for p in pages:
        lines = [_clean(ln) for ln in p.lines]
        out.append({"n": int(p.number), "lines": lines, **encode_page(lines)})
    return out


@dataclass(frozen=True)
class StoredPage:
    number: int
    lines: tuple[str, ...]
    words: PageWords


def decode_pages(data: Iterable[Mapping[str, Any]]) -> list[StoredPage]:
    return [StoredPage(int(d["n"]), tuple(d["lines"]), PageWords(d)) for d in data]


WORDS_VERSION = words_version()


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
    """One context's files read once: each page's words, and how rare each word is. A manual page brings its stored
    words; one without them (read before brief 356, not yet worked through) is worked out here."""

    def __init__(self, ctx: Any):
        self.lines = [p.words if p.words is not None else PageWords(encode_page(p.lines)) for p in ctx.manual_pages]
        self.sources = [words(f"{x.title} {x.text or ''}", False) for x in ctx.line_sources]
        self.orders = [words(" ".join(x for x in (w.description, w.failure_code, w.part_ref) if x), False)
                       for w in ctx.work_orders]
        extra = self.sources + self.orders
        self.count = sum(-(-len(p) // PASSAGE_STEP) for p in self.lines) + len(extra)
        self.seen: Counter[str] = Counter()
        for page in self.lines:
            self.seen.update(page.df)
        for unit in extra:
            self.seen.update(unit.concepts)
        self.ranked: dict[str, tuple] = {}     # question -> what ``_rank`` found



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


def _rank(ctx: Any, question: str) -> tuple[list, list, list]:
    """(lines that answer by words, lines near by meaning, lines that only might be it), each best first."""
    index = index_of(ctx)
    if question in index.ranked:
        return index.ranked[question]
    q = Query(question, index)
    by_words: list[tuple[tuple, int, Any, int, Match]] = []
    by_meaning: list[tuple[float, int, Any, int]] = []
    weak: list[tuple[tuple, int, Any, int]] = []
    if not q.empty:
        near: dict[tuple[int, int], float] = {}
        meant = {k: s for k, s in _meaning(ctx, question).items() if s >= ctx.min_similarity}
        if meant:
            orders = {(p.document_id, p.page): n for n, p in enumerate(ctx.manual_pages)}
            for (doc, page, i), s in meant.items():
                n = orders.get((doc, page))
                if n is not None and 0 <= i < len(index.lines[n]):
                    near[(n, i)] = s
        # per line, only the question's own words and codes, one bit each: a big manual is never unpacked to be ranked
        concepts, codes = sorted(q.words.concepts), sorted(q.words.codes)
        masks = [[0] * (len(page) + 2) for page in index.lines]      # an empty line either side of every page
        hit: list[set[int]] = [set() for _ in index.lines]
        for bit, (key, is_code) in enumerate([(c, False) for c in concepts] + [(c, True) for c in codes]):
            for n, page in enumerate(index.lines):
                for i in page.places(key, codes=is_code):
                    masks[n][i + 1] |= 1 << bit
                    hit[n].add(i)
        for n, i in near:
            hit[n].add(i)
        scored: dict[tuple[int, int], tuple[Match, float]] = {}
        for order, lines in enumerate(hit):
            p, page, mask = ctx.manual_pages[order], index.lines[order], masks[order]
            for i in sorted(lines):
                if codes and q.near_code(Words(frozenset(), frozenset(
                        c for n in (i - 1, i, i + 1) for c in page.codes_at(n)))):
                    continue
                key = (mask[i] | mask[i + 1] | mask[i + 2], mask[i + 1])
                got = scored.get(key)
                if got is None:      # few different mixes of a question's words exist, however long the manual
                    around = frozenset(c for b, c in enumerate(concepts) if key[0] >> b & 1)
                    here = Words(frozenset(c for b, c in enumerate(concepts) if key[1] >> b & 1),
                                 frozenset(c for b, c in enumerate(codes, len(concepts)) if key[1] >> b & 1))
                    m = q.match(Words(around, frozenset()), here)
                    # the line with more of the match itself wins over a neighbour that only borrows it
                    got = scored[key] = (m, sum(q.weight[c] for c in here.concepts))
                m, own = got
                if m.strong:
                    by_words.append(((not m.code, -m.weight, -own), order, p, i, m))
                elif m.count and m.coverage >= MIN_MIGHT_COVERAGE:
                    weak.append(((-m.weight, -own), order, p, i))
                if (order, i) in near:
                    by_meaning.append((-near[(order, i)], order, p, i))
    for ranked in (by_words, by_meaning, weak):
        ranked.sort(key=lambda h: (h[0], h[1], h[3]))
    index.ranked[question] = (by_words, by_meaning, weak)
    return index.ranked[question]


def manual_hits(ctx: Any, question: str, limit: int) -> list[Hit]:
    """Best places in the manuals: exact codes first, then words and meaning fused by rank."""
    by_words, by_meaning, _ = _rank(ctx, question)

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
    _add_safety(answer, question, got)
    return got


def _add_safety(answer: Any, question: str, got: Sequence[Found]) -> None:
    if not got:
        return
    lines = {s.key: s for s in answer.safety}
    for s in safety.safety_lines(hands_on=any(safety.is_hands_on(f.quote) for f in got),
                                 texts=[question, *(f.quote for f in got)]):
        lines.setdefault(s.key, s)
    answer.safety = sorted(lines.values(), key=lambda s: _SAFETY_ORDER.index(s.key))


#: a number that names something: a part or fault number typed without its letters
_NUMBER = re.compile(r"\d{3,}|\d+-\d+")


def attach_might_be(ctx: Any, answer: Any, found: Sequence[Found]) -> list[Found]:
    """When nothing on file answers: up to two manual pages that share some of the question, to be shown apart as
    "might be this page", in the page's own words. The answer still says the files do not cover it. Never for a
    question that names a fault code or a part number: those match exactly or not at all."""
    from ai.features.troubleshoot import tools

    question = (answer.question or "").strip()
    if (answer.refused or found or answer.fault_code or answer.causes or answer.checks or answer.fix_steps
            or not question or _NUMBER.search(question) or words(question).codes):
        return []
    out: list[Found] = []
    pages: set[int] = set()
    for _, order, page, i in _rank(ctx, question)[2]:
        if order in pages:
            continue
        quote = window(page.lines, i)[:tools.MAX_PASSAGE_CHARS]
        if safety.unsafe_step(quote):
            continue
        pages.add(order)
        c = tools.manual_citation(page)
        out.append(Found(c.id, c.kind, c.label, quote, c.document_id, c.page))
        if len(out) >= MAX_MIGHT:
            break
    _add_safety(answer, question, out)
    return out


__all__ = ["Found", "Index", "Match", "PageWords", "Passage", "Query", "StoredPage", "WORDS_VERSION", "Words", "attach",
           "attach_might_be", "concepts", "cosine", "decode_pages", "encode_page", "encode_pages", "find", "fold",
           "index_of", "manual_hits", "passages", "stem", "window", "words", "words_version"]
