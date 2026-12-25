# Runbook: install the on-prem collector (Windows)

For the plant's IT or controls admin. You can do this alone in about 15 minutes. Background and
security posture for IT approval: [`docs/collector.md`](../collector.md).

**New install: use the MSI** and the steps in [pilot/collector-install.md](../pilot/collector-install.md), which are
tested every week on a real Windows machine. The `Setup.exe` described below is kept for sites that already use it:
it has no automatic updates.

The collector **only reads exported files** (`.L5X`, `.aml`, `.csv`) from folders you choose and
uploads them over outbound HTTPS. It **never connects to a PLC**, HMI, MES or CMMS, and it never
modifies, moves or deletes the files it reads.

## 1. Requirements

| Item | Needed |
|---|---|
| Machine | Windows 10 / Server 2016 or newer, 64-bit, always on (a utility server or the engineering PC) |
| Rights | Local administrator for install, update and uninstall |
| Network | Outbound TCP 443 to your API host (e.g. `api.example.com`), directly or through a proxy. No inbound ports. |
| Folders | The export folders, local or `\\server\share`. The service needs **read** only. |
| API key | Created by your Controls Lifecycle admin under **Settings > API keys** with scopes **`ingest:write`** and **`jobs:read`**. You see it once: keep it in a password manager until step 3. |
| Installer | `ControlsLifecycleCollector-Setup-<version>.exe` (from the "Collector installer" GitHub workflow artifact, or from us) |

## 2. Install

1. Right-click `ControlsLifecycleCollector-Setup-<version>.exe` > **Run as administrator**.
2. Windows SmartScreen may show "Windows protected your PC" if the build is not yet code-signed:
   click **More info > Run anyway** only if you got the file from us or your own build.
3. Wizard: **Next** > keep the folder `C:\Program Files\ControlsLifecycle\Collector` > **Install**.
   The status line shows "Registering the Windows service...".
4. Last page: the box **"Configure the collector now (API URL, API key, folders to watch)"** is ticked.
   Click **Finish**. A black console window opens: that is step 3.

What got installed:

