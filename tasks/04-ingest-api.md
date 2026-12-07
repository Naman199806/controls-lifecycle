# 04 Ingest API (FastAPI)

Goal: HTTP service the web app and on-prem collector call to upload controller files and get the
parsed installed base back. No database yet: return JSON.

Own: everything under `services/api/` (own pyproject, tests, README). Do not edit `services/parser`.

Requirements
- FastAPI app `api.main:app`; depends on the local parser package (`parser @ file:../parser` or
  editable install documented in README).
- `GET /health`. `POST /ingest/file` multipart upload: detect type by extension and content
  (.L5X -> `parse_l5x`; .aml and .csv return 501 "parser not merged yet" until briefs 01/02 land,
  behind a small registry so adding them is one line).
- Limits: 25 MB max, reject other extensions with 415, parser errors -> 422 with message, never a 500
  with a stack trace. Uploaded bytes are never written to disk.
- Response schema (pydantic): source_type, controller {name, processor_type, firmware}, devices[],
  warnings[]. Document it in README as the contract for the web app.
- Auth placeholder: require header `X-API-Key` matched against env `INGEST_API_KEY` (skip check
  only when `INGEST_API_KEY` is unset and env `APP_ENV=dev`).
- Tests with `httpx`/TestClient using the parser's sample L5X fixture: happy path, 415, 413, 422, auth.
