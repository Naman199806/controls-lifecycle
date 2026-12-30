# Capacity runbook: load test results and sizing

Brief 45, run on 2026-12-07. Harness: `tests/load/` (see its README to re-run). All data synthetic.

## What was tested

| | |
|---|---|
| Data | 10 tenants x 3 plants x 30 machines (900 machines), 100,900 devices (~110 per machine, one 300-device machine per tenant), one 5,000-item storeroom per plant (150,000 items). Seeded via `store` repositories in 150 s. 103 MB database after the ingest runs. |
| Box | One Windows 11 laptop, 20 logical CPUs: k6, the API and Postgres 16 (pgserver) on the same machine, loopback network. |
| API | `tests/load/serve.py`: real app, `APP_ENV=test`, `AI_PROVIDER=fake`, rate limiter off. 1 process (with 4 in-process job threads standing in for Celery workers) or N uvicorn processes for read-only runs. |
| Load (`k6/api.js`, RATE=1) | Arrival rates, per second: 20 list walks (plants, lines, machines, every device page), 20 get pairs (machine + device), 3 coverage (1 in 4 on the 300-device machine), 3 risk (300 devices), 10 verdict, 2 copilot, 5 cross-tenant probe sets. About **200 HTTP requests/s**. |
| Ingest (`k6/ingest.js`) | 10 VUs x 3 rounds: upload a 2,000-module L5X to a machine, poll the job until it finishes. |

## Results (final code: migration 0008 + matcher fix)

| Scenario | Target | Result | |
|---|---|---|---|
| list p95 (4 procs, 204 req/s) | < 300 ms | **19 ms** (p99 40 ms) | pass |
| get p95 (4 procs) | < 300 ms | **26 ms** | pass |
| coverage p95 (4 procs) | < 800 ms | **196 ms** (110 and 300 devices x 5,000 items) | pass |
| risk, 300 devices, p95 (4 procs) | < 800 ms | **65 ms** | pass |
| verdict p95 (4 procs) | < 300 ms | **26 ms** | pass |
| same mix at ~105 req/s on **1 process** | as above | list 49, get 61, coverage 259, risk 91, verdict 78 ms | pass |
| ingest job, 10 concurrent x 2,000 modules | < 30 s | **p95 13.6 s**, median 9.5 s, 30/30 succeeded | pass |
| error rate | < 0.1% | **0.00%** (4 procs); 0.02% with 8 procs, see keep-alive below | pass |
| cross-tenant results | 0 | **0** in every run (over 100,000 k6 checks in total); every cross-tenant probe got 404 | pass |

Serial cost of one request (no contention, after fixes): `GET /plants` 3.4 ms, devices page 5.7 ms,
device get 3.9 ms, coverage 75 ms (110 devices) / 89 ms (300), verdict 4 ms, risk-300 21 ms,
copilot (fake LLM) 12.6 ms.

### Before / after the fixes (same offered load, ~200 req/s, 1 API process, saturated)

| Step | Throughput | coverage p95 | Serial coverage (110 / 300 devices) |
|---|---|---|---|
| Baseline | 71 req/s | 4.83 s | 215 / 278 ms |
| + `0008` (parent, id) indexes | 90 req/s | 3.32 s | 115 / 178 ms |
| + matcher groups stock by base number | 127 req/s | 2.00 s | 75 / 89 ms |
| + 4 processes instead of 1 | 204 req/s (all offered) | 0.20 s | |

One Python process tops out around **125 req/s** of this mix; keep each process under ~100 req/s.

## Bottlenecks found

1. **Storeroom and device pages walked the wrong index (fixed: `db/migrations/0008`).** Keyset pages
   (`where storeroom_id = :r and id > :after order by id`) used the primary key across *every
   tenant's* rows and filtered: 5,385 rows thrown away per 201-row page, 6.4 ms -> 0.32 ms with
   `(storeroom_id, id)`. Coverage drains all 25 pages, so its cost grew with the total rows in the
   database, not with the storeroom. Device pages: bitmap scan + sort -> index scan with `(machine_id, id)`.
2. **`match_installed_base` was devices x items (fixed, `parser.inventory.storeroom`).** 1.5M comparisons
   for 300 x 5,000; 17% of all API CPU samples under load. Same rules and output (randomized
   equivalence test against the old loop); 49.7 ms -> 3.6 ms.
3. **Coverage still drains 25 pages of 200 (open).** After 1 and 2 it is ~1.5% of requests and ~a third of
   API CPU: 25 round trips plus mapping 5,000 rows. Fetching the storeroom in one query (or caching
   the grouped stock per storeroom) would roughly halve it. Not needed for the targets.
4. **API-key lookup runs on the event loop (open, measured, not fixed).** `require()` is async and
   calls `authenticate()` inline; for API keys that is a select + `last_used_at` update + commit on
   the loop thread (46 of 47 profile samples). Moving it to the threadpool gave no gain at 1 ms local
   DB latency, so it was not changed. With Supabase across a network (3 round trips at a few ms
   each), it will stall every request in the process; revisit when staging numbers exist.
5. **Uvicorn keep-alive (deploy setting).** With 8 processes, 6 copilot calls (0.02%) were reset: the
   client reused a connection exactly as uvicorn's 5 s idle timeout closed it. Behind a load
   balancer, set `--timeout-keep-alive` above the LB's idle timeout (e.g. 75 s behind a 60 s LB).
6. **DB connections per process.** Each API process holds two SQLAlchemy pools (routes + API-key
   store), default 5 + 10 overflow each: up to 30 connections per process. 8 processes can ask for
   240. Use a pooler (Supabase pgbouncer, transaction mode) or cap pools before scaling out.

