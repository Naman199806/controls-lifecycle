"""Deterministic design of experiments (brief 106): two-level full and fractional factorials and their analysis.

* ``make_design``: a 2^k full factorial or a 2^(k-p) fraction (up to 7 factors) from the standard minimum-aberration
  generators, the resolution from its defining relation, and a run order randomised with a stated seed (the same
  seed always gives the same order).
* ``analyse``: main effects and two-factor interactions (aliased terms estimated once, with their alias chain), a
  Pareto of the effects, and an ANOVA-lite: with replicates an F test against pure error; without replicates
  Lenth's pseudo standard error (PSE) over all contrasts. Then the recommended setting for the goal (maximise,
  minimise or hit a target) from the model of the significant terms (hierarchy kept).

Nothing here calls a model, reads the clock or touches I/O. The statistics are computed, never guessed.
"""
from __future__ import annotations

import itertools
import math
import random
import statistics
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

POLICY_VERSION = "doe-1.0"
SOURCE = ("Montgomery, Design and Analysis of Experiments, 8th ed. (2013): 2^k designs (ch. 6), 2^(k-p) fractional "
          "designs and their generators (ch. 8, table 8.14). Lenth, 'Quick and easy analysis of unreplicated "
          "factorials', Technometrics 31 (1989). p-values from the F and t distributions.")
MAX_FACTORS = 7
MIN_FACTORS = 1
MAX_REPLICATES = 10
DEFAULT_ALPHA = 0.05
LETTERS = "ABCDEFG"

Goal = Literal["maximize", "minimize", "target"]
Method = Literal["anova", "lenth", "none"]

# (factors, fraction p) -> generators for the added factors (Montgomery table 8.14).
GENERATORS: dict[tuple[int, int], tuple[str, ...]] = {
    (3, 1): ("AB",),
    (4, 1): ("ABC",),
    (5, 1): ("ABCD",),
    (5, 2): ("AB", "AC"),
    (6, 1): ("ABCDE",),
    (6, 2): ("ABC", "BCD"),
    (6, 3): ("AB", "AC", "BC"),
    (7, 1): ("ABCDEF",),
    (7, 2): ("ABCD", "ABDE"),
    (7, 3): ("ABC", "BCD", "ACD"),
    (7, 4): ("AB", "AC", "BC", "ABC"),
}


class DoeInputError(ValueError):
    """A design or result these rules cannot use. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DoeFactor(_M):
    name: str = Field(min_length=1, max_length=80)
    low: float
    high: float
    unit: str = Field(default="", max_length=20)
    parameter_id: Optional[str] = Field(default=None, max_length=64,
                                        description="The machine's process parameter it sets (brief 85), if linked")

    @model_validator(mode="after")
    def _levels_differ(self) -> "DoeFactor":
        if self.low == self.high:
            raise ValueError(f"factor {self.name!r}: the low and high levels must differ")
        return self


class Run(_M):
    std_order: int
    run_order: int
    coded: list[int]
    actual: dict[str, float]


class Design(_M):
    factors: list[DoeFactor]
    letters: list[str]
    fraction: int
    generators: list[str] = Field(description="Like 'D=ABC'")
    defining_relation: list[str] = Field(description="Words of I = ..., shortest first")
    resolution: Optional[int] = Field(description="None for a full factorial")
    runs_count: int
    seed: int
    runs: list[Run]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


class Effect(_M):
    term: str = Field(description="'A' or 'A:B'")
    label: str
    effect: float
    coefficient: float
    sum_sq: float
    pct_contribution: float
    aliases: list[str] = Field(default_factory=list)
    t_value: Optional[float] = None
    f_value: Optional[float] = None
    p_value: Optional[float] = None
    significant: bool = False


class ParetoBar(_M):
    term: str
    label: str
    abs_effect: float
    pct: float
    cumulative_pct: float
    significant: bool


class Recommendation(_M):
    coded: dict[str, int]
    actual: dict[str, float]
    predicted: float
    terms_used: list[str]
    free_factors: list[str] = Field(description="No significant effect: either level is the same, low is shown")
    supported: bool = Field(description="False when no effect is significant: the data do not back a setting")
    note: str


class Analysis(_M):
    goal: Goal
    target: Optional[float]
    alpha: float
    method: Method
    replicates: int
    observations: int
    grand_mean: float
    total_ss: float
    error_ss: Optional[float]
    error_df: Optional[int]
    pse: Optional[float] = Field(default=None, description="Lenth pseudo standard error (unreplicated)")
    margin_of_error: Optional[float] = Field(default=None, description="Lenth ME: |effect| above it is active")
    effects: list[Effect]
    pareto: list[ParetoBar]
    recommended: Recommendation
    notes: list[str]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


# ---- statistics -------------------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def betai(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    bt = math.exp(lbt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def f_sf(f: float, d1: float, d2: float) -> float:
    """P(F > f) for the F distribution with (d1, d2) degrees of freedom."""
    if f <= 0:
        return 1.0
    return betai(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def t_two_sided_p(t: float, df: float) -> float:
    """P(|T| > |t|) for Student's t with df degrees of freedom."""
    if df <= 0:
        raise DoeInputError("degrees of freedom must be positive")
    return betai(df / 2.0, 0.5, df / (df + t * t))


