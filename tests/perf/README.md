# How a timing is judged (brief 320)

Every budget here and in the browser perf specs: the value is the median of several runs (`gate.py`,
`tests/browser/fixtures/perf-gate.ts`). Over the limit by 20% or less, it is measured once more, both are printed and
the second decides; further over, it fails at once. Budgets are never raised to get green.

# Speed at line scale (brief 111)

A plant's real data, synthetic: **1 plant, 3 lines, 500 machines, 50,000 work orders, 5,000 storeroom parts,
2 years of KPIs** (one production run per machine per day = 365,000 runs; ~2 stops per machine per week =
104,000 downtime events) and 5,000 resolved incidents. `fixture.py` seeds it with set-based SQL in ~25 s.

| Budget (p95, CI hardware) | Calls measured | Last local run (p95) |
|---|---|---|
| Line overview < 300 ms | `GET /lines/{id}/kpis?days=1`, `/lines/{id}/live`, `/lines/{id}/machines`, `/incidents?line_id=&status=open,monitoring` | 130–210, 77–90, 14, 12 ms |
| Troubleshoot < 500 ms | `POST /machines/{id}/troubleshoot` (context load + data answer; model latency excluded) | 39–58 ms |
| Search < 200 ms | `GET /incidents/search?q=` (text and fault code), `/lines/{id}/machines?limit=200` (palette) | 20–31, 18–25, 24–27 ms |

Measured in process (TestClient -> routers -> store -> Postgres with RLS), 3 warm-up calls then 30 timed calls
each. Results: `tests/perf/out/results.json` (git-ignored).

## Finding: the KPI tab's 7-day view

`GET /lines/{id}/kpis?days=7` takes ~900 ms p95. It is not SQL (both queries use the 0019 indexes, ~100 ms
together); it is `rules.kpi.oee`, which checks every stop against every production period
(O(periods x stops), ~20 M calls for one line-week). `proposed/rules-kpi-index-stops.patch` indexes stops by
machine first; verified on this fixture: identical report, rules time 569 -> 150 ms. `rules` is outside brief
111, so the test is marked `xfail` with that reason until the patch lands. The overview itself loads `days=1`.

No new database indexes: every query above already used an index on this fixture (EXPLAIN in the PR).

## Run

```bash
python -m tests.load.localdb --start                      # pgserver Postgres, no Docker; or any throwaway DB
PERF_DATABASE_URL=postgresql://postgres:@127.0.0.1:<port>/perf python -m pytest tests/perf -q
```

Without `PERF_DATABASE_URL` the tests skip. Never point it at a real database: it creates a tenant.

## CI job (`perf` in `.github/workflows/ci.yml`, added in brief 112)

```yaml
  perf:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: pgvector/pgvector:pg16
        env: { POSTGRES_PASSWORD: postgres }
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U postgres" --health-interval 5s --health-timeout 5s --health-retries 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install -e packages/parser -e packages/rules -e packages/ai -e packages/jobqueue -e packages/store -e packages/cad -e "services/api[dev]" -e services/worker
      - run: python -m pytest tests/perf -q
        env: { PERF_DATABASE_URL: "postgresql://postgres:postgres@localhost:5432/postgres" }
      - if: always()
        run: cat tests/perf/out/results.json >> "$GITHUB_STEP_SUMMARY"
```

# A year of data (brief 220)

`services/plantsim/src/plantsim/bigplant.py` writes one synthetic company: 3 plants, 30 lines, 300 machines and a year of
stops (~200k), hourly production rows (~2.6M), tickets (50k) with comments, work orders (5k), incidents and line book
history. Signals are stored as the API stores them: stops, hourly counts per machine, and the last day's raw readings
(one a minute). `test_big_plant.py` measures the six pages of the brief and checks that the two bulk endpoints return
exactly what the per-machine calls did.

```bash
BIG_PERF_DATABASE_URL=postgresql://.../perf_big BIG_PERF_SCALE=0.1 python -m pytest tests/perf/test_big_plant.py -q
```

`BIG_PERF_SCALE` shortens the history (at least 42 days); CI (`.github/workflows/perf.yml`) runs 1.0. A budget fails
when it is exceeded by more than 20%. A page's time is the calls it waits for, run one after another (an upper bound
for the server's share; no network or rendering). Calls made after the page shows are timed but not added.

# Fast under load (brief 274)

`loadseed.py` writes one company at the size of a big plant: **4 plants, 40 lines, 400 machines, 200 people, 200k stops,
20k tickets** (full size; it reuses the set-based SQL of `plantsim.bigplant`). `loadperf.py` measures **30 routes**
(p50/p95, SQL statements per request, N+1 flag) and EXPLAINs the slowest ten (rows read, big sequential scans), plus
**10 pages** (the calls each waits for). `test_load.py` checks the targets (route p95 < 300 ms, page < 2 s, +20% for
slower hardware), no N+1 (one statement shape 8+ times in a request; the cheap `select 1 from <table>` visibility checks
don't count) and the gate: **median time (the p95 of 20 runs jumps by half on a shared machine; p95 has its own target check) or query count more than 25% worse than `baseline.json` fails**. It also asserts that
the batched reads return what the per-item calls did.

```bash
# laptop (8 GB): the small seed, ~1 minute. Scale 0.1 = 42 days of history, 8 days of hourly production rows.
LOAD_PERF_DATABASE_URL=postgresql://.../perf_load LOAD_PERF_SCALE=0.1 python -m pytest tests/perf/test_load.py -q
# refresh the baseline after an honest change (same scale as CI, 0.1):  LOAD_PERF_UPDATE_BASELINE=1
# CI nightly / manual: LOAD_PERF_SCALE=1.0 (the full seed). Job: .github/workflows/perf-load.yml
```

**Full scale on a pull request (brief 327):** `scale.py` lists the files (the KPI, weekly review, what-changed and
cockpit routes, what they read, the rules behind them, migrations) that make the pull request run 1.0 instead of 0.1.
**Nightly failures:** `nightly_issue.py` opens, or comments on, one GitHub issue ("Nightly run failing on main") with
the numbers; the load, chaos and flake hunt workflows call it on `main`.

Results are in `tests/perf/out/load.md` (git-ignored). `baseline.json` was recorded on a laptop; the first CI run's
`load-perf` artifact is the number to commit if CI hardware differs much (query counts are hardware independent).

## What the first measurement found (scale 0.1, p95 before -> after)

| route | before | after | cause and fix |
|---|---|---|---|
| `/search/index` | 381 ms, 128 queries (x40 repeats) | ~100-250 ms, 10 queries | one machines query per line and one fault-code query per machine; now `search_index.machines_for_lines` and `faults_for_machines` |
| `/lines/{id}/what-changed` | 298 ms, 33 queries | ~116 ms, 14 | one work-order list per machine; now `search_index.part_orders_for_machines` |
| `/lines/{id}/cockpit` | 365 ms, 62 queries | ~240-380 ms, 48 | line health read devices per machine (now one query), storeroom pages of 200 (now 500), and every OEE scanned all stops (now only the ones touching its window) |
| `/lines/{id}/kpis?days=7` | 334 ms | ~180-310 ms | dominated by `rules.kpi._scan` (see integration notes) |

**Baseline changed on 2026-12-28.** Focus home (18 to 80 ms on the CI runner) and stop coverage (5 to 7 queries) use the one downtime
number since #433 to #446: they read the stops and the repairs of the week and of the weeks compared with it. The work does not grow
with the plant's history. The line KPI page went from 19 to 10 queries (risk scores are read at once).
