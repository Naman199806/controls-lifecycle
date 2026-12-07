# 35 Lifecycle review queue (API + worker): AI proposals -> human confirmation -> catalog

Goal: the lifecycle agent proposes, a person confirms, and only confirmed facts reach the shared catalog.

Own: `services/worker/src/worker/jobs_lifecycle.py` (new module; do not edit jobs.py), `services/api/src/api/routes/review.py`
+ `schemas/review.py` + tests, `packages/store/src/store/catalog.py` (new: service-role writes to lifecycle_record /
successor_link, with source_url required) + tests. List wiring (celery include, router, store export) under Integration notes.

- Worker job `refresh_lifecycle_into_review(catalog_number, manufacturer, candidate_urls, tenant_id, ...)`: runs
  `ai.features.lifecycle_research`, then `store.extractions.propose(source_kind="web_page", ...)` with payload = the
  proposal and evidence = [text_span quote, url]. You own `db/migrations/0005_web_page_source.sql`, which adds 'web_page'
  to the extraction.source_kind CHECK constraint; also add it to `store.extractions.SOURCE_KINDS` (a test keeps the
  two in sync).
- API (scope `review:write` / `review:read`): GET /review/pending (paginated), GET /review/{id}, POST /review/{id}/confirm,
  POST /review/{id}/reject {reason}. Confirm of a lifecycle proposal writes lifecycle_record (+ successor links) via
  store.catalog in a service session, recording who confirmed it and the source.
- Rejected/unverified proposals never reach the catalog. Tests (testcontainers pattern): propose -> confirm -> catalog row
  with source; reject path; tenant isolation of the queue; rejected proposal (verification failed) cannot be confirmed.
