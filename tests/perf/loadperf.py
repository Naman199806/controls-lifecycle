"""Measure the 30 most-used routes and the 10 slowest pages on the load seed (brief 274).

Per route: p50/p95 (in process: TestClient -> routers -> store -> Postgres with RLS), the number of SQL statements a
request runs, an N+1 flag (one statement shape run many times in one request), and for the slowest ten an EXPLAIN
ANALYZE under the same RLS (rows read, sequential scans of big tables). Reuses ``bigperf.Client`` (brief 220).
"""
from __future__ import annotations

import json
import re
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Callable

from tests.perf import bigperf, gate
from tests.perf.bigperf import Client, p

API_P95_TARGET_MS = 300       # brief 274: API p95 under 300 ms
TOLERANCE = 1.2               # a laptop is slower than CI hardware: fail only 20% over the target (as brief 220)
PAGE_TARGET_MS = 2000         # brief 274: pages interactive under 2 s (server share, see bigperf)
N_PLUS_ONE = 8                # the same statement shape this many times in one request
BIG_SEQ_ROWS = 5000           # a sequential scan that reads more rows than this is reported
REGRESSION = 1.25             # the gate: fail when p95 or queries grow by more than 25%
NOISE_MS = 20.0               # ... and by more than this many ms (tiny routes jitter more than 25%)


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")


def routes(c: Client) -> dict[str, str]:
    """name -> path, 30 routes a plant uses all day (the app shell, line home, tickets, machine, KPIs, search)."""
    b = c.big
    plant, line, machine = b.plant_ids[0], b.line_ids[0], b.machine_ids[0]
    ticket = c.get(f"/plants/{plant}/tickets?limit=5").json()["items"][0]["id"]
    return {
        "tenant": "/tenants/me", "profile": "/me/profile", "focus": "/focus",
        "review pending": "/review/pending?limit=50&kind=all", "alerts unread": "/alerts/unread-count",
        "alerts": "/alerts?limit=50", "inbox": "/me/inbox", "plants": "/plants?limit=200",
        "plant lines": f"/plants/{plant}/lines?limit=200", "line machines": f"/lines/{line}/machines?limit=200",
        "focus home": f"/focus/home?line_id={line}", "line live": f"/lines/{line}/live?params=0&day_start={_day()}",
        "tickets": f"/plants/{plant}/tickets?limit=200", "ticket": f"/tickets/{ticket}",
        "ticket notices": "/ticket-notices?limit=100", "plant devices": f"/plants/{plant}/devices?limit=500",
        "search index": "/search/index", "incidents": "/incidents?limit=200",
        "machine incidents": f"/incidents?machine_id={machine}&limit=200",
        "machine work orders": f"/machines/{machine}/work-orders?limit=100", "machine risk": f"/machines/{machine}/risk",
        "line kpis 1d": f"/lines/{line}/kpis?days=1", "line kpis 7d": f"/lines/{line}/kpis?days=7",
        "weekly review": f"/lines/{line}/weekly-review", "stop coverage": f"/lines/{line}/stop-reasons/coverage?days=7",
        "cockpit": f"/lines/{line}/cockpit", "what changed": f"/lines/{line}/what-changed",
        "line book": f"/lines/{line}/book", "problem solving": f"/lines/{line}/problem-solving",
        "plant": f"/plants/{plant}",
    }


# ---- N+1 and EXPLAIN ----------------------------------------------------------------------------

def _real(statements) -> list[str]:
    return [s for s, _ in statements if "set_config" not in s and not s.lower().lstrip().startswith("set ")]


def _is_check(statement: str) -> bool:
    """``select 1 from <table> where id = ...``: the cheap "is this row visible to me" check of the store."""
    return re.sub(r"\s+", " ", statement.strip().lower()).startswith("select 1 from")


def n_plus_one(statements) -> tuple[int, str]:
    """(highest repeat count of one statement shape, that shape's first 80 characters)."""
    shapes: dict[str, int] = {}
    for s in _real(statements):
        if _is_check(s):
            continue
        key = re.sub(r"\s+", " ", s.strip())
        shapes[key] = shapes.get(key, 0) + 1
    if not shapes:
        return 0, ""
    key = max(shapes, key=shapes.get)
    return shapes[key], key[:80]


