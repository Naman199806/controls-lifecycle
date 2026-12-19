# On-prem collector

A small Windows service that sits on a plant network. It watches folders where engineers drop
controller exports (`.L5X`, `.aml`, `.csv`) and uploads each new file to the Controls Lifecycle
API (`POST /jobs/ingest`). Code: `services/collector/`.

## Security posture (for IT approval)

| Question | Answer |
|---|---|
| Inbound ports | **None.** The collector listens on nothing. |
| Outbound | HTTPS (443) to `api_url` only, or through the configured `proxy`. `http://` is refused unless `allow_insecure_http = true`. |
| Plant systems | **Never connects to PLCs, HMIs, MES or CMMS.** It reads files that engineers already exported. |
| Source files | Opened **read-only**, never modified, moved or deleted. A read-only share/NTFS ACL is enough and recommended. |
| Secrets | The API key is **never in the config file** (a config with `api_key` fails validation). It comes from an environment variable (`api_key_env`) or Windows Credential Manager (`credential_target`); the installer stores it as a DPAPI-encrypted key file under ProgramData. It is sent only as the `X-API-Key` header over TLS. It is never logged. |
| Local state | `state_dir/queue.sqlite3` (offline queue: path, sha256, size, status) and `state_dir/audit.jsonl` (append-only audit). No file contents are stored. |
| XML | Pre-validation parses XML with `defusedxml` only (no entities, no external DTDs). |
| Service account | Run as a dedicated low-privilege account (or `NT SERVICE\ControlsLifecycleCollector`) with read on the export folders and write on `state_dir` only. |

IT checklist:
1. Allow outbound TCP 443 from the collector host to the API host (or proxy).
2. Give the service account **read** on the export folders and **modify** on `state_dir`.
3. Store the API key (env var at machine scope, or Credential Manager under the service account).
4. Run `collector doctor -c collector.toml` as that account. All checks must pass.
5. Install the service (NSSM or pywin32, below).

## How it works

```
scan folders -> wait until file is stable -> pre-validate -> sha256 -> dedupe
   -> SQLite outbox -> POST /jobs/ingest (Idempotency-Key = sha256) -> GET /jobs/{id}
```

- **Stability:** a file is uploaded only after its size and mtime stay unchanged for
  `stable_seconds`, so half-written exports are never sent.
- **Dedupe:** by sha256. The same bytes under another name or folder are queued once. The
  `Idempotency-Key` header is the sha256, so a retry after a lost response cannot create a
  second job.
- **Pre-validation (local, no network):** skips empty files, files over `max_file_mb`, and
  XML that does not parse. Skipped files are audited and never uploaded.
- **Offline queue:** when the API cannot be reached, items stay `pending` with exponential
  backoff (5 s, 10 s, 20 s ... capped at 15 min). The queue survives restarts. One
  network failure ends the pass, so the API is not hammered.
- **Permanent rejections:** HTTP 400/413/415/422 mark the item `rejected` and it is not retried.
  401/403 (key wrong or rotated) and 5xx/429 are retried with backoff.
- **Changed source:** the file is re-hashed just before upload. If it changed or vanished, that
  item is abandoned (`upload_abandoned`). The new version is picked up as a new file.
- **Job polling:** with `poll_jobs = true` the collector follows each job to `succeeded` /
  `failed` and writes the outcome to the audit log.

## Configuration (`collector.toml`)

See `services/collector/packaging/collector.example.toml`. The config is validated on start. Errors are
listed together and the process exits with code 2 (`COLLECTOR_CONFIG_INVALID`).

| Key | Default | Meaning |
|---|---|---|
| `api_url` | required | API base URL, `https://` |
| `api_key_env` | required | Name of the env var holding the API key |
| `credential_target` | none | Credential Manager target (user `api_key`) used if the env var is empty. Needs `keyring`. |
| `folders` | required | List of folders to watch (recursive). Relative paths resolve from the config file. |
| `include` | `*.L5X *.aml *.csv` (both cases) | Glob patterns |
| `proxy` | none | `http://host:port` proxy for all API traffic |
| `max_file_mb` | 50 | Larger files are skipped |
| `stable_seconds` | 10 | Quiet period before a file counts as complete |
| `scan_interval_s` | 15 | Seconds between passes |
| `state_dir` | `collector-state` | Queue and audit log location |
| `poll_jobs` | true | Follow jobs to completion |
| `allow_insecure_http` | false | Lab use only |

## Commands

```
collector doctor -c collector.toml   # config, folders, state dir, DNS, TLS / proxy, API key
collector once   -c collector.toml   # one scan + upload + poll pass, prints queue counts
collector run    -c collector.toml   # loop until Ctrl+C / service stop
```

`doctor` exits 0 only if every check passes. The key check calls the API with the key and reports
401/403 clearly.

## Install as a Windows service

