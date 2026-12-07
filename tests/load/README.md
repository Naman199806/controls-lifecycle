# Load and scale test (brief 45)

Results and sizing live in `docs/runbooks/capacity.md`. This folder is the harness.

| File | What |
|---|---|
| `localdb.py` | Start a local Postgres 16 + pgvector (`pgserver`, no Docker) or use any URL; apply the shim + migrations like `infra/migrate`. |
| `datagen.py` | 10 tenants x 3 plants x 30 machines x ~110 devices (~100k), one 5,000-item storeroom per plant, via `store` repositories. Writes `out/manifest.json` and the request bodies. |
| `serve.py` | The API in one process with the worker's real tasks on a thread pool (no Redis needed). |
| `k6/api.js` | Lists (paginated), gets, coverage, 300-device risk, verdict, copilot (`AI_PROVIDER=fake`), cross-tenant probes. |
| `k6/ingest.js` | 10 concurrent 2,000-module L5X uploads via jobs, polled to completion. |
| `tests/` | Unit tests for the generator (DB part needs `STORE_TEST_DATABASE_URL`). |

## Run

```bash
pip install pgserver                      # only for the local-Postgres path; or use `make up`
python -m tests.load.localdb --start      # prints DATABASE_URL (port is chosen by pgserver)
# a fresh database: create one (e.g. `loadtest`) and migrate it
python -m tests.load.localdb --database-url postgresql://postgres:@127.0.0.1:<port>/loadtest
python -m tests.load.datagen --database-url postgresql://postgres:@127.0.0.1:<port>/loadtest   # ~10 min
python -m tests.load.serve   --database-url postgresql://postgres:@127.0.0.1:<port>/loadtest --job-workers 4

cd tests/load/k6
k6 run --summary-export ../out/api.json api.js                # RATE=2 doubles every arrival rate
k6 run --summary-export ../out/ingest.json ingest.js
```

All data is synthetic. `out/` holds load-test-only credentials for a throwaway database and is
git-ignored. `serve.py` sets `APP_ENV=test`, `AI_PROVIDER=fake`, a load-test JWT secret and
`RATE_LIMIT_PER_MIN=0`; never point it at a real database.

## Auth used by the scripts

RLS-backed routes (`/plants`, `/lines`, `/machines`, `/devices`, coverage, machine ingest) run with a
per-tenant **user JWT**: an API key principal carries no user, so those routes answer 403 to API keys
today (see the PR's integration notes). Stateless routes (`/verdict`, `/risk/devices`,
`/copilot/ask`, `/jobs/{id}`) run with the tenant's **API key**.

## Tenant isolation

Every list/get response is checked against the tenant's own ids from the manifest; `probes` asks for
other tenants' machines, devices, lines and coverage and expects 404; the ingest script asks for each
job's status with another tenant's key and expects 404. Any miss increments `cross_tenant_results`,
whose threshold is `count==0`.