def explain(c: Client, statements) -> dict[str, Any]:
    """EXPLAIN ANALYZE every SELECT of one call under RLS: rows read, plan time, big sequential scans."""
    from store import tenant_session

    rows, ms, seq = 0, 0.0, []
    with tenant_session(c.engine, c.big.tenant_id, c.big.user_id) as s:
        for statement, parameters in statements:
            head = statement.lstrip().lower()
            if not head.startswith(("select", "with")) or "set_config" in head or "insert " in head:
                continue
            plan = s.conn.exec_driver_sql("explain (analyze, format json) " + statement, parameters).scalar_one()
            plan = json.loads(plan) if isinstance(plan, str) else plan
            rows += bigperf._scanned(plan[0]["Plan"])
            ms += plan[0].get("Execution Time", 0.0)
            _seq(plan[0]["Plan"], seq)
    return {"rows_scanned": rows, "sql_ms": round(ms, 1), "big_seq_scans": sorted(set(seq))}


def _seq(node: dict, out: list[str]) -> None:
    if node["Node Type"] == "Seq Scan":
        read = (node.get("Actual Rows", 0) + node.get("Rows Removed by Filter", 0)) * node.get("Actual Loops", 1)
        if read > BIG_SEQ_ROWS:
            out.append(f"{node.get('Relation Name')} ({read:,} rows)")
    for ch in node.get("Plans", []):
        _seq(ch, out)


# ---- timing -------------------------------------------------------------------------------------

def _batch(c: Client, path: str, runs: int) -> tuple[float, float]:
    times = []
    for _ in range(runs):
        t = time.perf_counter()
        c.get(path)
        times.append((time.perf_counter() - t) * 1000)
    if len(times) >= 20:
        times.remove(max(times))           # one OS hiccup on a shared machine is not the route's p95
    return statistics.median(times), p(times, 0.95)


def timed(c: Client, path: str, runs: int) -> dict[str, float]:
    """p50 and p95 of one route, each the median over several runs of ``runs`` requests (brief 320)."""
    batches = [_batch(c, path, runs) for _ in range(gate.RUNS)]
    return {"p50_ms": round(statistics.median(b[0] for b in batches), 1),
            "p95_ms": round(statistics.median(b[1] for b in batches), 1)}


# ---- routes -------------------------------------------------------------------------------------

def measure_routes(c: Client, runs: int = 20, warmup: int = 3, log: Callable[[str], None] = print) -> dict[str, dict]:
    out: dict[str, dict] = {}
    table = routes(c)
    for name, path in table.items():
        for _ in range(warmup):
            c.get(path)
        with c.capture() as statements:
            c.get(path)
        statements = list(statements)
        worst, shape = n_plus_one(statements)
        out[name] = {"path": bigperf._name(path, c.big), **timed(c, path, runs), "queries": len(_real(statements)),
                     "repeat": worst, "n_plus_one": worst >= N_PLUS_ONE, "repeated_shape": shape if worst >= N_PLUS_ONE else ""}
        out[name]["_statements"] = statements
        log(f"  {name:22s} p95 {out[name]['p95_ms']:7.1f} ms  {out[name]['queries']:3d} queries")
    for name in sorted(out, key=lambda k: -out[k]["p95_ms"])[:10]:       # EXPLAIN the slowest ten
        out[name]["explain"] = explain(c, out[name]["_statements"])
    for v in out.values():
        v.pop("_statements")
    return out


# ---- pages --------------------------------------------------------------------------------------

def _first_ticket(c: Client) -> str:
    return c.get(f"/plants/{c.big.plant_ids[0]}/tickets?limit=5").json()["items"][0]["id"]


def ticket_detail(c: Client) -> bigperf.Load:
    b = c.big
    return [*bigperf.SHELL, "/plants?limit=200", f"/tickets/{_first_ticket(c)}", "/ticket-notices?limit=100"], []


def kpi_tab(c: Client) -> bigperf.Load:
    plant, line = c.big.plant_ids[0], c.big.line_ids[0]
    return [*bigperf.SHELL, *bigperf._hierarchy(c, plant), f"/lines/{line}/kpis?days=7", f"/lines/{line}/kpis?days=1",
            f"/lines/{line}/stop-reasons/coverage?days=7"], []


def plant_lines_page(c: Client) -> bigperf.Load:
    plant = c.big.plant_ids[0]
    return [*bigperf.SHELL, *bigperf._hierarchy(c, plant), f"/plants/{plant}", f"/plants/{plant}/devices?limit=500"], []


def cockpit_page(c: Client) -> bigperf.Load:
    plant, line = c.big.plant_ids[0], c.big.line_ids[0]
    return [*bigperf.SHELL, *bigperf._hierarchy(c, plant), f"/lines/{line}/cockpit", f"/lines/{line}/what-changed",
            f"/lines/{line}/problem-solving", f"/lines/{line}/machines?limit=200"], []


