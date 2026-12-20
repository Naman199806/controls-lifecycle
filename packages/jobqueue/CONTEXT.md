# jobqueue

One job: the job contract between the API (submits) and the worker (runs).

## Reads
- Job requests from the API (`src/jobqueue/client.py`), document references (`documents.py`), storage (`storage_s3.py`).

## Does
Defines status values, idempotent submit, and Postgres-backed status (`pg_status.py`); carries the request id (`tracing.py`).

## Writes
Job and status records through the injected backends. No business logic.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `jobqueue` in `.github/workflows/ci.yml` (`pytest -q`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
