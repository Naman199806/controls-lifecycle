# 30 Persistent API keys (for the on-prem collector and integrations)

Own: `db/migrations/0004_api_keys.sql`, `packages/store/src/store/api_keys.py` (+ tests),
`services/api/src/api/routes/api_keys.py` (+ tests), `services/api/src/api/core/auth_store_keys.py` (KeyStore impl).
Do NOT edit store/__init__.py, main.py or core/auth.py (list wiring lines under Integration notes).

- Table `api_key`: id, tenant_id, name, prefix (first 8 chars, shown in UI), hash (sha256 of the full key,
  never the key), scopes text[], created_by, created_at, last_used_at, revoked_at. RLS tenant isolation; service
  role can look up by hash for authentication.
- Repository: create(name, scopes) -> (record, plaintext key shown ONCE), list, revoke, lookup_by_hash (service),
  touch_last_used (service, throttled to once per minute per key).
- Key format: `rk_live_` + 32 random url-safe chars (secrets.token_urlsafe). Constant-time hash compare.
- Routes (scope `admin`): POST /api-keys {name, scopes} -> {key (once), record}; GET /api-keys; DELETE /api-keys/{id}.
- `StoreKeyStore` implements core.auth KeyStore over the repository.
- Tests: plaintext never stored or logged, revoked key rejected, tenant isolation, scopes enforced. Testcontainers
  pattern for DB tests. Regenerate contracts + web types.
