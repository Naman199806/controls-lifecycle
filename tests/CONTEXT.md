# tests

One job: cross-package and cross-surface tests: e2e, browser, security, perf, stack, contracts.

## Reads
- Synthetic fixtures only (`tests/fixtures/`). Never customer files.

## Does
`e2e/` runs real flows across packages against Postgres; `stack/` runs the real API, auth and web; `browser/` is Playwright; `browser/specs/stack/z-from-zero.stack.ts` is a pilot's first day by clicking, from an empty company (brief 325). `rehearsal/` is a whole pilot on a simulated plant with every number compared ([rehearsal/CONTEXT.md](rehearsal/CONTEXT.md)); `chaos/` breaks a live Docker stack and counts every reading ([chaos/CONTEXT.md](chaos/CONTEXT.md)); `ci/` guards CI itself (pins, clock at import, key shapes, Docker pulls; scripts in `scripts/ci/`). `security/break_in/` attacks the running platform ([security/break_in/CONTEXT.md](security/break_in/CONTEXT.md)); `security/`, `perf/`, `contracts/`, `load/`, `reachability/`, `public_proof/` each guard one thing.

## Writes
Test results only.

## May import
Not a root package in `.importlinter`; tests may import any package.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
`browser/specs/stack/z-role-walk.stack.ts` (brief 386) opens every page as seven roles and fails on any 401, 403 or 404 not in `walk-allowed.ts`; it needs `STACK_WALK=1`. CI jobs `e2e`, `stack`, `role-walk`, `security`, `perf`, `guards`, `midnight` in `ci.yml`; `browser-mock` and `browser-perf` in `ci-browser.yml`; `load` in `perf-load.yml` (load seed, a year of tags, the machine card; a PR that touches the slow routes runs the full seed, `perf/scale.py`). Nightly failures on main go into one GitHub issue (`perf/nightly_issue.py`). Locally run only the tests for what you changed.

See also: [map/AGENTS.md](../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

`property/` (brief 379): one plant history sent in one piece and in pieces must give the same stops and parts (Hypothesis, real Postgres, `e2e/counted_once.py` drives it); `.github/workflows/counted-once.yml`.