def t_quantile(p_two_sided: float, df: float) -> float:
    """t such that P(|T| > t) = p_two_sided (bisection, 1e-9)."""
    lo, hi = 0.0, 1000.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_two_sided_p(mid, df) > p_two_sided:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---- design -----------------------------------------------------------------------------------------

def _word_product(a: str, b: str) -> str:
    return "".join(sorted(set(a) ^ set(b)))


def _defining_relation(words: Sequence[str]) -> list[str]:
    group: set[str] = set()
    for r in range(1, len(words) + 1):
        for combo in itertools.combinations(words, r):
            w = ""
            for x in combo:
                w = _word_product(w, x)
            if w:
                group.add(w)
    return sorted(group, key=lambda w: (len(w), w))


def make_design(factors: Sequence[DoeFactor], *, fraction: int = 0, seed: int = 0) -> Design:
    """A two-level design: 2^k (fraction 0) or 2^(k-p) with the standard generators, run order shuffled by seed."""
    k = len(factors)
    if not MIN_FACTORS <= k <= MAX_FACTORS:
        raise DoeInputError(f"a design takes {MIN_FACTORS} to {MAX_FACTORS} factors", field="factors")
    names = [f.name.strip().casefold() for f in factors]
    if len(set(names)) != k:
        raise DoeInputError("factor names must be unique", field="factors")
    if fraction < 0 or (fraction > 0 and (k, fraction) not in GENERATORS):
        allowed = sorted(p for (kk, p) in GENERATORS if kk == k)
        raise DoeInputError(f"no 2^({k}-{fraction}) design: for {k} factors the fraction is 0"
                            + (f" or one of {allowed}" if allowed else ""), field="fraction")
    letters = list(LETTERS[:k])
    base = k - fraction
    gens = GENERATORS.get((k, fraction), ())
    words = [g + letters[base + i] for i, g in enumerate(gens)]
    relation = _defining_relation(words)
    rows: list[list[int]] = []
    for i in range(2 ** base):
        coded = [1 if (i >> j) & 1 else -1 for j in range(base)]            # Yates: A changes fastest
        for g in gens:
            coded.append(math.prod(coded[LETTERS.index(ch)] for ch in g))
        rows.append(coded)
    order = list(range(len(rows)))
    random.Random(seed).shuffle(order)
    run_of = {std: pos + 1 for pos, std in enumerate(order)}
    runs = [Run(std_order=i + 1, run_order=run_of[i], coded=c,
                actual={f.name: (f.high if c[j] == 1 else f.low) for j, f in enumerate(factors)})
            for i, c in enumerate(rows)]
    return Design(factors=list(factors), letters=letters, fraction=fraction,
                  generators=[f"{letters[base + i]}={g}" for i, g in enumerate(gens)],
                  defining_relation=relation, resolution=min(len(w) for w in relation) if relation else None,
                  runs_count=len(rows), seed=seed, runs=runs)


# ---- analysis ---------------------------------------------------------------------------------------

def _column(design: Design, term: str) -> tuple[int, ...]:
    idx = [design.letters.index(ch) for ch in term.split(":")]
    return tuple(math.prod(r.coded[i] for i in idx) for r in sorted(design.runs, key=lambda r: r.std_order))


def _label(design: Design, term: str) -> str:
    return " × ".join(design.factors[design.letters.index(ch)].name for ch in term.split(":"))


