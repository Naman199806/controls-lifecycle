# Ingest API

FastAPI service: upload a controller file, get the parsed installed base back as JSON. No database yet.

## Run

```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e ../../packages/parser[dev]     # parser first: it is a local package
pip install -e .[dev]
set APP_ENV=dev                   # or set INGEST_API_KEY=<secret>
uvicorn api.main:app --reload
pytest
```

## Auth

Send `X-API-Key: <value of INGEST_API_KEY>`. If `INGEST_API_KEY` is unset, requests are allowed only when `APP_ENV=dev`; otherwise the API fails closed with 503. `/health` needs no key.

## Endpoints

`GET /health` -> `{"status": "ok"}`

`POST /ingest/file` — multipart form, field `file`. Max 25 MB. Bytes are streamed into memory and never written to disk.

| Status | Meaning |
|---|---|
| 200 | Parsed; body below |
| 400 | Not multipart, or no `file` field |
| 401 / 503 | Bad/missing API key / auth not configured |
| 413 | File over 25 MB |
| 415 | Extension not supported, or content does not match the extension |
| 422 | Parser rejected the file; `detail` has the message |
| 501 | Type recognised (`.aml`, `.csv`) but its parser is not merged yet |

Errors are always `{"detail": "..."}`; never a stack trace.

## Response contract (web app)

```json
{
  "source_type": "l5x",
  "controller": {"name": "Line1_PLC", "processor_type": "1756-L61", "firmware": "20.011"},
  "devices": [
    {"name": "string", "catalog_number": "1756-L61", "series": "B", "raw_catalog_number": "1756-L61/B",
     "vendor": "Rockwell Automation", "firmware": "20.011", "parent": "Local", "slot": 0,
     "address": null, "keying": "CompatibleModule", "inhibited": false, "is_controller": false}
  ],
  "warnings": ["string"]
}
```

Nullable: `processor_type`, `firmware`, `series`, `firmware`, `parent`, `slot`, `address`, `keying`. `devices[]` mirrors `parser.l5x.Device`. See `src/api/schemas.py`.

## Adding a parser

Add one line to `REGISTRY` in `src/api/registry.py`: `".aml": _aml,` with a handler `bytes -> IngestResponse`.
