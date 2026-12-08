# Encryption

## In transit

| Hop | How | Config |
|---|---|---|
| Browser -> service | TLS (HTTPS only, HSTS one year) | `deploy/onprem/Caddyfile`; cloud: the host's managed TLS |
| Collector -> API | TLS; `http://` refused unless a site explicitly allows it for a lab | `services/collector/src/collector/config.py` |
| API / worker -> Postgres | TLS on the cloud database connection (Supabase enforces it); on-site the database is on the internal Docker network only | `deploy/onprem/docker-compose.yml` |
| Sign-in with your IdP | OpenID Connect over TLS, run by Supabase Auth | [sso.md](sso.md) |
| Worker -> CMMS, AI provider | HTTPS only | `packages/parser/src/parser/cmms/maintainx.py`, `packages/ai/src/ai/core/config.py` |

## At rest

| Data | How |
|---|---|
| Database and file storage (cloud) | Provider-managed disk encryption (Supabase: AES-256) |
| Database and file storage (on-site) | Your server's disk encryption (BitLocker / LUKS): we recommend it in the install checklist |
| CMMS API keys | Supabase Vault (encrypted, service role only) or an environment variable on your server (`db/migrations/0022_integrations.sql`) |
| Collector API key on the plant PC | Windows DPAPI-encrypted file, never in the config file (`services/collector/src/collector/service.py`) |
| API keys and HMI view tokens on our side | SHA-256 hashes only; the key cannot be read back (`services/api/src/api/core/auth.py`) |
| Passwords | bcrypt in Supabase Auth / GoTrue; no password at all for SSO users |

## Signed links

Tenant export download links are HMAC-SHA256 signed over the company id, the export id and the expiry, with
`EXPORT_LINK_SECRET` (or the JWT secret when that is unset); they stop working after 24 hours. Comparison is
constant-time (`services/api/src/api/routes/tenant_admin.py`).