def _terms(design: Design) -> tuple[list[tuple[str, tuple[int, ...], list[str]]], list[tuple[int, ...]]]:
    """Estimable main / 2-way terms with their alias lists, and every distinct contrast column (for Lenth)."""
    mains = list(design.letters)
    twos = [f"{a}:{b}" for a, b in itertools.combinations(design.letters, 2)]
    seen: dict[tuple[int, ...], int] = {}
    out: list[tuple[str, tuple[int, ...], list[str]]] = []
    for t in mains + twos:
        col = _column(design, t)
        key = col if col[0] == 1 else tuple(-x for x in col)
        if key in seen:
            out[seen[key]][2].append(t)
            continue
        seen[key] = len(out)
        out.append((t, col, []))
    contrasts = []
    n = design.runs_count
    allcols: set[tuple[int, ...]] = set()
    for r in range(1, len(design.letters) + 1):
        for combo in itertools.combinations(design.letters, r):
            col = _column(design, ":".join(combo))
            key = col if col[0] == 1 else tuple(-x for x in col)
            if sum(key) != n and key not in allcols:
                allcols.add(key)
                contrasts.append(key)
    return out, contrasts


def analyse(design: Design, results: dict[int, Sequence[float]], *, goal: Goal = "maximize",
            target: Optional[float] = None, alpha: float = DEFAULT_ALPHA) -> Analysis:
    """Effects, ANOVA-lite and the recommended setting from results keyed by standard order."""
    if goal == "target" and target is None:
        raise DoeInputError("a target goal needs the target value", field="target")
    if not 0 < alpha < 0.5:
        raise DoeInputError("alpha must be between 0 and 0.5", field="alpha")
    runs = sorted(design.runs, key=lambda r: r.std_order)
    ys: list[list[float]] = []
    for r in runs:
        vals = [float(v) for v in (results.get(r.std_order) or results.get(str(r.std_order)) or [])  # type: ignore[arg-type]
                if v is not None and math.isfinite(float(v))]
        if not vals:
            raise DoeInputError(f"run {r.run_order} (standard order {r.std_order}) has no result", field="results")
        ys.append(vals)
    reps = {len(v) for v in ys}
    if len(reps) != 1:
        raise DoeInputError("every run needs the same number of results (replicates)", field="results")
    m = reps.pop()
    if m > MAX_REPLICATES:
        raise DoeInputError(f"at most {MAX_REPLICATES} replicates per run", field="results")
    n_runs = len(runs)
    big_n = n_runs * m
    means = [statistics.fmean(v) for v in ys]
    grand = statistics.fmean(means)
    total_ss = sum((y - grand) ** 2 for v in ys for y in v)
    terms, contrasts = _terms(design)

    def effect_of(col: Sequence[int]) -> float:
        return sum(c * mu for c, mu in zip(col, means)) / (n_runs / 2)

    notes: list[str] = []
    method: Method
    error_ss = error_df = pse = me = None
    if m > 1:
        method = "anova"
        error_ss = sum((y - statistics.fmean(v)) ** 2 for v in ys for y in v)
        error_df = big_n - n_runs
        mse = error_ss / error_df
    else:
        effs = [abs(effect_of(c)) for c in contrasts]
        mse = 0.0
        if len(effs) >= 3:
            method = "lenth"
            s0 = 1.5 * statistics.median(effs)
            trimmed = [e for e in effs if e < 2.5 * s0] or effs
            pse = 1.5 * statistics.median(trimmed)
            lenth_df = len(effs) / 3
            me = t_quantile(alpha, lenth_df) * pse if pse > 0 else None
            notes.append(f"No replicates: significance from Lenth's PSE over {len(effs)} contrasts "
                         f"(df = {lenth_df:g}).")
        else:
            method = "none"
            notes.append("No replicates and too few contrasts to judge significance: run replicates.")
    effects: list[Effect] = []
    for term, col, aliases in terms:
        e = effect_of(col)
        ss = big_n * e * e / 4
        eff = Effect(term=term, label=_label(design, term), effect=round(e, 10), coefficient=round(e / 2, 10),
                     sum_sq=round(ss, 10), pct_contribution=round(100 * ss / total_ss, 4) if total_ss else 0.0,
                     aliases=aliases)
        if method == "anova" and error_df:
            if mse > 0:
                f = ss / mse
                eff.f_value = round(f, 6)
                eff.p_value = f_sf(f, 1, error_df)
            else:
                eff.p_value = 0.0 if ss > 0 else 1.0
        elif method == "lenth" and pse:
            t = e / pse
            eff.t_value = round(t, 6)
            eff.p_value = t_two_sided_p(t, len(contrasts) / 3)
        eff.significant = eff.p_value is not None and eff.p_value < alpha
        effects.append(eff)
    if design.resolution is not None and design.resolution <= 3:
        notes.append(f"Resolution {design.resolution}: main effects are aliased with two-factor interactions.")
    total_abs = sum(abs(e.effect) for e in effects) or 1.0
    cum = 0.0
    pareto: list[ParetoBar] = []
    for e in sorted(effects, key=lambda x: (-abs(x.effect), x.term)):
        pct = 100 * abs(e.effect) / total_abs
        cum += pct
        pareto.append(ParetoBar(term=e.term, label=e.label, abs_effect=round(abs(e.effect), 10), pct=round(pct, 4),
                                cumulative_pct=round(min(cum, 100.0), 4), significant=e.significant))
    rec = _recommend(design, effects, grand, goal, target)
    return Analysis(goal=goal, target=target, alpha=alpha, method=method, replicates=m, observations=big_n,
                    grand_mean=round(grand, 10), total_ss=round(total_ss, 10),
                    error_ss=None if error_ss is None else round(error_ss, 10), error_df=error_df,
                    pse=None if pse is None else round(pse, 10), margin_of_error=None if me is None else round(me, 6),
                    effects=effects, pareto=pareto, recommended=rec, notes=notes)


