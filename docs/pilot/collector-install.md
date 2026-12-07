# Collector install guide (plant IT)

The collector is a small Windows service. It watches folders where engineers save controller
exports and uploads new files over HTTPS. It **never connects to PLCs** and **listens on no port**.
Reference: `docs/collector.md`. Code: `services/collector/`.

Expect about 30 minutes with IT and one controls engineer present.

## 1. Prerequisites

| Item | Requirement |
|---|---|
| Host | Windows 10/11 or Windows Server 2016+, on a network segment that can reach the internet (or a proxy). An existing engineering file server or a small VM in the plant DMZ is typical. It does **not** need to be on the control network. |
| Disk | About 100 MB for the program, plus room for the state folder (queue and audit log; paths and hashes only, a few MB). |
| Export folder | A folder or share where engineers save `.L5X`, `.aml` or `.csv` exports. |
| Service account | A dedicated low-privilege account (e.g. `.\svc-collector`) or `NT SERVICE\ControlsLifecycleCollector`. |
| API key | Created by your tenant admin in the web app (`POST /api-keys`), scopes **`ingest:write` and `jobs:read`**. Shown once. |
| API host | The hostname we give you for your pilot environment (`api_url`). |

Why `jobs:read`: `collector doctor` checks the key against `GET /jobs/{id}`, and with
`poll_jobs = true` the collector follows each upload to completion
(`services/collector/src/collector/client.py`, `check_key`). A key with `ingest:write` only fails
the doctor check with `key rejected (HTTP 403)`.

## 2. Firewall

| Direction | From | To | Port | Why |
|---|---|---|---|---|
| Outbound | Collector host | API host from `api_url` (or your proxy) | TCP 443 | Upload files, check job status |
| Inbound | – | – | – | **None.** The collector opens no listening socket. |

No other destinations: no telemetry, no update server. The only network code is the HTTPS client
(`services/collector/src/collector/client.py`) and the doctor's DNS/TLS/proxy probes
(`services/collector/src/collector/doctor.py`).

**TLS inspection: exclude the API host.** Uploads use the CA bundle shipped inside the exe
(httpx's default, `certifi`), not the Windows certificate store, so a corporate inspection CA is not
trusted. The doctor's `TLS` check uses the Windows store (`ssl.create_default_context()` in
`services/collector/src/collector/doctor.py`), so under inspection it can pass while the `API key`
check fails with `API unreachable: ConnectError`. Trust the `API key` line.

## 3. Folder permissions

- Service account: **Read** on each export folder (a read-only share is enough and recommended).
  The collector opens files read-only and never moves, renames or deletes them
  (`services/collector/src/collector/scanner.py`).
- Service account: **Modify** on the state folder, e.g. `C:\ProgramData\ControlsLifecycle\collector`.
- Nothing else. No local admin rights at runtime.

## 4. Configuration

Copy `services/collector/packaging/collector.example.toml` to `collector.toml` next to the exe:

```toml
api_url = "https://<your-pilot-api-host>"
api_key_env = "COLLECTOR_API_KEY"
# credential_target = "ControlsLifecycleCollector"   # alternative: Windows Credential Manager

folders = ['D:\Exports\Line1', '\\fileserver\plc-exports']
# include = ["*.L5X", "*.aml", "*.csv"]   # narrow this to limit what leaves the plant
# proxy = "http://proxy.corp.local:8080"
max_file_mb = 25
stable_seconds = 10
scan_interval_s = 15
state_dir = 'C:\ProgramData\ControlsLifecycle\collector'
poll_jobs = true
```

Notes:
- **The API key is never in this file.** A config containing `api_key` fails validation
  (`services/collector/src/collector/config.py`).
- **`max_file_mb`:** set it to 25. The API refuses uploads over 25 MB
  (`MAX_BYTES` in `services/api/src/api/deps.py`), while the collector default is 50
  (`docs/collector.md`). With the default, a 30 MB file is uploaded and then rejected with HTTP 413.
- `http://` API URLs are refused unless `allow_insecure_http = true` (lab use only).

### Proxy

Set `proxy = "http://host:port"`. All API traffic goes through it (`services/collector/src/collector/client.py`).
The collector uses an HTTP CONNECT tunnel, so TLS stays end to end. Allow the collector host through
the proxy without authentication: NTLM or Kerberos proxy authentication is not supported, and
putting a username and password in the proxy URL would store them in the config file.

### API key storage

Pick one:
- **Credential Manager (recommended):** set `credential_target`, then, logged in as the service
  account, store a generic credential with that target name and user `api_key`
  (for example `cmdkey /generic:ControlsLifecycleCollector /user:api_key /pass:<key>`).
  Needs the `keyring` package, which the Windows build includes.
- **Environment variable:** machine-scope `COLLECTOR_API_KEY`, or the service's environment
  (NSSM `AppEnvironmentExtra`).

## 5. Run `collector doctor`

Run it **as the service account** (`runas /user:.\svc-collector cmd`):

```
collector doctor -c "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
```

It prints one `[PASS]`/`[FAIL]` line per check and exits 0 only when all pass
(`services/collector/src/collector/doctor.py`):

