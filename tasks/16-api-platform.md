# 16 API platform: request IDs, JSON logs, settings, central error mapping, readiness

Goal: the cross-cutting plumbing from docs/ARCHITECTURE.md section 3, packaged so the lead can
wire it into the app in one line. Brief 14 is editing main.py/routes in parallel: do NOT touch them.

Own: `services/api/src/api/core/**` (new), `services/api/tests/core/**` (new).

Requirements
- `core/settings.py`: pydantic-settings `Settings` (APP_ENV, INGEST_API_KEY, LOG_LEVEL,
  MAX_UPLOAD_MB, CORS_ORIGINS, RATE_LIMIT_PER_MIN, DATABASE_URL optional, REDIS_URL optional),
  loaded once (`get_settings()` cached). Fails fast with a clear message on invalid values.
- `core/request_id.py`: middleware that accepts `X-Request-ID` (validate: <=64 chars, [A-Za-z0-9-_])
  or generates a UUIDv7-style id; stores it in a contextvar; returns it on every response header.
- `core/logging.py`: JSON-lines logging (stdlib, no heavy deps): ts, level, service="api", request_id,
  tenant_id (contextvar, may be null), event, duration_ms, code, method, path, status. One access log
  line per request. Redacts keys matching /key|token|secret|password|authorization/i.
- `core/errors.py`: `install_error_handlers(app)` mapping any exception with a `.code` attribute
  (AppError from brief 19) via a CODE_TO_STATUS table, HTTPException passthrough, validation errors
  -> 422 `REQUEST_INVALID`, everything else -> 500 `INTERNAL` with no internals leaked. Body:
  `{"error": {"code", "message", "request_id"}}`. Keep v1 `{"detail"}` for HTTPException for now
  (contract change comes later), but always add `request_id`.
- `core/rate_limit.py`: in-memory token bucket per API key / client IP (interface allows Redis later);
  429 `RATE_LIMITED` with Retry-After.
- `core/health.py`: router with `/health` (always 200) and `/ready` (checks pluggable: db, redis;
  skipped when not configured; 503 with failing check names).
- `core/__init__.py`: `install(app, settings=None)` wiring all of the above.
- Tests: request id generated/propagated/rejected-when-invalid, log line is valid JSON with fields and
  redaction, error mapping for AppError-like/HTTPException/validation/unknown, rate limit 429 and reset,
  /ready with a failing fake check. Use a tiny FastAPI app in tests, not api.main.
