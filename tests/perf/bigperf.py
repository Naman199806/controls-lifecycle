"""Measure the pages of brief 220 against the big plant: which calls each page makes, how long they take, how many
queries they run and how many rows Postgres reads for them.

A "page" is the list of API calls the web app makes to show it (read from apps/web; see PAGES). One page sample is
those calls one after another, through the real app, store and Postgres with RLS. A browser runs several at once, so
this is an upper bound for the server's share of the page; rendering and network are not in it.
"""
from __future__ import annotations

import json
import os
import statistics
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import event

from tests.perf import gate

PAGE_BUDGET_MS = {"line home": 800, "plant overview": 1200, "tickets list": 600, "machine page": 800,
                  "weekly review": 1500, "search": 400}
CALL_BUDGET_MS = 300          # API list endpoints, per page of results
TOLERANCE = 1.2               # CI fails when a budget is exceeded by more than 20%


def p(samples: list[float], q: float) -> float:
    s = sorted(samples)
    return s[max(0, int(round(q * len(s))) - 1)]


class Client:
    """The real API app, signed in as the big plant's owner."""

    def __init__(self, engine, big):
        from fastapi.testclient import TestClient

        import api.db
        from api.core.settings import get_settings
        from api.core.auth import ROUTE_SCOPES, Authenticator, Principal, get_authenticator
        from api.main import create_app

        principal = Principal("user", big.user_id, big.tenant_id,
                              frozenset(x for x in ROUTE_SCOPES if not x.startswith("oem:")))

        class SignedIn(Authenticator):
            def __init__(self):
                pass

            def authenticate(self, request):
                return principal

        self.engine, self.big = engine, big
        self._env = {k: os.environ.get(k) for k in ("DATABASE_URL", "RATE_LIMIT_PER_MIN")}
        os.environ["DATABASE_URL"] = engine.url.render_as_string(hide_password=False)   # routes that ask settings
        os.environ["RATE_LIMIT_PER_MIN"] = "0"
        get_settings.cache_clear()
        self._restore = api.db.get_engine
        api.db.get_engine = lambda: engine
        app = create_app()
        app.dependency_overrides[get_authenticator] = SignedIn
        self.http = TestClient(app, raise_server_exceptions=False)
        self.statements: list[tuple[str, Any]] = []

    def close(self) -> None:
        import api.db
        from api.core.settings import get_settings

        api.db.get_engine = self._restore
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        get_settings.cache_clear()

    def get(self, path: str):
        r = self.http.get(path)
        assert r.status_code == 200, f"{path}: {r.status_code} {r.text[:300]}"
        return r

    def all_pages(self, path: str, max_pages: int = 50) -> list[str]:
        """The paths the web's cursor-following loop requests for ``path``."""
        paths, cursor = [], None
        for _ in range(max_pages):
            full = path + (f"&cursor={cursor}" if cursor else "")
            paths.append(full)
            cursor = self.get(full).json().get("next_cursor")
            if not cursor:
                break
        return paths

    @contextmanager
    def capture(self):
        self.statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            self.statements.append((statement, parameters))

        event.listen(self.engine, "before_cursor_execute", record)
        try:
            yield self.statements
        finally:
            event.remove(self.engine, "before_cursor_execute", record)

    def rows_scanned(self, statements) -> int:
        """Rows Postgres read for the SELECTs of one call: EXPLAIN ANALYZE under the same RLS, summing what every
        table and index scan returned plus what it read and threw away."""
        from store import tenant_session

        total = 0
        with tenant_session(self.engine, self.big.tenant_id, self.big.user_id) as s:
            for statement, parameters in statements:
                head = statement.lstrip().lower()
                if not head.startswith(("select", "with")) or "set_config" in head or "insert " in head:
                    continue
                plan = s.conn.exec_driver_sql("explain (analyze, format json) " + statement, parameters).scalar_one()
                plan = json.loads(plan) if isinstance(plan, str) else plan
                total += _scanned(plan[0]["Plan"])
        return total


def _scanned(node: dict) -> int:
    own = 0
    if "Scan" in node["Node Type"] and ("Relation Name" in node or "Index Name" in node):
        own = (node.get("Actual Rows", 0) + node.get("Rows Removed by Filter", 0)
               + node.get("Rows Removed by Index Recheck", 0)) * node.get("Actual Loops", 1)
    return int(own) + sum(_scanned(c) for c in node.get("Plans", []))


# ---- what each page asks for --------------------------------------------------------------------