| Check | Passes when |
|---|---|
| `config` | The file parses and validates (https URL, folders listed, no key in file) |
| `folder <path>` | Each folder exists and is readable by this account |
| `state dir <path>` | The state folder is writable |
| `proxy <host:port>` | (proxy set) A TCP connection to the proxy succeeds; direct DNS/TLS checks are skipped |
| `DNS <host>` | (no proxy) The API host resolves |
| `TLS <host>:443` | (no proxy) A TLS handshake with certificate verification succeeds |
| `API key` | The key is found and the API accepts it (`key accepted`) |

Example of a good run:

```
[PASS] config: C:\Program Files\ControlsLifecycle\Collector\collector.toml
[PASS] folder D:\Exports\Line1: readable
[PASS] state dir C:\ProgramData\ControlsLifecycle\collector: writable
[PASS] DNS api.example.com: resolves
[PASS] TLS api.example.com:443: TLSv1.3
[PASS] API key: key accepted
6/6 checks passed
```

Then do one manual pass: `collector once -c collector.toml`. It scans, uploads and prints the
queue counts.

## 6. Install the service

Build or receive `collector.exe` and `collector-service.exe` (built with PyInstaller from
`services/collector/packaging/collector.spec`) and copy them with `collector.toml` to
`C:\Program Files\ControlsLifecycle\Collector\`.

**Option A: native service (pywin32)**

```
setx /M COLLECTOR_CONFIG "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
collector-service.exe --startup auto install
```
Set the logon account to the service account in `services.msc`, then
`collector-service.exe start`. Start and stop messages go to the Windows Event Log
(`services/collector/src/collector/service.py`).

**Option B: NSSM**

```
nssm install ControlsLifecycleCollector "C:\Program Files\ControlsLifecycle\Collector\collector.exe" run -c "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
nssm set ControlsLifecycleCollector ObjectName .\svc-collector <password>
nssm start ControlsLifecycleCollector
```

Service name in both cases: `ControlsLifecycleCollector`.

**Verify:** drop a known export in a watched folder. Within about `stable_seconds + scan_interval_s`
(25 s by default) the audit log `state_dir\audit.jsonl` shows `file_queued`, then `uploaded`, then
`job_succeeded` with a device count. The devices appear in the web app.

## 7. Update

Stop the service, replace the exe(s), start the service. The queue in `state_dir` survives, so
nothing is lost or uploaded twice (uploads are deduplicated by SHA-256 and sent with an
`Idempotency-Key`). There is no auto-update, so every change goes through your change control.

## 8. Uninstall

```
collector-service.exe stop
collector-service.exe remove        # or: nssm remove ControlsLifecycleCollector confirm
```
Then delete `C:\Program Files\ControlsLifecycle\Collector\`, the state folder (keep
`audit.jsonl` first if you want the record), the `COLLECTOR_CONFIG` / `COLLECTOR_API_KEY`
variables and the Credential Manager entry. Ask your tenant admin to revoke the key
(`DELETE /api-keys/{id}`), and remove the firewall rule. Your export folders are untouched.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Service exits at start, exit code 2, `COLLECTOR_CONFIG_INVALID` | Config error, key in file, or key env var empty | Run `collector doctor`; it lists every config error |
| `[FAIL] folder ...: no read access for this account` | ACL or share permission | Grant Read to the service account; re-run doctor as that account |
| `[FAIL] state dir ...: not writable` | ACL | Grant Modify on `state_dir` |
| `[FAIL] DNS <host>` | No DNS from the host, or a typo in `api_url` | Fix DNS or set `proxy` |
| `[FAIL] TLS <host>:443: ...CERTIFICATE_VERIFY_FAILED` | TLS inspection with a CA the host does not trust | Exclude the API host from inspection |
| `[PASS] TLS` but `[FAIL] API key: API unreachable: ConnectError` | TLS inspection: the Windows store trusts your CA, the collector's bundle does not | Exclude the API host from inspection (section 2) |
| `[FAIL] TLS ...: ConnectionRefusedError / timeout` | Outbound 443 blocked | Add the firewall rule in section 2 |
| `[FAIL] proxy ...` | Wrong proxy host/port, or proxy unreachable | Check `proxy`; test from the host with the same account |
| `[FAIL] API key: key rejected (HTTP 401)` | Wrong, revoked or mistyped key | Create a new key; update the env var or credential |
| `[FAIL] API key: key rejected (HTTP 403)` | Key lacks `jobs:read` | Create a key with `ingest:write` and `jobs:read` |
| Audit log shows `upload_rejected` with `status: 413` | File larger than the API's 25 MB limit | Set `max_file_mb = 25`; split the export (e.g. one controller per file) |
| `upload_rejected` with `status: 415` or `422` | Not a supported format or not parseable | Re-export from the engineering tool; check the `code` in the audit entry |
| `file_skipped` with `not well-formed XML` | Truncated or corrupt export | Re-export; the file is never uploaded |
| Nothing uploads, `upload_retry` repeating | API unreachable or 5xx/429 | Items wait with backoff up to 15 min and resume automatically; check network |
| A file never appears | Still being written, or not matching `include` | It must be unchanged for `stable_seconds`; check the extension pattern |
| `upload_abandoned` | File changed or was deleted between queueing and upload | Normal; the new version is picked up as a new file |
| Same file in two folders uploaded once | Dedupe by SHA-256 | Expected |