**Use the installer.** The supported path is the Windows installer, which registers the service and stores the API key with Windows DPAPI: see [runbooks/collector-install.md](runbooks/collector-install.md). The manual options below are kept for IT teams that build their own packages.

Build the exes on a Windows build machine (Python 3.12):

```
cd services\collector
py -3.12 -m venv .venv && .venv\Scripts\activate
pip install -e ..\..\packages\parser -e .[windows]
pyinstaller packaging\collector.spec      # -> dist\collector.exe, dist\collector-service.exe
```

Copy the exe(s) and `collector.toml` to e.g. `C:\Program Files\ControlsLifecycle\Collector\`.

### Option A: NSSM (simplest, any exe)

```
nssm install ControlsLifecycleCollector "C:\Program Files\ControlsLifecycle\Collector\collector.exe" run -c "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
nssm set ControlsLifecycleCollector ObjectName .\svc-collector <password>
nssm set ControlsLifecycleCollector AppEnvironmentExtra COLLECTOR_API_KEY=<key>
nssm set ControlsLifecycleCollector AppStdout C:\ProgramData\ControlsLifecycle\collector\service.log
nssm set ControlsLifecycleCollector AppStderr C:\ProgramData\ControlsLifecycle\collector\service.log
nssm start ControlsLifecycleCollector
```

Prefer `credential_target` over `AppEnvironmentExtra` if your policy forbids keys in the service
registry key.

### Option B: native pywin32 service

```
setx /M COLLECTOR_CONFIG "C:\Program Files\ControlsLifecycle\Collector\collector.toml"
collector-service.exe --startup auto install
collector-service.exe start
collector-service.exe stop | remove
```

Service name `ControlsLifecycleCollector`. The config path comes from `COLLECTOR_CONFIG`, or
`collector.toml` next to the exe. Start/stop messages go to the Windows Event Log. Set the logon
account in services.msc.

## Audit log (`state_dir/audit.jsonl`)

One JSON object per line: `ts` (UTC ISO-8601), `event`, plus fields. Events:

| Event | Fields |
|---|---|
| `collector_started` / `collector_stopped` | `folders`, `api_url` |
| `file_queued` | `path`, `sha256`, `size` |
| `file_duplicate` | `path`, `sha256` |
| `file_skipped` | `path`, `size`, `reason` (empty / too large / not well-formed XML) |
| `file_unreadable` | `path`, `error` |
| `uploaded` | `path`, `sha256`, `job_id` |
| `upload_retry` | `path`, `sha256`, `error`, `attempts`, `next_attempt_at` |
| `upload_rejected` | `path`, `sha256`, `error`, `status`, `code` |
| `upload_abandoned` | `path`, `sha256`, `reason` |
| `job_succeeded` | `sha256`, `job_id`, `devices` |
| `job_failed` | `sha256`, `job_id`, `code`, `message` |
| `tick_error` | `error` (exception type; the service keeps running) |

## Error codes

| Code | Raised when | Retryable |
|---|---|---|
| `COLLECTOR_CONFIG_INVALID` | config missing/invalid, key in file, key not found | no |
| `COLLECTOR_UPLOAD_FAILED` | network error, 5xx/429/401/403 (retryable); 400/413/415/422 (not) | depends |

## Development

```
pip install -e packages/parser -e services/collector[dev]
pytest services/collector     # no network: respx mocks HTTP, time is injected
```

## Tags map themselves (brief 281)

Racklore reads the PLC program (L5X, AML tag table, GX device comments) and proposes, per machine, the tag for
**running state, part count, fault code or word, cycle-complete pulse and e-stop**. Fixed rules only
(`parser.tagmap.rules`); each suggestion carries its evidence: the name word, the tag comment, the data type and
the rung that counts, pulses or interlocks it. AI never picks a tag.

1. **Review on one screen** (Connections wizard, "Map signals"): Accept all, fix the few, save. Saving stores the
   roles the API knows and downloads `signal-map.toml`.
2. **Use it on the collector:** put `signal-map.toml` next to the connection config and set
   `signal_map_file = "signal-map.toml"`. The runner then subscribes those addresses instead of asking the API.
   The file has no key that writes; unknown keys are refused.
3. **Confirm with live values:** `python -m collector.mapping watch --config line1.toml --map signal-map.toml
   --minutes 10 --out checks.json` reads the candidates for 10 minutes (subscribe only). A running bit that toggles
   with a count that only goes up is *confirmed*; a stuck bit, a count that goes down or stays flat while running,
   or an e-stop that reads active while the machine runs is *flagged* with the reason. Exit code 3 means something
   was flagged.

Read-only: nothing here writes a tag, downloads a program, changes a mode or acknowledges an alarm
(`tests/sources/test_no_writes.py` scans `collector.mapping`, including `signal_map.py` and `watch.py`).

## Test before you connect to a plant

See [docs/connect/test-before-plant.md](connect/test-before-plant.md): bad-day scenarios against a simulated line with ground truth, and a read-only soak on your own demo equipment.
