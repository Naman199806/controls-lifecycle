"""Improvement plan on public data (brief 165): does Racklore point at what the plant later fixed?

    python -m scripts.public_proof.fetch                 # once (brief 160): the files into .public-data/
    python -m scripts.public_proof.improvement           # writes docs/public-proof/improvement.json
    python -m scripts.public_proof.improvement --check   # runs twice in this process and fails if they differ
    python -m scripts.public_proof.improvement --translate --out <file>   # adds AI translations (display only)

The heavy clay (brick) plant's stop logs, before and after its own Lean Six Sigma project (Zenodo
10.5281/zenodo.24553268), are read as published. Then, all through ``rules.improvement_plan`` (fixed rules, no LLM):

1. **Backtest.** The plan is built from the BEFORE log only: notes grouped into specific problems per location,
   ranked by recoverable minutes per day, each with the engines' view of its stop category
   (``rules.kpi.pareto`` + ``rules.today.top_losses``, ``rules.suggestions``, ``rules.repeat_faults``).
   ``rules.pm_audit`` needs a PM plan and PM records; the dataset has neither, so it is not run (said in the file).
2. **Score.** For each planned problem, its minutes per day in the AFTER log, the change, and whether the estimate
   was close.
3. **Traps.** Stop names relabelled between the campaigns and categories where operators stopped writing notes are
   detected and reported; neither is ever counted as an improvement.
4. **Next moves.** The same plan on the AFTER log: the plant's next five improvements.

Labels in English come from a fixed word list (``GLOSSARY``, display only); notes are shown as written. AI
translation (``ai.features.note_translate``) runs only with ``--translate`` (a provider must be configured): it adds
a ``display_ai`` section and changes nothing else. The committed file is built without it, so it is the same on
every run. The change
between the campaigns came from the plant's own project; nothing here claims Racklore caused it. No network, no
database, read-only toward plant systems.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
for p in ("packages/parser/src", "packages/rules/src", "packages/ai/src"):
    if str(ROOT / p) not in sys.path:
        sys.path.insert(0, str(ROOT / p))

from rules import improvement_plan as ip  # noqa: E402

from scripts.public_proof import convert as cv  # noqa: E402

OUT = ROOT / "docs" / "public-proof" / "improvement.json"
DATA = ROOT / ".public-data" / "heavy_clay"
BEFORE, AFTER = "DowntimeDataset.csv", "DowntimeDataset_afterLSS.csv"
OEE_BEFORE, OEE_AFTER = "OEEdataset.csv", "OEEdataset_afterLSS.csv"
NEXT_MOVES = 5
MAX_EVIDENCE = 200

#: Word stems (as rules.improvement_plan.note_words writes them) -> English, for labels only. Written for this
#: dataset from the notes; a stem not listed is shown as it is. Never used to group, rank or count.
GLOSSARY = {
    "spasm": "broken", "toyvl": "bricks", "patin": "slipping", "metaf": "transfer car", "exod": "exit",
    "eisod": "entry", "gram": "line", "thes": "position", "wir": "wire", "failu": "failure", "ekino": "not starting",
    "emvol": "pistons", "strav": "bent", "telar": "rack", "rol": "roller", "kaden": "chain", "goni": "corner",
    "karel": "carrier", "vagon": "kiln car", "othit": "pusher", "forto": "loading", "anamo": "waiting",
    "kathy": "delay", "paket": "hacking station", "choma": "clay", "lasti": "hose", "ladi": "oil", "aer": "air",
    "solin": "tube", "kalod": "cable", "syrma": "wire", "kopik": "cut", "alag": "change", "kasta": "ratchet",
    "pis": "rear", "manua": "manual", "brick": "brick", "handl": "handling", "rack": "rack", "starv": "starvation",
    "racks": "racks", "mecha": "mechanical", "autom": "automation", "other": "other", "calib": "calibration",
    "extru": "extrusion", "defec": "defects", "kiln": "kiln", "car": "car", "mater": "material",
    "grasa": "greasing", "greas": "greasing", "aisth": "sensor", "mati": "eye", "troch": "wheel",
    "ksyst": "scraper", "xystr": "scraper", "pali": "old", "detik": "strapping", "mplok": "blocked",
    "eleip": "shortage", "vregm": "wet", "cracke": "cracked", "crack": "cracked", "wet": "wet", "wip": "work in progress",
    "repla": "replacement", "roll": "roll", "conva": "conveyor", "proble": "problem", "probl": "problem",
    "vas": "base", "marko": "hose", "mpoyk": "bottle", "asans": "elevator", "sost": "correctly",
}
DISPLAY_RULE = ("English labels are the group's shared words through a fixed word list written for this dataset "
                "(display only, never used to group, rank or count). Notes are shown as the operators wrote them.")
CREDIT = ("The change between the two campaigns came from the plant's own Lean Six Sigma project, carried out "
          "during the shutdown between them. Racklore played no part in it and claims no credit: this only checks "
          "whether a plan built from the before log pointed at what the plant went on to fix, and how close its "
          "estimates were.")


def read_log(path: Path) -> list[ip.LogStop]:
    """Every non-blank row, with its line number in the file, as ip.LogStop. Planned = any 'Planned ...' type."""
    reader = csv.reader(cv._open(path))
    headers = next(reader)
    fields = [cv._field(h) for h in headers]
    out = []
    for raw in reader:
        if not any(c.strip() for c in raw):
            continue
        r = {f: (raw[i].strip() if i < len(raw) else "") for i, f in enumerate(fields) if f}
        out.append(ip.LogStop(
            ref=f"{path.name} line {reader.line_num}", location=r["location"], stop=r["stop"],
            start=datetime.strptime(r["start"], "%Y-%m-%d %H:%M"), minutes=float(r["minutes"]),
            note=r.get("extra_text", ""), planned=not r["stop_type"].lower().startswith("unplanned"),
            group=r.get("group", "")))
    return out


def english(words: Sequence[str]) -> str:
    return " ".join(GLOSSARY.get(w, w) for w in words if not w.startswith("part:"))


def _problem(p: ip.Problem, days: int) -> dict[str, Any]:
    d = asdict(p)
    d["label_english"] = english(p.words) or p.label
    d["categories"] = [{"stop": c, "stops": n} for c, n in p.categories]
    d["notes"] = [{"note": t, "stops": n} for t, n in p.notes]
    d["evidence"] = list(p.evidence[:MAX_EVIDENCE])
    d["evidence_total"] = len(p.evidence)
    d["words"] = list(p.words)
    return d


def _score(s: ip.Score) -> dict[str, Any]:
    d = asdict(s)
    d["after_evidence"] = list(s.after_evidence[:MAX_EVIDENCE])
    d["after_evidence_total"] = len(s.after_evidence)
    d["compared_with"] = list(s.compared_with)
    return d


def _summary(plan: ip.Plan, scores: Sequence[ip.Score]) -> dict[str, Any]:
    """Totals over the plan, each measured set counted once (items compared on one stop category share it)."""
    seen, b, a, e = set(), 0.0, 0.0, 0.0
    for s in scores:
        k = tuple(sorted((s.key, *s.compared_with))) if s.compared_with else (s.key,)
        if k in seen:
            continue
        seen.add(k)
        b, a, e = b + s.before_per_day, a + s.after_per_day, e + s.estimate_per_day
    verdicts: dict[str, int] = {}
    for s in scores:
        verdicts[s.verdict] = verdicts.get(s.verdict, 0) + 1
    return {"items": len(scores), "verdicts": dict(sorted(verdicts.items())),
            "before_minutes_per_day": round(b, 2), "after_minutes_per_day": round(a, 2),
            "recovered_minutes_per_day": round(b - a, 2), "estimated_recoverable_per_day": round(e, 2),
            "dropped_by_20pct_or_more": sum(1 for s in scores if s.verdict != "still open"),
            "note": "Each measured set counted once; items compared together on one stop category share their set."}


def _traps(t: ip.Traps, scores: Sequence[ip.Score]) -> dict[str, Any]:
    caught = []
    for s in scores:
        if s.measured_by == "stop category" and s.naive_after_per_day < s.after_per_day:
            caught.append({"key": s.key, "trap": "notes thinned", "naive_after_per_day": s.naive_after_per_day,
                           "counted_after_per_day": s.after_per_day})
        if s.relabelled_after_stops:
            caught.append({"key": s.key, "trap": "relabelled", "relabelled_after_stops": s.relabelled_after_stops,
                           "naive_after_per_day": s.naive_after_per_day, "counted_after_per_day": s.after_per_day})
    return {
        "note_taking": {"note_rate_before": t.note_rate_before, "note_rate_after": t.note_rate_after,
                        "thinned": [asdict(x) for x in t.thinned],
                        "rule": (f"A (location, stop name) whose share of stops with a note was at least "
                                 f"{ip.NOTE_RATE_MIN:.0%} and fell below {ip.NOTE_DROP:.0%} of that: compared by stop "
                                 "category, never by notes.")},
        "relabels": [{**asdict(r), "before_problems": list(r.before_problems),
                      "before_logged_as": [{"stop": c, "stops": n} for c, n in r.before_logged_as]}
                     for r in t.relabels],
        "relabel_rule": ("A stop name new at a location after whose own words match a before problem there: its stops "
                         "count against that problem."),
        "caught_in_plan": caught,
        "naive_after_note": ("naive_after_per_day: the same stop name with matching notes only, no relabel, no "
                             "category fallback. What a plain before/after table would show; never used."),
    }


def build(folder: Path) -> dict[str, Any]:
    before, after = read_log(folder / BEFORE), read_log(folder / AFTER)
    ob, oa = cv.read_oee(folder / OEE_BEFORE), cv.read_oee(folder / OEE_AFTER)
    plan = ip.build_plan(before, working_days=ob.days)
    found = ip.traps(before, after, groups=plan.groups)
    scores = ip.score(plan, before, after, after_days=oa.days, found=found)
    nxt = ip.build_plan(after, working_days=oa.days, limit=NEXT_MOVES)

    def log_info(stops: list[ip.LogStop], name: str, days: int) -> dict[str, Any]:
        un = [s for s in stops if not s.planned]
        return {"file": name, "rows": len(stops), "unplanned_stops": len(un),
                "unplanned_minutes": round(sum(s.minutes for s in un), 1),
                "first_day": min(s.start for s in stops).date().isoformat(),
                "last_day": max(s.start for s in stops).date().isoformat(), "working_days": days,
                "working_days_source": "rows of the OEE export (one per working day, one shift)"}

    return {
        "method_version": ip.METHOD_VERSION,
        "dataset": {"name": "Heavy clay brick line, before and after a Lean Six Sigma project",
                    "doi": "10.5281/zenodo.24553268", "before": log_info(before, BEFORE, ob.days),
                    "after": log_info(after, AFTER, oa.days)},
        "rules": {**plan.rules, "verdict": ip.VERDICT_RULE, "display": DISPLAY_RULE},
        "engines": {
            "what_to_fix_first": {"engine": "rules.kpi.pareto (machine, reason) + rules.today.top_losses",
                                  "ranked_on": "before log only", "top": list(plan.top_losses)},
            "repeat_faults": {"engine": "rules.repeat_faults.group_orders on the normalised notes, per location",
                              "groups": len(plan.groups), "problems_with_2_or_more_stops": plan.problems_found},
            "suggestions": {"engine": "rules.suggestions.repeat_stop_suggestions at the end of the before log "
                                      "(last 30 days, by stop name)", "cards": list(plan.suggestions)},
            "pm_audit": {"engine": "rules.pm_audit", "ran": False,
                         "why": "The dataset has no PM plan and no PM records; the PM audit needs both."},
        },
        "plan": [_problem(p, plan.working_days) for p in plan.items],
        "score": [_score(s) for s in scores],
        "summary": _summary(plan, scores),
        "traps": _traps(found, scores),
        "next_moves": {"built_on": "after log only, same rules", "items": [_problem(p, oa.days) for p in nxt.items],
                       "caution": ("Operators wrote far fewer notes after the project, so more of these problems are "
                                   "grouped by stop name alone than in the before plan.")},
        "credit": CREDIT,
    }


def add_translations(result: dict[str, Any], llm: Any) -> dict[str, Any]:
    """Display only: the notes shown in the plan and next moves, translated, and each problem named in plain words.
    Grouping, ranking and every number are left exactly as the rules wrote them."""
    from ai.features.note_translate import LABEL, label_group, translate

    items = [*result["plan"], *result["next_moves"]["items"]]
    notes = sorted({n["note"] for p in items for n in p["notes"]})
    tr = translate(llm, notes)
    labels = {}
    for p in items:
        if p["notes"] and p["key"] not in labels:
            lr = label_group(llm, [n["note"] for n in p["notes"]], where=p["location"])
            labels[p["key"]] = lr.text if lr.ai_status == "ok" else None
    result["display_ai"] = {
        "label": LABEL, "status": tr.ai_status, "model": tr.model,
        "translations": {t.note: t.text for t in tr.translations},
        "problem_names": labels,
    }
    return result


def dumps(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="build twice and fail if the two differ")
    ap.add_argument("--translate", action="store_true", help="add AI translations of the notes (display only)")
    args = ap.parse_args(argv)
    if not (args.data / BEFORE).exists():
        print(f"Missing {args.data / BEFORE}: run python -m scripts.public_proof.fetch first.", file=sys.stderr)
        return 2
    result = build(args.data)
    first = dumps(result)
    if args.check and dumps(build(args.data)) != first:
        print("Two runs differ.", file=sys.stderr)
        return 1
    if args.translate:
        from ai.core.config import get_llm

        first = dumps(add_translations(result, get_llm()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(first, encoding="utf-8", newline="\n")
    print(f"Wrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
