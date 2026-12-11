# 166 Real-stack tests: API, worker and Postgres together in CI

Why (goal doc, blocker 3): every browser test runs on mock data and CI's e2e job has no database, so about 40 database tests are skipped and logins, uploads and the database are never tested end to end. A pilot runs on the real stack.

Own: `.github/workflows/ci.yml` (the e2e job and a new `stack` job only), `tests/e2e/conftest.py`, `db/tests/conftest.py`, `tests/browser/specs/stack/**` (new), `tests/stack/**` (new), `docs/runbooks/real-stack-tests.md` (new), and fixes to skipped tests that fail once they run.

- Add a Postgres service to the e2e job (`postgres:16`), set `STORE_TEST_DATABASE_URL`, apply `db/migrations` in order, and make every DB test run there. Fix the tests that fail (shared-database pollution: give each test module its own database or schema). Locally, 5 e2e tests error with "permission denied" on `auth.users` (test_demo_seed x3, test_review_all_kinds, test_review_flow) and test_pilot_week_db / test_day_one_routes_db pass only on a fresh database: fix the setup so they pass every time.
- New `stack` job: start Postgres, the API and the worker (local job runner), seed the demo tenant, build the web app against the real API, and run a small Playwright set in `tests/browser/specs/stack/`: sign in as the seeded demo user, upload a small stop log, see it on the line page, open an incident and add a note, run the KPI check page. Keep it under 10 minutes; run it on non-draft PRs only.
- Document how to run the same locally in `docs/runbooks/real-stack-tests.md` (Windows and Linux).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/shell/**`, `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**` (except where this brief owns it), and any file another running brief owns (159 journeys, 162 sidebar, 163 importers, 164 back-up time, 165 improvement plan, 166 real-stack CI).

## Done means
Read `docs/goal-q1-2027.md` first. Tests first, synthetic fixtures only in git, no dataset files committed. Your tests, `pytest packages/parser` and `pytest tests/e2e` pass. Fixed rules decide; AI only explains (FakeLLM in tests). Read-only toward plant systems. Five agents share one 8 GB Windows machine: never run heavy jobs in parallel, browser tests with `--workers=1`, and if memory runs low, stop, say so, and retry later rather than killing other processes. No secret values anywhere. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
