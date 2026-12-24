# Collector install guide (plant IT)

The collector is a small Windows service. It watches folders where engineers save controller
exports and uploads new files over HTTPS. It **never connects to PLCs** and **listens on no port**.
Reference: `docs/collector.md`. Code: `services/collector/`.

Expect about 30 minutes with IT and one controls engineer present. The whole install, from "yes" to the first export seen, is
timed in `docs/pilot/install-timing.md`.

**Fast path (MSI).** Run the MSI, then `collector configure`, `collector doctor`, `collector service start` (section 6).
The sections below explain each part for IT review.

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
| Outbound | Collector host | API host from `api_url` (or your proxy) | TCP 443 | Upload files, check job status, check in every minute, fetch updates |
| Inbound | – | – | – | **None.** The collector opens no listening socket. |

No other destinations and no separate update server. The service checks in with the same API host every minute (its version,
site name and what the last update did) and sends a heartbeat (buffer depth, newest value time, clock offset). Updates are
asked for and downloaded from the same host (section 7). The network code is the HTTPS clients in `client.py`,
`fleet_start.py` and `updater.py` and the doctor's DNS/TLS/proxy probes (`doctor.py`), all under
`services/collector/src/collector/`.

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
# site = "Plant 1 / Line 3"            # the name on the fleet page; default: the computer's name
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

**MSI (recommended).** `ControlsLifecycleCollector-<version>.msi` is built in CI from `services/collector/packaging/collector.wxs`.

```
msiexec /i ControlsLifecycleCollector-0.1.0.msi /qn /l*v install.log
collector configure --api-url https://<your-pilot-api-host> --folder D:\Exports\Line1 --api-key-stdin
collector doctor
collector service start
```

What the MSI does, in the words IT will ask for:

| Question | Answer |
|---|---|
| Account the service runs as | `NT SERVICE\ControlsLifecycleCollector`, a virtual account: no password, no local admin, not a domain account. It reads only the data folder and the export folders you grant. |
| Inbound ports / firewall rules | None. The MSI adds no firewall rule and the collector listens on nothing. |
| What is written where | Program files in `C:\Program Files\ControlsLifecycle\Collector`. Config, the DPAPI-encrypted key and the queue in `C:\ProgramData\ControlsLifecycle\Collector` (not part of the package). |
| Scheduled task | One, `Controls Lifecycle Collector Update`, daily at 03:15 as SYSTEM, running `collector-updater.exe` (section 7). `AUTOUPDATE=0` on the msiexec line leaves it out. A second, at-boot task (`... Update Recovery`) only undoes an update cut off by a power loss. |
| Silent uninstall | `msiexec /x ... /qn` removes the service, the task and the files and keeps config and queue. Add `PURGE=1` to delete those too. |
| Signature | Not Authenticode-signed yet (we have no code-signing certificate): compare the SHA-256 we send you. See `docs/pilot/collector-signing.md`. |

**Manual alternatives** (sites that cannot run an MSI): copy `collector.exe` and `collector.toml` to the program folder, then run
`collector service install` (the same native service), or use NSSM:

```
nssm install ControlsLifecycleCollector "C:\Program Files\ControlsLifecycle\Collector\collector.exe" run -c "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
nssm set ControlsLifecycleCollector ObjectName .\svc-collector <password>
nssm start ControlsLifecycleCollector
```

Service name in every case: `ControlsLifecycleCollector`.

**Verify:** drop a known export in a watched folder. Within about `stable_seconds + scan_interval_s`
(25 s by default) the audit log `state_dir\audit.jsonl` shows `file_queued`, then `uploaded`, then
`job_succeeded` with a device count. The devices appear in the web app, and the go-live checklist's
"Connection healthy" item turns green.

## 7. Update

**Who decides.** We publish a release to canary sites first and to the rest once one runs it. Your owners and admins see each
collector's version, what it is waiting to install and why anything was refused on **Admin > Collectors**, can **pause updates**
for a collector, and can set blocked windows (for example shift start) in its config.

**Automatic (default with the MSI).** Each night `collector-updater.exe` takes the release the service was offered, or asks the
API for this site's (with the collector's own API key; the same proxy as uploads). It installs it only when our
release key signed it (public keys: `release-key.pub` in the program folder) and it is newer than the installed `collector.exe`. It then
downloads it (a download cut by a slow line is continued where it stopped, the same night or the next), checks size and SHA-256, runs the new exe's `--version`, stops the service, keeps the old exe as `collector.exe.bak`, swaps,
starts, and watches the service for 30 seconds. If the old version was checking in with our API, the new one must too within
5 minutes. If the service does not stay up or does not check in, the old exe is put back and started again, and that
version is not tried again until a newer one is published. A power cut part way is undone at the next boot
(task `Controls Lifecycle Collector Update Recovery`). Every step is a line in `state\update.jsonl`; the queue, config and API key are never
touched. A refused release leaves the running version in place, with `refused: <why>` in the log and on the fleet page. The
service stops for the swap, so plant values changing during those seconds are not read; values already read wait on disk and
are sent afterwards.

**Not yet in place (we must do these before the first automatic update):**

- **The two release keys.** Not created yet. Until `release-key.pub` in your install holds them, every update is refused.
- **A code-signing certificate.** Not bought yet. The exe and MSI carry no Authenticode signature, so leave
  `require_authenticode = false`; check the MSI's SHA-256 with us instead.

`updater.toml` (next to `collector.toml`, every key optional):

```toml
enabled = true                # false: never update by itself (change-controlled plants)
require_authenticode = false  # true: also refuse an exe without a valid Authenticode signature
window_start_hour = 1         # local hours the update may run in; equal values mean any time
window_end_hour = 5
settle_s = 30                 # how long the new service must stay running
```

The signature check cannot be switched off from this file. Going back to an older version, and upgrading a collector installed before
signature checks, are in [collector-release-keys.md](../runbooks/collector-release-keys.md).

To update by hand instead: `collector-updater.exe --check-only` says whether a release is waiting, or install the newer MSI over the old
one (the service is stopped first; config and queue stay). The queue survives either way, so nothing is lost or uploaded twice (uploads are
deduplicated by SHA-256 and sent with an `Idempotency-Key`).

## 8. Uninstall

```
msiexec /x ControlsLifecycleCollector-0.1.0.msi /qn          (or: Settings, Apps, Controls Lifecycle Collector)
```
This stops and removes the service, the update task and the program files, including `collector.exe.bak`. Config, the encrypted key and the
queue stay unless you add `PURGE=1`. Then ask your tenant admin to revoke the key (`DELETE /api-keys/{id}`), remove the Credential Manager
entry if you used one, and remove any firewall rule you added for outbound 443. Your export folders are untouched.

For a manual install: `collector service remove` (or `nssm remove ControlsLifecycleCollector confirm`), then delete the program folder and
the state folder (keep `audit.jsonl` first if you want the record).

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
