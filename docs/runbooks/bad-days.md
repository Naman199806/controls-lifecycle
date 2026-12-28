# Bad days: what to do when something breaks mid-shift

Brief 305. Eight failures we drill every night (`.github/workflows/chaos.yml`, `tests/chaos/`), and what an engineer does
for each. **Everything here is read-only toward the plant:** never restart, write to or reconfigure a PLC, HMI, MES or
CMMS. You may restart our own things: the API, our database, and the Racklore services on the plant PC.

Alerts and their first checks are in [on-call.md](on-call.md). Where you look: `/admin/ops` (all sites), the line's
data-health page, and the plant's own page `/trust/status/<tenant id>` (up, degraded or down, nothing else).

## Know before you start

- **The plant PC buffers on disk** and sends oldest first. A network or API outage delays data; it does not lose it.
  Do not delete `connection-*.sqlite` in the collector's state folder: that is the only copy of unsent readings.
- **The heartbeat is its own process.** The installed collector service does not start it. "Site silent" only works if
  `python -m collector.heartbeat --config collector.toml --site "Plant / Line"` runs on the plant PC too.
- **Ops alerts live inside the API.** While the API is down they cannot fire, and after a restart they start empty until
  the next heartbeat (status page may say "No status for this plant" for up to 60 s). The outside checker
  (`ops/synthetic/checker.py`) is what tells you the API is down, so it must be running.

## API down or restarted

1. You see: the synthetic checker e-mail; pages say "Cannot reach the server".
2. Check `GET /health`, then the API logs. Restart or roll back the API ([deploy.md](deploy.md)).
3. Do nothing on the plant PC: the collector keeps the readings and retries (waits double, up to 30 s).
4. Confirm: the checker sends "recovered"; data health shows the newest values within 2 min.

## Database down or restarted

1. You see: the synthetic checker e-mail; pages show errors in plain words. `/health` and `/ready` can stay green:
   readiness does not check the database, so trust a data page, not those two.
2. Check the database, then restart it or restore ([restore.md](restore.md)).
3. The collector keeps readings and retries. No action on the plant PC.
4. Confirm as above. If the API still errors once the database is back, restart the API.

## Plant PC lost power (or the collector was killed)

1. You see: **site silent** after 5 min; the plant page says Down.
2. Ask the plant to check the PC has power and network. Start the Racklore services (they should start with Windows).
3. What was buffered before the cut is sent after the start. Readings the PLC produced **while the PC was off** were not
   read by anyone. If the plant has a historian, backfill that time range (`collector/sources/historian/backfill.py`,
   see [../collector.md](../collector.md)); if not, tell the plant which hours have no data.
4. Confirm: the alert clears, data health is fresh.

## Network down (plant PC cannot reach us)

1. You see: **site silent** after 5 min; the plant page says Down. The PC itself is fine.
2. Ask plant IT to check outbound HTTPS from the plant PC: `collector doctor -c collector.toml`.
3. Do not restart or reinstall while cut off; the buffer is filling and safe. `collector doctor` says how many
   hours it holds at the current rate (at most 2 GB of disk, `buffer_max_mb`, leaving 1 GB free).
4. When the link is back the backlog uploads, flagged late. The collector tries at least every 30 s, so nobody needs to
   restart it.

## Plant PC disk nearly full

1. You see: a **Plant PC** line on the Collectors page and on the plant's own page ("Disk full in about 5 days at this
   rate"), and one notice to the plant's admins and to us (brief 367; limits in `packages/rules/src/rules/plant_pc.py`).
   An older collector shows "Not reported": then watch for it on the PC, or for eviction warnings in data health.
2. Free space outside the collector's state folder (old logs, installers, exports the plant agrees to remove).
3. Never free space by deleting the collector's buffers.
4. **A completely full disk stops the collector** (it exits with "database or disk is full"; seen in a drill). You will
   see **site silent** only if the heartbeat stops too. Free space, restart the collector, confirm data health; readings
   from the stopped time follow the "lost power" steps.

## Plant PC clock wrong

1. You see: **clock drift** (over 2 s); the plant page says Degraded. Data health warns from 60 s.
2. Ask plant IT to fix time sync (NTP) on the plant PC. Do not change the PLC's clock.
3. Readings stamped by the PLC or server keep their own time. Readings stamped by the PC are shifted by the measured
   skew before upload.
4. Confirm: the alert clears within a couple of minutes.

## Connected, but no new values

1. Data health says **connected, no new values since ...**: the link is up and nothing has changed. Normal when the line is stopped; otherwise check the PLC program.
2. It says **the collector subscribed again**: values stopped arriving and the collector repaired it. Readings that changed in between and that the server no longer holds are missing; recover them from a historian. Repeats mean the server or network needs looking at.
3. A clock drill that does not recover: the job log says which readings are not stored (one missing reading fails it as much as a full stop), and `diag.txt` and `stack.log` are saved with the run.

## The link between the PLC and the plant PC drops

1. The collector reconnects by itself and first recovers what it can (the server's queue, then its history). Nothing to do if no gap appears.
2. **A stretch was not read** on the line's page: nothing could give those values back. It is left out of running and stopped time. Recover it from a historian if the plant has one.
3. Gaps after short drops mean the server's queue or session limits are too small: see [docs/connect/opcua.md](../connect/opcua.md).

## Running a drill yourself

Needs Docker and, for the disk drill, a small disk mounted at `tests/chaos/out/state` (see `chaos.yml`; the drill
refuses to fill a disk over 1 GB).

```
pip install -e packages/parser -e packages/rules -e packages/store pyyaml "psycopg[binary]" httpx playwright
python -m playwright install chromium
python tests/chaos/drill.py run api_restart    # or postgres_restart, power_loss, network_drop, disk_full, clock_skew, plc_drop_history, plc_drop_no_history
```

The report gives time to detect, time to recover and readings lost, counted against what the simulated PLC published.
A **KNOWN GAP** is a failure we have found and not yet fixed (`KNOWN_GAPS` in `tests/chaos/core.py`). Lost data is never
excused.
