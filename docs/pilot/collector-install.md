# Collector install guide (plant IT)

The collector is a small Windows service. It watches folders where engineers save controller
exports, and reads the live connections you set up (OPC UA, MQTT, SQL, historians, MES, PLCs), and uploads over HTTPS.
It is **read-only toward plant systems** (it never writes to a PLC, broker, database or MES) and **listens on no port**.
A PC with no live connection set up connects to nothing on the plant network.
Reference: `docs/collector.md`. Code: `services/collector/`.

Expect about 30 minutes with IT and one controls engineer present. The whole install, from "yes" to the first export seen, is
timed in `docs/pilot/install-timing.md`.

**Fast path (MSI).** Run the MSI, then `collector configure`, `collector doctor`, `collector service start` (section 6).
The sections below explain each part for IT review.

## 0. From an empty PC: the exact steps

Written for a plant engineer with local administrator rights on a Windows 10/11 or Server 2016+ PC.
You need from your tenant admin: the MSI (and its SHA-256), the API URL, and an API key with scopes `ingest:write` and
`jobs:read`. Nothing else has to be installed first: no Python.

1. Copy the MSI to the PC and check it: `Get-FileHash .\ControlsLifecycleCollector-<version>.msi`.
2. If your network inspects TLS (a proxy or firewall that signs HTTPS with its own certificate), ask IT to put that root
   certificate in **Local Computer > Trusted Root Certification Authorities** first.
3. Save the API key, and nothing else, in `key.txt` next to the MSI. It is shown once on the web and the steps delete the file.
4. Double-click the MSI, or run all of these in **PowerShell as administrator** from that folder. Replace the folder, the
   API URL and the proxy with yours; leave `--proxy ...` out if you have none, and the `--folder` and `icacls` parts out
   if this PC only reads live sources. (The weekly install test runs exactly this block.)

<!-- install-test:steps -->
```powershell
Start-Process msiexec.exe -Wait -ArgumentList '/i','ControlsLifecycleCollector-<version>.msi','/qn','/l*v','install.log'
$collector = "$env:ProgramFiles\ControlsLifecycle\Collector\collector.exe"
& $collector selftest
icacls 'D:\Exports\Line1' /grant 'NT SERVICE\ControlsLifecycleCollector:(OI)(CI)RX'
Get-Content .\key.txt | & $collector configure --api-url https://api.example.com --folder 'D:\Exports\Line1' --proxy http://proxy.plant.local:8080 --api-key-stdin
Remove-Item .\key.txt
& $collector doctor
& $collector service start
```

   Double-clicking only installs (a progress bar, one Windows permission prompt); then run the lines from `$collector`
   down. To be asked for each value instead, run `& $collector configure` with nothing after it.
5. In the web app: **Settings > Integrations > Live connections > Connect a line**. Pick the line and the source, give
   it a name. Copy the command the page shows. The status reads *Waiting for its password on the plant PC*.
6. On the PC, run that command and answer the questions (section 6a). Passwords are typed here and stay here.
7. Within a minute the web shows the connection as tested. Map the signals, save (that is the approval), preview, turn on.
8. Open the line's **Losses & KPIs** page: values from the plant are there.

Nothing needs restarting after steps 5 to 7. The service starts again by itself when the PC restarts.

## 1. Prerequisites

| Item | Requirement |
|---|---|
| Host | Windows 10/11 or Windows Server 2016+, on a network segment that can reach the internet (or a proxy). An existing engineering file server or a small VM in the plant DMZ is typical. It does **not** need to be on the control network. |
| Disk | Measured below (section 11), plus room for values that wait while the internet is down. |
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

**TLS inspection.** The collector trusts the computer's certificate store as well as the public list it ships with, so a
proxy or firewall that signs HTTPS with its own root works once that root is in **Local Computer > Trusted Root
Certification Authorities** (restart the service after adding it). Without it every request is refused and
`collector doctor` says so (`services/collector/src/collector/tls.py`, `services/collector/tests/test_tls.py`).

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

## 6a. Live connections

```powershell
& $collector connection list                  # what was made on the web, and what each waits for
& $collector connection set <id>              # asks for the address, user and password
& $collector connection password <id>         # a changed password
& $collector connection remove <id>           # this PC stops reading it
```

The service notices every change within a few seconds and starts, restarts or stops that connection by itself. It also
follows the map approved on the web, and whatever the fleet page pushes. A connection that fails (wrong password,
missing certificate, PLC off) is shown as down with the reason, is retried, and never stops the others.

Without prompts, give `--set key=value` once per setting (never a password; pipe that in with `--secret-stdin`):

| Source | Settings | Secret asked for | Also needs |
|---|---|---|---|
| OPC UA | `endpoint`, `username`, `security`, `certificate`, `private_key` | password (if a username) | A read-only user. Certificates are copied into the data folder. A private key with a passphrase is not supported. |
| MQTT / Sparkplug B | `host`, `port` (8883), `tls`, `username`, `ca_file`, `topics` | password (if a username) | Subscribe rights only. |
| SQL, MES SQL view | `dialect` (mssql, postgres, mysql, sqlite), `allow_list`, `query`, `sqlite_path` | connection string | A read-only login and an [allow-list](../connect/collector.md). PostgreSQL is built in. **SQL Server and MySQL need their ODBC driver installed on this PC** (Microsoft ODBC Driver 18, or MySQL Connector/ODBC). |
| PI Web API | `base_url`, `username`, `data_server` | password | Basic authentication. |
| Canary | `base_url` | read token | |
| MES over REST | `base_url`, `path`, `profile`, `username` | password, or a token | |
| PLC (direct) | `protocol` (rockwell, siemens, modbus, mitsubishi), `host`, `port`, `slot`, `rack`, `unit_id`, `tags` | none | `tags` lists the addresses to read; they are what the web offers to map. |

