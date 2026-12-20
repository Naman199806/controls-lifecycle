"""The pilot dry run's bookkeeping (brief 285): one record per hop, with its duration and, when it fails, where and why in
plain words. The report goes to the job summary. No plant data, no network: this only keeps score.

A hop is one step of the pilot path (install, map, stream, prove, sign off). Hops run in order. When one fails the
rest are listed as "not run" and say which hop blocked them, so the summary names the first broken piece.
"""
from __future__ import annotations

import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

LABEL = "SIMULATED DRY RUN: synthetic sample data, simulators only. This is not a pilot result and never validation on a real plant."
BUDGET_S = 20 * 60
PASSED, FAILED, SKIPPED, NOT_RUN = "passed", "failed", "skipped", "not run"


class HopFailure(AssertionError):
    """A check of a hop failed. The message is what a person reads in the job summary: say what broke, in plain words."""


class HopSkipped(Exception):
    """The hop cannot run here for a stated reason (a piece that is not merged yet, no database on this machine)."""


@dataclass
class Hop:
    key: str
    title: str
    status: str = NOT_RUN
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)         # what was checked and found, one line each
    numbers: list[dict] = field(default_factory=list)      # every "these two must agree" comparison
    problem: str = ""                                      # plain words, when failed / skipped / not run
    where: str = ""                                        # file:line of the failing check, for a developer

    # ---- what a hop body calls -----------------------------------------------------------------------

    def note(self, text: str) -> None:
        self.notes.append(text)

    def expect(self, ok: bool, broke: str) -> None:
        """Assert one thing; `broke` is the plain-words sentence for when it is false."""
        if not ok:
            raise HopFailure(broke)

    def agree(self, label: str, a: float, b: float, *, digits: int = 1, a_name: str = "one place", b_name: str = "another") -> None:
        """Two places that show the same number must show the same number, at the precision a page prints (273)."""
        same = round(a + 1e-9, digits) == round(b + 1e-9, digits)
        self.numbers.append({"what": label, a_name: round(a, digits + 2), b_name: round(b, digits + 2), "agree": same})
        if not same:
            raise HopFailure(f"{label}: {a_name} says {a:.{digits}f} but {b_name} says {b:.{digits}f}.")

    def no_loss(self, label: str, expected: int, stored: int, *, duplicates: int = 0) -> None:
        """Every sample sent is stored once: nothing lost, nothing twice (283's counts)."""
        self.numbers.append({"what": label, "sent": expected, "stored": stored, "duplicates": duplicates,
                             "agree": expected == stored and not duplicates})
        if stored < expected:
            raise HopFailure(f"{label}: {expected - stored} of {expected} samples never reached the API.")
        if stored > expected or duplicates:
            raise HopFailure(f"{label}: the API holds {stored - expected + duplicates} sample(s) more than were sent (stored twice).")


class DryRun:
    def __init__(self, plan: list[tuple[str, str]], *, clock: Callable[[], float] = time.monotonic) -> None:
        self.hops = {k: Hop(k, t) for k, t in plan}
        self.order = [k for k, _ in plan]
        self._clock = clock
        self.started = clock()
        self.blocked_by: Optional[str] = None

    def step(self, key: str, fn: Callable[[Hop], Any]) -> Any:
        hop = self.hops[key]
        if self.blocked_by:
            hop.status, hop.problem = NOT_RUN, f"not run: the '{self.hops[self.blocked_by].title}' hop broke first"
            return None
        t0 = self._clock()
        out = None
        try:
            out = fn(hop)
            hop.status = PASSED
        except HopSkipped as e:
            hop.status, hop.problem = SKIPPED, str(e)
        except HopFailure as e:
            hop.status, hop.problem, hop.where = FAILED, str(e), _where(e)
            self.blocked_by = key
        except BaseException as e:                                   # a crash is a failed hop, never a silent one
            hop.status = FAILED
            hop.problem = f"the step crashed before it could finish ({type(e).__name__}: {str(e)[:300]})"
            hop.where = _where(e)
            self.blocked_by = key
        hop.seconds = self._clock() - t0
        return out

    # ---- the report -------------------------------------------------------------------------------------

    @property
    def total_seconds(self) -> float:
        return sum(h.seconds for h in self.hops.values())

    @property
    def ok(self) -> bool:
        return all(h.status in (PASSED, SKIPPED) for h in self.hops.values())

    def to_json(self) -> dict:
        return {"label": LABEL, "ok": self.ok, "seconds": round(self.total_seconds, 1), "budget_seconds": BUDGET_S,
                "within_budget": self.total_seconds <= BUDGET_S,
                "hops": [{"key": h.key, "title": h.title, "status": h.status, "seconds": round(h.seconds, 1),
                          "problem": h.problem, "where": h.where, "notes": h.notes, "numbers": h.numbers}
                         for h in (self.hops[k] for k in self.order)]}

    def to_markdown(self) -> str:
        j = self.to_json()
        mark = {PASSED: "pass", FAILED: "FAIL", SKIPPED: "skipped", NOT_RUN: "not run"}
        head = "## Pilot dry run: " + ("every hop passed" if j["ok"] else "BROKEN")
        lines = [head, "", f"_{LABEL}_", "",
                 f"Total {j['seconds']:.0f} s of a {BUDGET_S // 60} minute budget"
                 + ("" if j["within_budget"] else " (**over budget**)"), "",
                 "| # | Hop | Result | Time | What happened |", "|---|---|---|---|---|"]
        for i, h in enumerate(j["hops"], 1):
            what = h["problem"] or (h["notes"][-1] if h["notes"] else "")
            lines.append(f"| {i} | {h['title']} | {mark[h['status']]} | {h['seconds']:.1f} s | {what.replace('|', '/')} |")
        for h in j["hops"]:
            if h["status"] == FAILED and h["where"]:
                lines += ["", f"**Where it failed:** {h['title']} at `{h['where']}`"]
        agree = [(h["title"], n) for h in j["hops"] for n in h["numbers"]]
        if agree:
            lines += ["", "<details><summary>Numbers compared at each hop</summary>", "", "| Hop | Check | Result |", "|---|---|---|"]
            for title, n in agree:
                vals = ", ".join(f"{k} {v}" for k, v in n.items() if k not in ("what", "agree"))
                lines.append(f"| {title} | {n['what']} ({vals}) | {'agree' if n['agree'] else 'DIFFER'} |")
            lines += ["", "</details>"]
        return "\n".join(lines) + "\n"

    def write(self, out_dir: str | Path) -> tuple[Path, Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        md, js = out / "pilot-dry-run-report.md", out / "pilot-dry-run-report.json"
        md.write_text(self.to_markdown(), encoding="utf-8")
        js.write_text(json.dumps(self.to_json(), indent=2) + "\n", encoding="utf-8")
        return md, js


def _where(e: BaseException) -> str:
    tb = traceback.extract_tb(e.__traceback__)
    frames = [f for f in tb if "pilot" in Path(f.filename).parts and Path(f.filename).name != "hops.py"]
    f = frames[-1] if frames else (tb[-1] if tb else None)
    return f"{Path(f.filename).name}:{f.lineno}" if f else ""


__all__ = ["BUDGET_S", "DryRun", "FAILED", "Hop", "HopFailure", "HopSkipped", "LABEL", "NOT_RUN", "PASSED", "SKIPPED"]
