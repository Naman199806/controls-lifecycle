# Real-stack tests: database tests and the browser on the real API

Two CI jobs run against a real Postgres. Both skip draft PRs.

| Job | What runs | Where it's defined |
|---|---|---|
| `e2e` | Every `tests/e2e` module, including about 40 DB scenarios that used to skip. Migrations are applied in order on an empty database. Also runs `tests/stack` and the API's Postgres route tests (`test_pilot_week_db`, `test_day_one_routes_db`). | `.github/workflows/ci.yml` |
| `stack` | Postgres, the API with inline jobs (the worker code runs in the API process), the web app built against them, and the Playwright specs in `tests/browser/specs/stack/` | `tests/stack/stack.py` |

The `stack` specs follow one story:

1. Sign in as the seeded demo owner.
2. Upload a small stop log for Line 2.
3. See its stops on the line's KPIs page.
4. Open an incident on the Filler and add a note.
5. Open the KPI check page.

`z-from-zero.stack.ts` (brief 325) is the other story: a pilot's first day, by clicking, from no company at all.
Its two people (`NEWCOMERS` in `tests/stack/people.py`) have a sign-in and nothing else, and it uploads the sample
plant that `stack.py` writes to `tests/stack/out/sample_plant`. It needs a database where they have no company yet.
The counts it takes are in [docs/pilot/first-day.md](../pilot/first-day.md).

The job has a 10-minute limit.

## How the parts fit

- **One database per test module.** When `STORE_TEST_DATABASE_URL` is set, `tests/e2e/conftest.py` creates an empty database for each test module on that server. The module's own `engine` fixture migrates that database. The conftest drops it when the module finishes. This means a module never sees another module's tables or rows, so the "passes only on a fresh database" failures and the `DuplicateTable` errors are gone. To run every module against the given database instead, set `STORE_TEST_SHARED_DB=1`.
- **Migrations.** `python tests/stack/stack.py db` does the same work as `infra/migrate/migrate.sh`, in Python so it also works on Windows without `psql`. It applies the local Supabase shim, then each `db/migrations/*.sql` in filename order, each in its own transaction, recording each one in `schema_migrations`. Then it applies the grants. After that it seeds the demo tenant with `scripts/seed_demo.py`. Running it twice changes nothing.
- **Sign-in.** Supabase Auth can't run on a CI runner without the whole Supabase stack. `tests/stack/fake_auth.py` stands in for the part of the Supabase Auth API that the web app uses:
  - the magic link
  - the PKCE code exchange
  - `/user`
  - refresh

  It knows exactly one user, `demo.owner@lakeside-bottling.example`. That user is the seeded owner of the demo tenant, with the same `app_metadata` (`tenant_id`, `scopes`) a real Racklore user carries. The API checks every JWT for real. The HS256 secret is generated fresh on each run and is never written to disk. The test "mailbox" (`GET /_test/magic-link?email=`) hands the spec the link.
- **Ports.** Web on `localhost:3166` (Next redirects to `localhost`, so the session cookie must live there), API on `127.0.0.1:8166`, auth on `127.0.0.1:9166`. Change them with `--web-port`, `--api-port` and `--auth-port`. Never use port 3100: other workspaces' mock servers use it.

## Run it locally

You need Python 3.12 with the e2e requirements installed (`pip install -r tests/e2e/requirements.txt`), and Node 22. Also run `npm ci` in `apps/web` and in `tests/browser`, then `npx playwright install chromium`. Run every command from the repo root.

### Linux (or macOS) with Docker

```sh
docker run -d --name racklore-pg -e POSTGRES_PASSWORD=postgres -p 5432:5432 pgvector/pgvector:pg16

# DB tests: one fresh database per module, made on this server
STORE_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres pytest -q tests/e2e tests/stack

# the stack: migrate + seed, start auth + API + web, run the browser specs, stop everything
docker exec racklore-pg createdb -U postgres stack
python tests/stack/stack.py run --database-url postgresql://postgres:postgres@localhost:5432/stack
```

### Windows, with no Docker

`pgserver` is a pip package that ships Postgres 16 with pgvector.

1. Install it with `py -3.12 -m pip install pgserver`.
2. `pgserver` doesn't include `pgcrypto`. The migrations only need `gen_random_uuid()`, which core Postgres already provides, so an empty stub is enough. Create a stub `pgcrypto.control` (and an empty `pgcrypto--1.3.sql`) in `.venv/Lib/site-packages/pgserver/pginstall/share/postgresql/extension/`.

```powershell
# start a server (keep this window open); it prints the URL, e.g. postgresql://postgres:@127.0.0.1:64992/postgres
.venv\Scripts\python -c "import pgserver, time; s = pgserver.get_server('C:/pgdata-racklore', cleanup_mode=None); print(s.get_uri()); s.psql('create database stack;'); time.sleep(10**9)"

# in another window
$env:STORE_TEST_DATABASE_URL = "postgresql://postgres:@127.0.0.1:<port>/postgres"
.venv\Scripts\python -m pytest -q tests/e2e tests/stack
.venv\Scripts\python tests/stack/stack.py run --database-url postgresql://postgres:@127.0.0.1:<port>/stack
```

On a shared 8 GB machine, run one of these at a time. The browser specs always run with `--workers=1`.

### Useful variants

- `stack.py up --database-url …` starts auth, the API and the web app and keeps them running until you press Ctrl-C. Run the specs yourself from `tests/browser` with `npx playwright test -c specs/stack/playwright.config.ts --workers=1 --headed`.
- `--skip-build` reuses the last stack build in `apps/web/.next`. Don't use it after a mock build: those builds have no API URL baked in.
- `--skip-db` skips migrating and seeding, for a database you already prepared.
- `stack.py run … --grep incident`: any extra arguments go straight to Playwright.

## When it fails

- `tests/stack/out/api.log` and `tests/stack/out/web.log` hold the server logs. The API log is JSON lines, so grep it for the `request_id` shown in the web app's error notice. In CI, these logs, the Playwright traces and the screenshots are uploaded as the `stack-logs` artifact.
- `permission denied for table users`: something inserted into `auth.users` as `service_role`. Insert as the connecting role instead (see `scripts/seed_demo.py::_resolve_owner`).
- `DuplicateTable` or leftover rows in an e2e module: the module created its own engine from a URL it read before `tests/e2e/conftest.py` switched databases. Read `STORE_TEST_DATABASE_URL` inside a fixture, never at import time.
- The sign-in link sends you back to `/login` with "The sign-in link is invalid or has expired": every link works once. Ask for a new one.
