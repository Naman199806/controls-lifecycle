# collector

One job: the on-prem, read-only agent on a plant PC: watches export folders and reads PLC, OPC UA, MQTT, SQL and MES sources, then uploads over HTTPS.

## Reads
- Export folders and plant sources (`src/collector/sources/`, `opcua/`, `mqtt/`, `mapping/`), read only.
- Historians (AVEVA PI Web API, Canary, InfluxDB v2, Ignition) live and, for backfill, recorded history in pages (`src/collector/sources/historian/`). GET only; the one POST is InfluxDB's query API, with a fixed read-only Flux allow list.
- The signal map a person confirmed, fetched from the API (`mapping/uplink.py`).

## Does
Normalises values (`normalize/normaliser.py`), keeps them in a local SQLite buffer (`mapping/buffer.py`) and outbox (`outbox.py`), uploads oldest-first with frozen batch ids.

## Delivery watchdog (brief 333)
`mapping/watchdog.py`: a link that answers does not prove values arrive. Sources with a direct read (OPC UA, SQL, MES, historians) are read now and then; a value that differs from the last delivered one, with nothing arriving for the grace time, means subscribe again, take the current values and say why (log, data health). A constant tag never differs. MQTT has no direct read: it subscribes again when every tag that normally changes is quiet longer than ever (at least 10 min). Health says "quiet" after 2 min with nothing new, not "up". The API must be updated before a collector that sends this.

## Writes
HTTP requests to the API only; its own local SQLite state and the backfill progress file (`backfill.py`, JSON in `state_dir`). Never writes to a PLC, MES or CMMS.

## May import
Layer `api | worker | collector`: may import `parser` for local pre-checks. Forbidden: `api`, `worker`, `ai`, `store`, `rules`, `jobqueue` (contract `collector-http-only`).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `collector` in `.github/workflows/ci.yml` (`pytest -q`). Installer: `.github/workflows/collector-installer.yml`.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

## Fleet (brief 302) and signed updates (brief 326)
`updates/` updates and configures the collector from the cloud (`python -m collector.updates agent|apply|keygen|sign`): signed releases, side-folder install, 5-minute rollback, blocked windows, a strict config allow list. `diagnostics/` builds the redacted support bundle.

**Brief 331.** The installed service (`service.run_service`) starts `fleet_start.py`: the fleet agent and the heartbeat, each in its own thread, so a broken agent never stops the reading. `collector-updater.exe` signs in with the collector's key (`keystore.py`), resumes a cut download, honours blocked windows and rolls back a version that does not check in. Keep `updater.py`'s imports light: `updater.spec` leaves out paho, asyncua and protobuf.

## Live connections in the service (brief 334)
Before this brief the installed service read export folders only; live reading ran from the command line (`python -m collector.mapping`, or the separate `mapping.service`, which is not in the MSI), and the native PLC drivers were run by nothing. Now `service.run_service` (and `collector run`) starts `live/supervisor.py`: every connection that is set up on this PC and still on the web, one thread each, so a broken one never stops the others. `live/settings.py` keeps the address in `<data dir>/connections/<id>.toml` and the password, token or connection string beside it with DPAPI; `live/cli.py` is `collector connection list|set|password|remove`. It restarts a connection when its local files or a pushed fleet config change, stops one removed here or deleted on the web, and reports `waiting` for one not set up or without its password. `mapping/runner.py` keeps the approved map on disk, so a restart without internet still subscribes. Buffers are `state/connection-<id>.sqlite`, which the heartbeat already counts. The exe carries asyncua, psycopg and pyodbc (SQL Server and MySQL also need their ODBC driver on the PC); `collector selftest` and `packaging/exe_smoke.py` check the built exe.

`signing.py` is the one check that a release is ours (current and next public key). Both `updater.py` (the MSI's nightly exe) and `updates/installer.py` use it, and both refuse older versions unless an administrator allows that one. Trust decisions are read only from the program folder, never from the data folder the service account can write. `packaging/release.py` builds, signs, verifies and publishes; keys: `docs/runbooks/collector-release-keys.md`.

## Installed on a real Windows PC, weekly (brief 337)
`packaging/rig/` installs the MSI on a throwaway GitHub runner (it refuses to run anywhere else) against a real API and Postgres behind an inspecting proxy: the guide's own steps (the block marked in `docs/pilot/collector-install.md`), folder and OPC UA reading, fleet page, no internet, restart, kill, signed update, rollback, uninstall, virus scanner on, and memory / CPU / disk after reading 1,000 tags. A failure on main goes into the nightly issue. Clients to our API take their roots from `tls.py` (the Windows store and the shipped list); `mqtt/upload.py` does not yet.

## A full buffer (brief 358)
Past `buffer_max_rows` (2,000,000; about 175 MB on disk) the oldest values are dropped. The stretch is written as a gap in the same transaction, so it survives a restart and is posted before the values; the newest dropped value of each address is kept, so what the source still showed is right afterwards. At about 1.1 values a second per machine (a part counter that changes each second, a reject every ten, as in the rehearsal) the default holds about **36 hours for 14 machines and 8 hours for 60**, less than the 7 days the health warning speaks of. Faster counters or analog tags shorten it in proportion.

A Sparkplug node that sends values by number before this collector heard it announce them is listed in health (`waiting_nodes`) for the connect page. The collector does not ask it to announce itself.

## A dropped link (brief 336)
OPC UA: the runner calls `suspend()` (socket closed, session left open), then `resume()` (TransferSubscriptions) and `catch_up()` (HistoryRead from the last delivered value). MQTT: persistent session, QoS 1. What cannot be got back becomes a `SourceGap`, kept in the buffer and posted to `.../collector/gaps` before the values. The buffer also remembers the newest time per address and the last good check, so a restart catches up too. Vendor support: [OPC UA](../../docs/connect/opcua.md), [MQTT](../../docs/connect/mqtt.md). Update the API before the collector; an older API answers 404 and the gaps wait.
