"""Brief 327: which load seed a pull request runs. One that touches the four slow routes, what they read, the
migrations or the load test itself runs the full plant; any other runs a tenth.

    gh api --paginate repos/O/R/pulls/N/files --jq '.[].filename' | python3 tests/perf/scale.py      # prints 1.0 or 0.1
"""
from __future__ import annotations

import re
import sys

_STORE = ("catalog", "cockpit", "downtime", "kpis", "line_members", "pilot", "plc_versions", "risk_scores",
          "search_index", "storeroom", "weekly_review", "_sql", "session")

FULL = re.compile("|".join((
    r"services/api/src/api/routes/(cockpit|kpis|weekly_review\w*|what_changed)\.py",
    r"services/api/src/api/reports/line_health/",
    rf"packages/store/src/store/({'|'.join(_STORE)})\.py",
    r"packages/rules/src/rules/(kpi|kpi_check|downtime|shift|today|what_changed|weekly_review|line_health|impact)\b",
    r"db/migrations/",
    r"tests/perf/(load\w*|test_load\w*|bigperf|gate|scale)\.py",
    r"\.github/workflows/perf-load\.yml",
)))


def pick(files: list[str]) -> str:
    return "1.0" if any(FULL.match(f.strip()) for f in files) else "0.1"


if __name__ == "__main__":
    print(pick(sys.stdin.read().splitlines()))