Load = tuple[list[str], list[str]]     # (calls the page waits for, calls made after it shows)


def _day_start() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")


SHELL = ["/tenants/me", "/me/profile", "/focus", "/review/pending?limit=50&kind=all", "/alerts/unread-count",
         "/bulletin-alerts?status=open&limit=100", "/alerts?limit=50", "/me/inbox"]


def _hierarchy(c: Client, plant: str) -> list[str]:
    """getLine / context bar: the plants list, then the plant's lines."""
    return ["/plants?limit=200", f"/plants/{plant}/lines?limit=200"]


def _tickets(c: Client, plant: str) -> tuple[str, list[str]]:
    """The ticket list: the newest page shows at once; the web then follows the cursor (at most 5 pages)."""
    first, *rest = c.all_pages(f"/plants/{plant}/tickets?limit=200", max_pages=5)
    return first, rest


def line_home(c: Client) -> Load:
    b = c.big
    plant, line = b.plant_ids[0], b.line_ids[0]
    machines = b.machine_ids[0::30]
    book = c.get(f"/lines/{line}/book").json()
    first, rest = _tickets(c, plant)
    blocking = [*SHELL, *_hierarchy(c, plant), f"/plants/{plant}", f"/lines/{line}/machines?limit=200",
                f"/focus/home?line_id={line}", f"/lines/{line}/live?params=0&day_start={_day_start()}",
                f"/incidents/actions/open?machine_id={machines[0]}", f"/lines/{line}/setup",
                f"/lines/{line}/stop-reasons/coverage?days=7", f"/lines/{line}/book",
                f"/book/pages/{book['id']}/key-facts", first, "/ticket-notices?limit=100"]
    # loaded after the answer: the closed "Details" section and the older tickets
    later = [f"/lines/{line}/cockpit", f"/lines/{line}/what-changed", f"/lines/{line}/problem-solving",
             *[f"/machines/{m}/devices?limit=200" for m in machines], *rest]
    return blocking, later


def plant_overview(c: Client) -> Load:
    b = c.big
    plant = b.plant_ids[0]
    lines = b.line_ids[0::3]
    return [*SHELL, "/plants?limit=200", f"/plants/{plant}", f"/plants/{plant}/lines?limit=200",
            *[f"/lines/{x}/machines?limit=200" for x in lines], *c.all_pages(f"/plants/{plant}/devices?limit=500")], []


def tickets_list(c: Client) -> Load:
    first, rest = _tickets(c, c.big.plant_ids[0])
    return [*SHELL, "/plants?limit=200", first, "/ticket-notices?limit=100"], rest


def machine_page(c: Client) -> Load:
    b = c.big
    plant, line, machine = b.plant_ids[0], b.line_ids[0], b.machine_ids[0]
    book = c.get(f"/machines/{machine}/book").json()
    return [*SHELL, f"/machines/{machine}", *_hierarchy(c, plant), f"/plants/{plant}",
            f"/lines/{line}/machines?limit=200", f"/lines/{line}/live?params=0&day_start={_day_start()}",
            f"/incidents?machine_id={machine}&limit=200", f"/machines/{machine}/work-orders?limit=100",
            f"/lines/{line}/pm/tasks?limit=200", f"/incidents/actions/open?machine_id={machine}",
            f"/machines/{machine}/book", f"/book/pages/{book['id']}/key-facts", f"/machines/{machine}/risk",
            f"/machines/{machine}/line-main", f"/machines/{machine}/fault-codes/proposals?status=proposed&limit=500",
            f"/machines/{machine}/process/parameters?limit=500"], []


def weekly_review(c: Client) -> Load:
    plant, line = c.big.plant_ids[0], c.big.line_ids[0]
    return [*SHELL, *_hierarchy(c, plant), f"/plants/{plant}", f"/lines/{line}/weekly-review"], []


def search(c: Client) -> Load:
    """What the command palette loads when first opened (apps/web/features/search/load.ts)."""
    return ["/search/index", "/incidents?limit=200"], []


PAGES: dict[str, Callable[[Client], Load]] = {
    "line home": line_home, "plant overview": plant_overview, "tickets list": tickets_list,
    "machine page": machine_page, "weekly review": weekly_review, "search": search,
}


# ---- measuring ----------------------------------------------------------------------------------

