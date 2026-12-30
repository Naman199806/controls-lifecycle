# collector

One job: the on-prem, read-only agent on a plant PC: watches export folders and reads PLC, OPC UA, MQTT, SQL and MES sources, then uploads over HTTPS.

## Reads
- Export folders and plant sources (`src/collector/sources/`, `opcua/`, `mqtt/`, `mapping/`), read only.
- Historians (AVEVA PI Web API, Canary, InfluxDB v2, Ignition) live and, for backfill, recorded history in pages (`src/collector/sources/historian/`). GET only; the one POST is InfluxDB's query API, with a fixed read-only Flux allow list.
- The signal map a person confirmed, fetched from the API (`mapping/uplink.py`).

## Does
Normalises values (`normalize/normaliser.py`), keeps them in a local SQLite buffer (`mapping/buffer.py`) and outbox (`outbox.py`), uploads oldest-first with frozen batch ids. Before a visit (brief 378): `reach.py` is `collector reach <address>`: no config, key, internet or service. One address, the usual protocol ports only, one connection at a time, 60 s at most, only reads. It reuses the drivers in `sources/` and the naming rules in `parser.tagmap`, and writes one text file (no password, at most five tag values). The web page of the same brief is `apps/web/features/before-visit/`; their supported list is `docs/connect/field-guide.md` section 6. A new driver changes all three.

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

## A long time offline (briefs 358, 362)
The limit is disk space (`space.py`): 2 GB for all buffers of the state folder, 1 GB of the disk left free (`buffer_max_mb`, `buffer_free_floor_mb`; `buffer_max_rows` only if someone sets it). A backlog past 10,000 values is packed in stretches of 5,000 (`mapping/pack.py`, lossless, property-tested), in the same transaction that removes the unpacked rows. A value then takes about 3.5 bytes (counters and states) to 6 bytes (with full-precision analog values), against about 104 before. At the limit: thin the oldest `speed` values (first, last, lowest, highest of each minute; marked in `thinned`, posted to `.../collector/gaps` with `thinned`), and only then drop the oldest stretch (a gap). The server logs a thinned mark; it is not a gap. A batch the server refuses for good is also recorded as a gap. After 2 h offline the queue splits into a live lane and a backlog lane, each oldest first; a live lane waiting more than 90 s moves up to what is read now, and a live upload never takes two turns in a row, so a slow server still gets the backlog (363); a 429 waits as asked; a backlog batch goes out on its own thread and the live lane keeps going beside it while the server holds it (372); the API bounds the rebuild of a backfill batch that has newer values far ahead of it. The heartbeat and `collector doctor` say "holds about N hours at the current rate". `tests/rehearsal/outage.py` runs 7 days of 60 machines. A collector rolled back to an older version keeps packed values on disk but sends them only once updated again.

The `opcua` and `mqtt` commands (not in the installed service) keep `upload.LiveBuffer`: same disk limit, states never dropped, dropped samples marked as the tag `collector_dropped_values`.

A Sparkplug node that sends values by number before this collector heard it announce them is listed in health (`waiting_nodes`) for the connect page. The collector does not ask it to announce itself.

## The plant PC's own facts (brief 367)
`pc_health.py` puts a `pc` block in the heartbeat: free disk and its shrink rate, own memory, starts in 7 days and why, Windows uptime, pending restart, our service's start setting. Read only outside the state folder; `pc-starts.json` and `pc-disk.json` are its files. `collector pc` prints it. The fields are listed in `docs/security/data-flow.md`; add one there when you add one.

## A dropped link (brief 336)
OPC UA: the runner calls `suspend()` (socket closed, session left open), then `resume()` (TransferSubscriptions) and `catch_up()` (HistoryRead from the last delivered value). MQTT: persistent session, QoS 1. What cannot be got back becomes a `SourceGap`, kept in the buffer and posted to `.../collector/gaps` before the values. The buffer also remembers the newest time per address and the last good check, so a restart catches up too. Vendor support: [OPC UA](../../docs/connect/opcua.md), [MQTT](../../docs/connect/mqtt.md). Update the API before the collector; an older API answers 404 and the gaps wait.

## When it was reading (brief 368)
Who the source says it is (brief 377): `Source.identify()` asks with reads only (`sources/identity.py` makes it plain text); `mapping/runner.py` asks once per connect and sends it with the heartbeat. It never stops the values.
Table `reading` in each connection's buffer file: start, last moment known good (written at most 20 s late, so a power cut loses under a minute), why it ended (`stopped`, `source_down`, `power_off`). Sent oldest first as `reading` in uploads and heartbeats until the server has it; a resend is the same stretch by its id. After a dropped link a source that accounts for what it missed (OPC UA, MQTT, historians) carries the stretch on and names what it could not get back as a gap; other sources leave the hole. An older API answers 422 and gets the same request without `reading`.

## Source clock (brief 366)
`mapping/clock.py`: for each live source, how far the time a fresh value carries is from when it arrived (server time), sent as `source_clock` in the connection health. Only subscription or query values count: the first value of a subscription, the settle time after (re)subscribing, catch-up and historical values do not. No value is changed. `collector doctor` checks this PC's own clock, in the fleet page's words.
