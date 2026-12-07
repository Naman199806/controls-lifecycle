# 26 On-prem collector (Windows service)

Goal: a small agent inside the plant network that picks up controller exports and sends them to our API.
Read-only toward plant systems, outbound HTTPS only, no inbound ports. IT must be able to approve it.

Own: `services/collector/**` (new: pyproject, src/collector/, tests, README, packaging/), `docs/collector.md`.
Uses only the HTTP API (contracts/openapi.json); imports no other service. May import `parser` for local
pre-validation only.

- Watches configured folders (e.g. a FactoryTalk AssetCentre / TIA export share) for .L5X/.aml/.csv; debounce
  until the file is stable; sha256 dedupe so the same file is sent once; uploads via `POST /jobs/ingest` with
  `X-API-Key` and `Idempotency-Key = sha256`; polls status; writes a local JSON-lines audit log.
- Config file (TOML): api_url, api_key_env (key read from env/Windows Credential Manager, never in the file),
  folders, include patterns, proxy settings, max file size. Validates on start with clear errors.
- Offline queue: if the API is unreachable, keep a local queue (SQLite) and retry with backoff.
- Never deletes or modifies source files. Never connects to PLCs.
- Windows: run as a service via `pywin32` or NSSM wrapper (document both); PyInstaller spec producing one exe.
- `collector doctor` command: checks config, folder access, DNS/TLS to api_url, proxy, key validity.
- Tests (no network): stable-file detection, dedupe, offline queue + retry, upload with mocked HTTP (respx),
  audit log lines, config validation.
- Add a `collector` CI job under Integration notes (Linux tests; Windows packaging documented, not in CI).
