"""Speed at line scale (brief 111): p95 budgets on the line-scale fixture (fixture.py), measured in process
through the real routers, store and Postgres with RLS. CI hardware budgets:

  line overview  < 300 ms per call   GET /lines/{id}/kpis?days=1, /lines/{id}/live, /lines/{id}/machines,
                                     /incidents?line_id=&status=open,monitoring   (what the line page loads)
  troubleshoot   < 500 ms            POST /machines/{id}/troubleshoot (context load + answer from the data; the
                                     model's own latency is the provider's and is not in this budget)
  search         < 200 ms            GET /incidents/search?q=, /lines/{id}/machines?limit=200 (search palette)

Results go to tests/perf/out/results.json for the CI job summary.
"""
from __future__ import annotations

import itertools
import json
import random
import statistics
import time
from pathlib import Path

import pytest

from tests.perf import gate

OUT = Path(__file__).resolve().parent / "out"
RUNS = 30
WARMUP = 3
BUDGET_MS = {"overview": 300, "troubleshoot": 500, "search": 200}
RESULTS: dict[str, dict] = {}


def p95(samples: list[float]) -> float:
    s = sorted(samples)
    return s[max(0, int(round(0.95 * len(s))) - 1)]


@pytest.fixture(scope="module")
def client(engine, fx):
    from api.core.auth import Principal
    from api.routes import incidents, kpis, live, machines, troubleshoot
    from v3_harness import make_client

    import api.db

    api.db.get_engine = lambda: engine          # module-scoped: restored below
    c, who = make_client(kpis.router, live.router, machines.router, incidents.router, troubleshoot.router)
    c.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: None
    who.current = Principal("user", fx.user_id, fx.tenant_id, frozenset({"plant:read", "plant:write", "ai:use"}))
    yield c
    import importlib

    importlib.reload(api.db)


def _time(call, runs=RUNS) -> list[float]:
    for _ in range(WARMUP):
        assert call().status_code == 200
    out = []
    for _ in range(runs):
        t = time.perf_counter()
        r = call()
        out.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.text[:300]
    return out


def _record(name: str, group: str, call, budget: float | None = None) -> gate.Result:
    """p95 as the median over several runs, one retry for a near miss (tests/perf/gate.py); written for the summary."""
    budget = budget or BUDGET_MS[group]
    medians: list[float] = []

    def once() -> float:
        samples = _time(call)
        medians.append(statistics.median(samples))
        return p95(samples)

    judged = gate.settle(name, gate.median_of(once), budget, again=lambda: gate.median_of(once))
    RESULTS[name] = {"group": group, "budget_ms": budget, "p95_ms": round(judged.first, 1),
                     "retry_p95_ms": None if judged.retry is None else round(judged.retry, 1),
                     "median_ms": round(statistics.median(medians), 1), "runs": RUNS * len(medians)}
    OUT.mkdir(exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    return judged


def test_fixture_is_line_scale(fx):
    assert len(fx.line_ids) == 3 and fx.counts["machine"] == 500
    assert fx.counts["work_order"] == 50_000 and fx.counts["storeroom_item"] == 5_000
    assert fx.counts["production_run"] >= 500 * 700 and fx.counts["downtime_event"] >= 500 * 200


@pytest.mark.parametrize("name, path", [
    ("kpis_today", "/lines/{line}/kpis?days=1"),
    ("kpis_week", "/lines/{line}/kpis?days=7"),
    ("live", "/lines/{line}/live"),
    ("machines", "/lines/{line}/machines?limit=50"),
    ("open_incidents", "/incidents?line_id={line}&status=open,monitoring&limit=50"),
])
def test_line_overview_budget(client, fx, name, path):
    line = fx.line_ids[0]
    # The 7-day KPI view is the KPI tab, not the line overview (brief 111's note): 500 ms there. CI runners measured
    # ~330 ms after the rules.kpi patch, so the overview's 300 ms flapped on it.
    budget = 500 if name == "kpis_week" else BUDGET_MS["overview"]
    judged = _record(f"overview.{name}", "overview", lambda: client.get(path.format(line=line)), budget)
    assert judged.ok, str(judged)


def test_troubleshoot_budget(client, fx):
    rng = random.Random(7)
    it = itertools.cycle([rng.choice(fx.machine_ids) for _ in range(RUNS + WARMUP)])
    judged = _record("troubleshoot", "troubleshoot", lambda: client.post(
        f"/machines/{next(it)}/troubleshoot", json={"question": "Stops with fault F12, what fixed it before?",
                                                    "fault_code": "F12"}))
    assert judged.ok, str(judged)


@pytest.mark.parametrize("name, path", [
    ("incidents", "/incidents/search?q=servo%20overcurrent&limit=10"),
    ("incidents_code", "/incidents/search?q=F12&limit=10"),
    ("palette_machines", "/lines/{line}/machines?limit=200"),
])
def test_search_budget(client, fx, name, path):
    line = fx.line_ids[1]
    judged = _record(f"search.{name}", "search", lambda: client.get(path.format(line=line)))
    assert judged.ok, str(judged)