`flush_interval_s`, `health_interval_s`, `map_refresh_s` and `period_ms` can be set the same way.

**What stays on this PC:** the address, user name, certificates and password, in
`C:\ProgramData\ControlsLifecycle\Collector\connections` (readable by SYSTEM, Administrators and the service only; the
password is DPAPI-encrypted). The cloud gets the values of the mapped signals, the names the source offers for mapping,
and the status.

**Outbound ports:** besides 443 to the API, the PC must reach each source on the plant network (for example 4840 OPC UA,
8883 MQTT, 1433 SQL Server, 44818 Rockwell, 102 Siemens, 502 Modbus).

**Nothing already read is lost:** values wait on disk (`state\connection-<id>.sqlite`) while the internet or the API is
down, and the approved map is kept there too, so a restarted PC goes on reading without internet. Values the plant
changes while the PC or service is off are not read.

A connection turned **off** on the web keeps being read (nothing is calculated from it). To stop the reading itself, use
`connection remove` on the PC. Set each connection up on one plant PC only; a second one would read it too.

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

## 8. Uninstall, and what stays

```
msiexec /x ControlsLifecycleCollector-<version>.msi /qn          (or: Settings, Apps, Controls Lifecycle Collector)
```
This stops and removes the service, the update tasks and the program files, including `collector.exe.bak`.

| | What stays on the PC |
|---|---|
| Default | `C:\ProgramData\ControlsLifecycle\Collector`: config, encrypted key, connections, queue and the logs in `state\` (`audit.jsonl`, `update.jsonl`). A reinstall carries on from it. |
| With `PURGE=1` | Nothing of the collector's. |
| Either way | What Windows keeps itself: the Windows Event Log entries, and the `install.log` you asked msiexec to write. |

Windows also keeps the profile it made for the service account, `C:\Windows\ServiceProfiles\ControlsLifecycleCollector`:
empty Windows folders and that account's registry file, nothing of the collector's. It is in use until the PC restarts.
To remove it, restart, then in PowerShell as administrator:

```powershell
Get-CimInstance Win32_UserProfile | Where-Object LocalPath -like '*\ServiceProfiles\ControlsLifecycleCollector' | Remove-CimInstance
```

Then ask your tenant admin to revoke the key (`DELETE /api-keys/{id}`), remove the Credential Manager entry if you used
one, and remove any firewall rule you added for outbound 443. Your export folders are untouched.

For a manual install: `collector service remove` (or `nssm remove ControlsLifecycleCollector confirm`), then delete the program folder and
the state folder (keep `audit.jsonl` first if you want the record).

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Service exits at start, exit code 2, `COLLECTOR_CONFIG_INVALID` | Config error, key in file, or key env var empty | Run `collector doctor`; it lists every config error |
| `[FAIL] folder ...: no read access for this account` | ACL or share permission | Grant Read to the service account; re-run doctor as that account |
| `[FAIL] state dir ...: not writable` | ACL | Grant Modify on `state_dir` |
| `[FAIL] DNS <host>` | No DNS from the host, or a typo in `api_url` | Fix DNS or set `proxy` |
| `[FAIL] TLS <host>:443: ...CERTIFICATE_VERIFY_FAILED` | TLS inspection with a CA the host does not trust | Install the inspecting proxy's root certificate under Local Computer > Trusted Root Certification Authorities, then restart the service (section 2) |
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

## 10. With no internet

The service keeps running and keeps reading; values and exports wait on disk and are sent when the connection is back.
What you see, and what to do:

| Where | Message | Do |
|---|---|---|
| `collector doctor` | `[FAIL] proxy ...` or `[FAIL] DNS ...`, each with a `fix:` line | Follow the `fix:` line. |
| `state\audit.jsonl` | `upload_retry` ... `API unreachable ... Nothing is lost: it is sent later` | Check the connection; nothing else. |
| `collector connection list` | `Cannot reach the API ... collector doctor says what to fix` | Run `collector doctor`. |
| `collector-updater --check-only` | `could not read the release manifest ... collector doctor says what to fix` | Nothing: it tries again the next night. |

## 11. What it costs a PC

Measured on a GitHub Windows runner (4 cores) with sample data, on 24 December 2026: one collector reading 1,000 sample OPC UA
tags for 60 minutes, 600 of them changing every 10 seconds, with the virus scanner on. A plant PC will differ.

| | Measured |
|---|---|
| Silent install (`msiexec`) | 13 seconds |
| The written steps of section 0, install to running service | about 1 minute |
| Memory after an hour | 116 MB (also the peak) |
| CPU | 2.8 % of one core (0.7 % of the PC) |
| Disk: program folder | 56 MB |
| Disk: unpacked while it runs, under the Windows temp folders | 60 MB |
| Disk: data folder after an hour online | 4.5 MB |
| Values that reached the server | 215,460 of 216,060 made (the rest were still on their way at the last count) |

The data folder grows while the internet is down, because values wait there.