| Where | What |
|---|---|
| `C:\Program Files\ControlsLifecycle\Collector\collector.exe` | the single program (CLI and service) |
| `C:\ProgramData\ControlsLifecycle\Collector\collector.toml` | config, no secrets |
| `C:\ProgramData\ControlsLifecycle\Collector\api_key.dpapi` | API key, encrypted with Windows DPAPI |
| `C:\ProgramData\ControlsLifecycle\Collector\state\` | offline upload queue and `audit.jsonl` |
| Service **Controls Lifecycle Collector** (`ControlsLifecycleCollector`) | Automatic (delayed) start at boot, runs as `NT SERVICE\ControlsLifecycleCollector`, restarts after a crash |

The `ProgramData` folder is locked to SYSTEM, Administrators and the service account; ordinary
users cannot read it.

## 3. Configure (first run)

The console window asks, one line at a time:

```
Controls Lifecycle collector: first-run setup
The collector only reads exported files from folders. It never connects to PLCs.
API URL (for example https://api.example.com): https://api.example.com
API key (input hidden; scopes ingest:write and jobs:read):            <- paste, nothing is shown
Folders to watch, one per line (local or \\server\share). Empty line when done.
  folder 1: D:\Exports\Line1
  folder 2: \\fileserver\plc-exports
  folder 3:                                                            <- just Enter
HTTP proxy (blank for none, e.g. http://proxy.plant.local:8080):
Saved C:\ProgramData\ControlsLifecycle\Collector\collector.toml and the encrypted key ...api_key.dpapi

Running doctor...
```

If doctor passes, the service starts and the window says `Service ControlsLifecycleCollector started.`
If something fails, every failed line has a `fix:` line under it (see step 4). Fix it, then run
`collector doctor` and `collector service start` from an admin prompt.

The API key is never written in plain text. To change it later: `collector configure --key-only`.
To change URL, folders or proxy: `collector configure --overwrite`.

Scripted / silent install (e.g. SCCM, Intune):

```
ControlsLifecycleCollector-Setup-0.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
cd "C:\Program Files\ControlsLifecycle\Collector"
type key.txt | collector configure --api-url https://api.example.com --folder D:\Exports\Line1 --api-key-stdin
del key.txt
collector doctor
collector service start
```

## 4. Verify

Open an **administrator** Command Prompt in `C:\Program Files\ControlsLifecycle\Collector`:

```
collector doctor
```

A healthy machine prints:

```
[PASS] config: C:\ProgramData\ControlsLifecycle\Collector\collector.toml
[PASS] folder D:\Exports\Line1: readable
[PASS] state dir C:\ProgramData\ControlsLifecycle\Collector\state: writable
[PASS] DNS api.example.com: resolves
[PASS] TLS api.example.com:443: TLSv1.3
[PASS] API key: found
[PASS] scope jobs:read: granted
[PASS] scope ingest:write: granted
8/8 checks passed
```

The scope checks send one harmless request per scope (an unknown job id, an empty upload). They
can never create a job.

Then:

1. **Services** (`services.msc`): *Controls Lifecycle Collector* is **Running**, Startup type
   **Automatic (Delayed Start)**.
2. Drop a known-good export (e.g. a copy of an `.L5X`) into a watched folder. After about
   `stable_seconds + scan_interval_s` (25 s by default), `state\audit.jsonl` gets a `file_queued`
   line, then `uploaded`, then `job_succeeded`.
3. In the web app, the device list shows the controller from that file.

Doctor runs as you (an admin). The service runs as `NT SERVICE\ControlsLifecycleCollector`. A
network share that you can read may still be closed to the service: see troubleshooting.

## 5. Update

Run the newer `ControlsLifecycleCollector-Setup-<version>.exe` as administrator. It stops the
service, replaces `collector.exe`, re-registers the service and starts it again. Config, key and
queue are kept, and the configure window does not open. Check with `collector --version` and
`collector doctor`. Files queued while the service was stopped are uploaded after the restart.

## 6. Uninstall

**Settings > Apps > Controls Lifecycle Collector > Uninstall** (or *Programs and Features*).

- The service is stopped and removed, and `C:\Program Files\ControlsLifecycle\Collector` is deleted.
- You are asked: *"Also delete the collector configuration, the encrypted API key and the upload
  queue?"* The default is **No**: config is kept for a reinstall. Choose **Yes** to wipe
  `C:\ProgramData\ControlsLifecycle\Collector`.
- Silent: `"C:\Program Files\ControlsLifecycle\Collector\unins000.exe" /VERYSILENT` keeps config;
  add `/PURGE` to delete it too.
- If the machine is being retired, also **revoke the API key** in Settings > API keys.

## 7. Troubleshooting

Start with `collector doctor`; every failure prints a `fix:`. Common cases:

| Symptom (doctor line or behaviour) | Cause | Fix |
|---|---|---|
| `[FAIL] config: Config file not found` | Setup was skipped | `collector configure` as admin |
| `[FAIL] API key: API key not found` | Key file missing | `collector configure --key-only` |
| `... could not be decrypted ... copied from another machine` | `ProgramData` was copied from another PC (DPAPI is per machine) | `collector configure --key-only` on this machine |
| `[FAIL] scope ingest:write: key rejected (HTTP 401)` | Wrong, revoked or other-environment key | New key with `ingest:write` + `jobs:read`, then `collector configure --key-only` |
| `[FAIL] scope ingest:write: key accepted but lacks scope` (HTTP 403) | Key made with too few scopes | Same as above |
| `[FAIL] DNS api.example.com` | No DNS for the API host | Ask IT for DNS, or set `proxy` |
| `[FAIL] TLS ...: SSLCertVerificationError` | Firewall inspects TLS | Install the firewall's root CA in *Local Computer > Trusted Root* |
| `[FAIL] TLS ...: TimeoutError` / `API unreachable` | Port 443 blocked | Allow outbound 443 to the API host or configure `proxy` |
| `[FAIL] folder D:\...: no read access` | ACL | `icacls "D:\Exports" /grant "NT SERVICE\ControlsLifecycleCollector:(OI)(CI)RX"` |
| Doctor passes but a `\\server\share` folder is never scanned | The service reaches shares as the **computer account** | Grant `DOMAIN\<MACHINE>$` Read on the share and folder |
| Service starts then stops | Bad config or key | Event Viewer > Windows Logs > Application, source `ControlsLifecycleCollector`: the error names the code; run `collector doctor` |
| File never uploads | Still being written, too large, or not valid XML | `state\audit.jsonl`: `file_skipped` gives the reason (`max_file_mb`, invalid XML) |
| `upload_retry` lines repeat | API down or key rotated | Queue keeps the files; fix the cause and they go out on the next pass |

Collecting info for support: send `collector --version`, the full `collector doctor` output and
the last 200 lines of `state\audit.jsonl`. None of these contain the API key or file contents.
