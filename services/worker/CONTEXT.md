# worker

One job: background jobs (Celery): uploads, AI calls, KPI recompute, alert scans, digests.

## Reads
- Jobs from the queue (`src/worker/jobs*.py`), `service_session` for cross-tenant scans.

## Does
Runs the same packages as the API, with retries and idempotency keys; one `jobs_<topic>.py` per family (floor plans: `jobs_layout_import.py`). `jobs_tenant_export.py` builds the company export and emails the link; `jobs_tenant_delete.py` runs approved deletions hourly and photo retention nightly (brief 303). `jobs_cad_model.py` turns an uploaded STEP / IGES machine model into GLB (brief 314); it needs the image built with `CAD_KERNEL=1`.
AI in jobs goes through `deps.llm()`, which refuses when the job's company turned AI off (brief 321); `run_job` and the schedules set the company.

## Writes
Rows through `store`, notifications, report files.

## May import
Layer `api | worker | collector`: same imports as `api`. Never the API or collector.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `worker` in `.github/workflows/ci.yml` (`pytest -q`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

`jobs_scans.py` (brief 332) reads the scanned pages of a manual with Tesseract (installed in the worker image), a few pages per run, then queues itself; no AI is asked.

`jobs_passages.py` also stores a manual's words (brief 356, AI on or off); `worker.index_manual_words` (beat, every 2 minutes) does the manuals read before. `jobs_passages.py` (brief 355) embeds a manual's passages inside the two jobs that read it; only with a provider, AI on and budget left. It never fails them.

`jobs_clean_images.py` is the one-off, re-runnable clean-up of pictures stored before brief 323 (`scripts/clean_stored_images.py`).

`jobs_timeseries.py` `ts_maintenance` also removes old live values (brief 376), after keeping the result of any unopened machine test that needs them and storing the changeovers found in them. `store_changeovers` (hourly, brief 380) stores the finished ones and works a line's history out once.

Brief 381: `python -m worker.move_values` (by hand, not scheduled) moves old live values to the narrow table; see `docs/runbooks/capacity.md`.

Brief 377: a source that says it is something else raises one `connection_identity` alert to the connection alerts' audience.
