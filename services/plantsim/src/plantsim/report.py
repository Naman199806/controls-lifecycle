"""The "Plant readiness report": one row per scenario, pass or fail, what was checked, what differed. Markdown and JSON.

Every report says, at the top and in the JSON, that it comes from a SIMULATED test (or a soak on demo equipment). Neither is
validation on a real plant.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SIM_LABEL = "SIMULATED TEST: a simulated line, not validation on a real plant"
SOAK_LABEL = "SOAK ON DEMO EQUIPMENT: no ground truth, not validation on a real plant"

FINDINGS = [
    {"id": "F1", "where": "services/api (connections rebuild)", "status": "open, reported to the lead",
     "text": "A stop that crosses an hour edge can be stored as two pieces with the minutes between them missing, when the "
             "two halves arrive in different uploads. The rig joins the pieces and counts them."},
    {"id": "F2", "where": "rules.signals.assess_health", "status": "open, reported to the lead",
     "text": "The health page flags 'no value for 5 / 10 minutes' on tags that only change when something happens (state, fault "
             "code, counters during a stop). A healthy line in a long run shows a warning. The rig judges the health page on an "
             "analog tag that moves on every scan."},
    {"id": "F3", "where": "services/collector (fixed in this PR)", "status": "fixed",
     "text": "A dropped OPC UA link was never noticed: the subscription went silent and the collector stayed 'connected' for "
             "ever. The connection loop now checks the server every 5 s and reconnects."},
]


def _row(r: dict) -> str:
    gaps = "; ".join(sorted({c["expected_gap"] for c in r["checks"] if c.get("expected_gap")})) or "none"
    ok = sum(1 for c in r["checks"] if c["ok"])
    return (f"| `{r['name']}` | {'PASS' if r['ok'] else '**FAIL**'} | {ok}/{len(r['checks'])} | "
            f"{gaps.replace('|', '/')} | {r['seconds']:.0f} s |")


def to_json(label: str, results: Iterable[dict], *, extra: dict | None = None) -> dict:
    results = list(results)
    return {"label": label, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "passed": sum(1 for r in results if r["ok"]), "total": len(results), "scenarios": results,
            "findings": FINDINGS if label == SIM_LABEL else [], **(extra or {})}


def to_markdown(doc: dict) -> str:
    sim = doc["label"] == SIM_LABEL
    out = [f"# Plant readiness report", "", f"> **{doc['label']}.**", "",
           f"Generated {doc['generated_at']} · {doc['passed']} of {doc['total']} scenarios passed.", ""]
    if sim:
        out += ["Each row is one bad day played against a simulated packaging line with ground truth. A pass means the collector "
                "and the API stored what the simulator really did (or exactly the documented gap). It says nothing about your "
                "plant's network, PLC program or tag names.", "",
                "| Scenario | Result | Checks | Documented gap (expected difference) | Time |", "|---|---|---|---|---|"]
        out += [_row(r) for r in doc["scenarios"]]
    for r in doc["scenarios"]:
        out += ["", f"## {r['title']} (`{r['name']}`)", "", r.get("description", ""), ""]
        if r.get("error"):
            out += [f"**The scenario stopped with an error:** `{r['error']}`", ""]
        out += ["| | Check | What was found |", "|---|---|---|"]
        for c in r["checks"]:
            gap = f" _Expected gap: {c['expected_gap']}._" if c.get("expected_gap") else ""
            out.append(f"| {'PASS' if c['ok'] else '**FAIL**'} | {c['name']} | {c['detail'].replace('|', '/')}{gap} |")
    if doc.get("findings"):
        out += ["", "## Findings the rig made", "", "| ID | Where | Status | What |", "|---|---|---|---|"]
        out += [f"| {f['id']} | {f['where']} | {f['status']} | {f['text']} |" for f in doc["findings"]]
    out.append("")
    return "\n".join(out)


def write(doc: dict, out_dir: str | Path, stem: str = "plant-readiness-report") -> tuple[Path, Path]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    md, js = d / f"{stem}.md", d / f"{stem}.json"
    md.write_text(to_markdown(doc), encoding="utf-8")
    js.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    return md, js


def scenario_result(r: Any) -> dict:
    return {"name": r.scenario.name, "title": r.scenario.title, "description": r.scenario.description, "ok": r.ok,
            "seconds": round(r.seconds, 1), "error": r.error, "checks": [c.to_json() for c in r.checks],
            "ground_truth": r.truth.to_json(), "channels": list(r.scenario.channels)}


__all__ = ["FINDINGS", "SIM_LABEL", "SOAK_LABEL", "scenario_result", "to_json", "to_markdown", "write"]