def _name(path: str, big) -> str:
    """The route with ids replaced, so calls to 100 machines are one row of the table."""
    out = path
    for label, ids in (("{plant}", big.plant_ids), ("{line}", big.line_ids), ("{machine}", big.machine_ids)):
        for i in ids:
            out = out.replace(i, label)
    parts = out.split("?")[0].split("/")
    return "/".join("{id}" if len(s) == 36 and s.count("-") == 4 else s for s in parts)


def _is_list(body: Any) -> bool:
    return isinstance(body, list) or (isinstance(body, dict) and "items" in body)


def measure(c: Client, page: str, runs: int, warmup: int = 2) -> dict[str, Any]:
    blocking, later = PAGES[page](c)
    every = [*blocking, *later]
    queries = scanned = 0
    lists: set[str] = set()
    for path in dict.fromkeys(every):                     # one profiled pass, not timed
        with c.capture() as statements:
            body = c.get(path).json()
        if _is_list(body):
            lists.add(_name(path, c.big))
        n = blocking.count(path)                          # the table's counts are what the page waits for
        if n:
            queries += n * sum(1 for s, _ in statements if "set_config" not in s and not s.lower().startswith("set "))
            scanned += n * c.rows_scanned(list(statements))
    for _ in range(warmup):
        for path in every:
            c.get(path)
    totals: list[float] = []
    per_call: dict[str, list[float]] = {}
    for _ in range(runs):
        total = 0.0
        for i, path in enumerate(every):
            t = time.perf_counter()
            c.get(path)
            ms = (time.perf_counter() - t) * 1000
            if i < len(blocking):
                total += ms
            per_call.setdefault(_name(path, c.big), []).append(ms)
        totals.append(total)
    slowest = max({_name(x, c.big) for x in blocking}, key=lambda k: p(per_call[k], 0.95))
    return {"page": page, "budget_ms": PAGE_BUDGET_MS[page], "calls": len(blocking), "calls_after": len(later),
            "queries": queries, "rows_scanned": scanned, "p50_ms": round(statistics.median(totals), 1),
            "p95_ms": round(p(totals, 0.95), 1), "slowest_call": slowest,
            "endpoints": {k: {"p50_ms": round(statistics.median(v), 1), "p95_ms": round(p(v, 0.95), 1),
                              "list": k in lists} for k, v in per_call.items()}}


def median_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """One result from several measurements of a page: every timing is the median; counts come from the first."""
    def mid(values: list[float]) -> float:
        return round(statistics.median(values), 1)

    first = results[0]
    endpoints = {k: {**v, "p50_ms": mid([r["endpoints"][k]["p50_ms"] for r in results]),
                     "p95_ms": mid([r["endpoints"][k]["p95_ms"] for r in results])}
                 for k, v in first["endpoints"].items()}
    return {**first, "p50_ms": mid([r["p50_ms"] for r in results]), "p95_ms": mid([r["p95_ms"] for r in results]),
            "endpoints": endpoints}


def measure_median(c: Client, page: str, runs: int) -> dict[str, Any]:
    return median_results([measure(c, page, runs) for _ in range(gate.RUNS)])


def table(results: list[dict[str, Any]], counts: dict[str, int]) -> str:
    lines = ["| page | budget p95 | p50 | p95 | API calls (after) | queries | rows scanned | slowest call |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['page']} | {r['budget_ms']} ms | {r['p50_ms']:.0f} | {r['p95_ms']:.0f} | {r['calls']} ({r['calls_after']}) | "
                     f"{r['queries']} | {r['rows_scanned']:,} | `{r['slowest_call']}` "
                     f"{r['endpoints'][r['slowest_call']]['p95_ms']:.0f} ms |")
    endpoints: dict[str, dict] = {}
    for r in results:
        for k, v in r["endpoints"].items():
            if k not in endpoints or v["p95_ms"] > endpoints[k]["p95_ms"]:
                endpoints[k] = v
    lines += ["", f"Endpoints over {CALL_BUDGET_MS // 3} ms p95 (budget {CALL_BUDGET_MS} ms per list page):", "",
              "| endpoint | p50 | p95 |", "|---|---|---|"]
    lines += [f"| `{k}` | {v['p50_ms']:.0f} | {v['p95_ms']:.0f} |"
              for k, v in sorted(endpoints.items(), key=lambda kv: -kv[1]["p95_ms"]) if v["p95_ms"] > CALL_BUDGET_MS / 3]
    lines += ["", "Data: " + ", ".join(f"{v:,} {k}" for k, v in counts.items())]
    return "\n".join(lines) + "\n"