def _recommend(design: Design, effects: list[Effect], grand: float, goal: Goal,
               target: Optional[float]) -> Recommendation:
    sig = [e for e in effects if e.significant]
    supported = bool(sig)
    chosen = {e.term for e in sig} if sig else {e.term for e in effects if ":" not in e.term}
    for t in list(chosen):                                     # hierarchy: keep the parents of an interaction
        if ":" in t:
            chosen.update(t.split(":"))
    model = [e for e in effects if e.term in chosen]
    used_letters = {ch for e in model for ch in e.term.split(":")}

    def predict(levels: dict[str, int]) -> float:
        return grand + sum(e.coefficient * math.prod(levels[ch] for ch in e.term.split(":")) for e in model)

    def score(levels: dict[str, int]) -> float:
        p = predict(levels)
        return -p if goal == "maximize" else p if goal == "minimize" else abs(p - (target or 0.0))

    best: Optional[dict[str, int]] = None
    for combo in itertools.product((-1, 1), repeat=len(design.letters)):
        levels = dict(zip(design.letters, combo))
        if any(levels[ch] != -1 for ch in design.letters if ch not in used_letters):
            continue
        if best is None or score(levels) < score(best) - 1e-12:
            best = levels
    assert best is not None
    names = {ch: design.factors[i].name for i, ch in enumerate(design.letters)}
    coded = {names[ch]: v for ch, v in best.items()}
    actual = {f.name: (f.high if best[design.letters[i]] == 1 else f.low) for i, f in enumerate(design.factors)}
    free = [names[ch] for ch in design.letters if ch not in used_letters]
    pred = predict(best)
    verb = {"maximize": "maximises", "minimize": "minimises", "target": "comes closest to the target of"}[goal]
    note = (f"This setting {verb}{'' if goal != 'target' else f' {target:g}'} the response in the model of the "
            f"significant terms ({', '.join(e.term for e in model)}); predicted {pred:.4g}. Confirm it with a run."
            if supported else
            "No effect is significant at this alpha: the data do not support one setting over another. "
            "The main-effects model is shown for reference only.")
    return Recommendation(coded=coded, actual=actual, predicted=round(pred, 10), terms_used=[e.term for e in model],
                          free_factors=free, supported=supported, note=note)


__all__ = [
    "DEFAULT_ALPHA", "GENERATORS", "MAX_FACTORS", "POLICY_VERSION", "SOURCE", "Analysis", "Design", "DoeInputError",
    "Effect", "DoeFactor", "Goal", "ParetoBar", "Recommendation", "Run", "analyse", "betai", "f_sf", "make_design",
    "t_quantile", "t_two_sided_p",
]

# Old names, kept for imports (OpenAPI uses the prefixed names).
Factor = DoeFactor