Query plans checked with RLS on (`set role authenticated`): plants, lines, machines, device page,
device get, storeroom page. Only the two above needed indexes; plant/line/machine lists are
per-tenant tiny and stay so at 50 tenants.

## Not covered by this run

- Real network to Postgres/Redis (all loopback). Expect +1-5 ms per round trip; a tenant request
  makes 4-6 (begin, claims, role, query, commit).
- Celery + Redis: jobs ran on in-process threads sharing the API's GIL. Real workers are separate
  processes, so ingest numbers here are pessimistic for the API and realistic per job.
- Rate limiting (disabled), real LLM latency (fake provider), the web app.
- **API keys on RLS routes**: an API-key principal has no user, so `/plants`, `/machines/...`,
  coverage and `/machines/{id}/ingest` answer 403 to API keys. The scripts use per-tenant user
  JWTs there. See the PR's integration notes.

## Live values: disk, memory, backup and restore (brief 381, 2026-12-30)

Every number below is **measured** (M) or **worked out** (W) from a measurement. Synthetic sample data only.
Load: the reference plant of `docs/connect/collector.md`, one part count and one analog value a second for each
machine (172,800 values a machine a day), kept 30 days (the default raw setting).

### Measured: 600,000 values, 20 signals, Postgres 16, one Windows laptop

| | Before (`connection_signal`) | After (`connection_value`) |
|---|---|---|
| Bytes a value, as uploads leave it (M) | 340 (376 measured 338) | 108, of which index 32 |
| Bytes a value, freshly restored (M) | 253 | 103 |
| Upload of 600 values, p50 / p95 (M) | 65 / 209 ms | 44 / 84 ms |
| Read one hour (72,000 values) / all 600,000 (M) | 1.9 / 11.6 s | 1.0 / 8.5 s |
| Newest value of 20 signals (M) | 219 ms | 59 ms |
| Data-only dump, custom format (M) | 18.8 bytes a value, 3.0 s | 3.5 bytes a value, 1.6 s |
| Restore with indexes, one job (M) | 15.1 s | 6.0 s |

The aim was a third: 32% of the space as uploads leave it. After a restore the old indexes are rebuilt tight, so there
it is 41%. Only this table changes: the rest of the database is as sized above.

### 30 days of live values (W)

| | 10 machines | 60 machines | 200 machines |
|---|---|---|---|
| Values written a day | 1.7 M | 10.4 M | 34.6 M |
| Disk a day | 0.19 GB | 1.1 GB | 3.7 GB |
| Disk held | 5.6 GB (before: 18) | 34 GB (before: 106) | 112 GB (before: 353) |
| Disk to provision (held x 1.5 for indexes, vacuum and the rest) | 10 GB | 60 GB | 180 GB |
| Database memory (last hour of values hot, plus the rest of the app) | 2 GB | 4 GB | 8 GB |
| Backup size, compressed | 0.2 GB | 1.1 GB | 3.6 GB |
| Backup time, one job | 2 min | 14 min | 46 min |
| Restore time, one job | 9 min | 52 min | 3 h |

Backup size and the times are scaled linearly from the 600,000-value run. Sample values compress better than a real
analog signal, so treat the backup size as the low end. Memory was not measured. Measure again on the real server
before the 60-machine step.

### Moving the values written before (once, after the upgrade)

A new install writes the narrow rows from the start. A server that already holds values keeps writing the old table
until the move is started, so the previous release can still be put back. Old and new rows are read together.

1. Upgrade (migration 0381 adds tables only; no row is touched). Run with it until you will not roll back.
2. `python -m worker.move_values` on the worker host. It first switches uploads to the new table, then moves one signal
   at a time, 5,000 values a transaction. **From here the previous release does not see new values.**
3. Stop it at any time (Ctrl+C, or `--minutes 60`); run it again to go on. `--pause 0.2` gives the database more room.
   It ends with `"connections_left": 0`.

About 21,000 values a second on the laptop (M): 40 minutes for 10 machines, 4 hours for 60, 14 hours for 200 (W).

**Disk while moving (W):** the old table's files do not shrink as rows leave it, so plan for the old size plus the new
one (60 machines: 106 + 34 GB) until a later release drops `connection_signal`. If the disk cannot take that, run
`python -m worker.move_values --minutes 0`: it only switches the uploads, the daily job empties the old table over the
raw setting, and the move afterwards has almost nothing left to do.

## Recommended sizes

Work from 1 API process ~= 1 vCPU ~= 100 req/s of this mix, and ~2 s of worker CPU per 2,000-module
ingest (the job itself, with no queueing).

| | Pilot: 1 tenant, 1-3 plants (~10k devices) | 50 tenants (~500k devices, ~750k storeroom rows) |
|---|---|---|
| Expected load | < 5 req/s at peak; a few ingests a day | ~50-150 req/s at peak; bursts of 10+ concurrent ingests |
| API | 1 instance, 1 vCPU / 1 GB, 2 uvicorn processes | 2-3 instances (HA), 2 vCPU / 2 GB each, 2 processes per instance; autoscale on p95 > 200 ms or CPU > 60% |
| Worker | 1 instance, 1 vCPU / 1 GB, concurrency 2 | 2 instances, 2 vCPU / 2 GB, concurrency 4 (10 concurrent 2,000-module ingests -> p95 ~14 s) |
| Postgres | Supabase small (2 GB RAM); data < 50 MB | Supabase medium (4 GB RAM, 2+ vCPU); data ~0.5-1 GB fits in cache. Pooler on (transaction mode), 60-100 connections |
| Redis | smallest managed (256 MB) | 1 GB managed |

Re-run `tests/load` against staging before the 50-tenant step: the numbers above come from a
single laptop over loopback, and the open items 3, 4 and 6 above are the first places to look.