EXTRA_PAGES: dict[str, Callable[[Client], bigperf.Load]] = {
    "ticket detail": ticket_detail, "kpi tab": kpi_tab, "plant lines": plant_lines_page, "line cockpit": cockpit_page,
}


def measure_pages(c: Client, runs: int = 10, log: Callable[[str], None] = print) -> list[dict]:
    bigperf.PAGES.update(EXTRA_PAGES)
    out = []
    for page in bigperf.PAGES:
        bigperf.PAGE_BUDGET_MS.setdefault(page, PAGE_TARGET_MS)
        r = bigperf.measure_median(c, page, runs)
        log(f"  {page:16s} p95 {r['p95_ms']:7.1f} ms  {r['queries']:4d} queries  slowest {r['slowest_call']}")
        out.append(r)
    return sorted(out, key=lambda r: -r["p95_ms"])[:10]


# ---- the gate -----------------------------------------------------------------------------------

def compare(now: dict, baseline: dict, again: Callable[[str, str], float] | None = None) -> list[str]:
    """What got worse by more than 25% since the committed baseline. Time is compared on the median (the p95 of 20
    runs on a shared machine jumps by half between runs; the p95 targets are checked on their own), and query counts
    exactly as counted (they do not depend on the hardware).

    ``again("route" | "page", name)`` returns a new p50: a time within 20% of its limit is measured once more
    (brief 320). Query counts are never retried."""
    bad: list[str] = []

    def slower(kind: str, name: str, p50: float, base: float, noise: float) -> None:
        limit = max(base * REGRESSION, base + noise)
        if p50 <= limit:
            return
        judged = gate.settle(f"{kind} {name} p50", p50, limit, again=lambda: again(kind, name)) if again else None
        if judged is None or not judged.ok:
            retried = f", retry {judged.retry:.0f} ms" if judged and judged.retry is not None else ""
            bad.append(f"{kind} {name}: p50 {p50:.0f} ms{retried}, baseline {base:.0f} ms")

    for name, r in now["routes"].items():
        b = baseline["routes"].get(name)
        if not b:
            continue
        slower("route", name, r["p50_ms"], b["p50_ms"], NOISE_MS)
        if r["queries"] > b["queries"] * REGRESSION and r["queries"] - b["queries"] >= 2:
            bad.append(f"route {name}: {r['queries']} queries, baseline {b['queries']}")
    base_pages = {x["page"]: x for x in baseline["pages"]}
    for r in now["pages"]:
        b = base_pages.get(r["page"])
        if not b:
            continue
        slower("page", r["page"], r["p50_ms"], b["p50_ms"], NOISE_MS * 3)
        if r["queries"] > b["queries"] * REGRESSION and r["queries"] - b["queries"] >= 3:
            bad.append(f"page {r['page']}: {r['queries']} queries, baseline {b['queries']}")
    return bad


def slim_pages(pages: list[dict]) -> list[dict]:
    return [{k: r[k] for k in ("page", "calls", "queries", "rows_scanned", "p50_ms", "p95_ms", "slowest_call")}
            for r in pages]


def report(now: dict) -> str:
    lines = [f"Load seed: " + ", ".join(f"{v:,} {k}" for k, v in now["counts"].items()), "",
             "| route | p50 ms | p95 ms | queries | N+1 | rows read | big seq scans |", "|---|---|---|---|---|---|---|"]
    for name, r in sorted(now["routes"].items(), key=lambda kv: -kv[1]["p95_ms"]):
        e = r.get("explain", {})
        lines.append(f"| {name} | {r['p50_ms']:.0f} | {r['p95_ms']:.0f} | {r['queries']} | "
                     f"{'x' + str(r['repeat']) if r['n_plus_one'] else ''} | {e.get('rows_scanned', '')} | "
                     f"{', '.join(e.get('big_seq_scans', []))} |")
    lines += ["", "| page | p50 ms | p95 ms | calls | queries | rows read | slowest call |", "|---|---|---|---|---|---|---|"]
    for r in now["pages"]:
        lines.append(f"| {r['page']} | {r['p50_ms']:.0f} | {r['p95_ms']:.0f} | {r['calls']} | {r['queries']} | "
                     f"{r['rows_scanned']:,} | `{r['slowest_call']}` |")
    return "\n".join(lines) + "\n"
