"""Brief 372: what the measurement runs make of their numbers (pure): where the time of an upload went, two versions of
the code side by side on one runner, and the weekly runs one after another.

    python tests/rehearsal/catch_up_numbers.py compare out/old out/new      # exits 1 when a stop or a count differs
    python tests/rehearsal/catch_up_numbers.py history hist out/week        # the earlier weekly runs, then this one
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

from catch_up_server import PHASES


def phase_table(entries: list[dict]) -> str:
    """Backlog and live uploads apart: the mean seconds of each part, the 95th percentile and the sum of one upload."""
    head = ("| uploads | count | " + " | ".join(PHASES) + " | **mean** | p95 | all of them | of which the insert "
            "statement |\n" + "|---" * (len(PHASES) + 6) + "|")
    rows = []
    for label, late in (("backlog", True), ("live", False)):
        for what, mine in ((f"{label}", [e for e in entries if e.get("late") is late]),
                           (f"{label}, that worked out an hour or more",
                            [e for e in entries if e.get("late") is late and e.get("rebuilt")])):
            if not mine:
                continue
            total = sorted(e["total_server"] for e in mine)
            mean = {p: statistics.fmean(e.get(p, 0.0) for e in mine) for p in (*PHASES, "insert_sql")}
            rows.append(f"| {what} | {len(mine):,} | " + " | ".join(f"{mean[p]:.3f}" for p in PHASES)
                        + f" | **{statistics.fmean(total):.3f}** | {total[int(0.95 * (len(total) - 1))]:.3f}"
                        + f" | {sum(total):,.0f} s | {mean['insert_sql']:.3f} |")
    return head + "\n" + "\n".join(rows) + "\n"


def _read(folder: Path) -> tuple[dict, dict]:
    return (json.loads((folder / "week.json").read_text(encoding="utf-8")),
            json.loads((folder / "rows.json").read_text(encoding="utf-8")))


def differences(old: dict, new: dict) -> list[str]:
    """Rows of the two runs that are not the same, by kind. Times are seconds from the start of the data."""
    out = []
    for kind in ("stops", "periods"):
        a, b = {tuple(r) for r in old[kind]}, {tuple(r) for r in new[kind]}
        if a != b or len(old[kind]) != len(new[kind]):
            out.append(f"{kind}: {len(a - b)} only before, {len(b - a)} only after, e.g. {sorted(a - b)[:2]} against "
                       f"{sorted(b - a)[:2]}")
    return out


MEASURED = (("hours", "caught up after (h)"), ("live_p95_s", "live values p95 (s)"),
            ("live_worst_s", "live values worst (s)"), ("neighbour_p95_s", "other company's live p95 (s)"),
            ("api_peak_mb", "API peak memory (MB)"), ("collector_peak_mb", "collector side peak memory (MB)"),
            ("time_left_off_by_pct", "time left, median error (%)"))


def compare_table(old: dict, new: dict, wrong: list[str], rows: dict) -> str:
    body = "\n".join(f"| {label} | {old.get(k)} | {new.get(k)} |" for k, label in MEASURED)
    same = (f"the same: {len(rows['stops']):,} stops and {len(rows['periods']):,} periods, row for row"
            if not wrong else "; ".join(wrong))
    return (f"### Old and new code on one runner: {new['days']:g} days, {new['machines']} machines\n\n"
            f"| what | before | after |\n|---|---|---|\n{body}\n| stops and counts | | {same} |\n")


def history_table(runs: list[dict[str, Any]]) -> str:
    """Oldest first; each is one weekly run's week.json with the day and commit it ran on."""
    head = ("### The weekly runs\n\n| day | commit | " + " | ".join(label for _k, label in MEASURED[:6])
            + " |\n" + "|---" * 8 + "|")
    return head + "\n" + "\n".join(
        f"| {r.get('day', '')} | {str(r.get('commit', ''))[:8]} | "
        + " | ".join(str(r.get(k)) for k, _label in MEASURED[:6]) + " |"
        for r in sorted(runs, key=lambda r: str(r.get("day", "")))) + "\n"


def main(argv: list[str] | None = None) -> int:
    what, *paths = sys.argv[1:] if argv is None else argv
    if what == "compare":
        (old, old_rows), (new, new_rows) = _read(Path(paths[0])), _read(Path(paths[1]))
        wrong = differences(old_rows, new_rows)
        if old.get("code") and old.get("code") == new.get("code"):
            wrong.append(f"both runs ran the same code: {new['code']}")
        if not new_rows["stops"] or not new_rows["periods"]:
            wrong.append("no rows to compare")
        print(compare_table(old, new, wrong, new_rows))
        return 1 if wrong else 0
    found = [p for folder in paths for p in Path(folder).rglob("week.json")]
    runs = [r for r in (json.loads(p.read_text(encoding="utf-8")) for p in found) if r.get("days", 0) >= 7]
    print(history_table(runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
