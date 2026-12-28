---
type: object
cluster: live-data
universe: live
status: stub
description: The cloud's record of each installed collector (version, ring, config, diagnostics) and the signed releases it may install.
entity: db/migrations/0302_collector_fleet.sql
---

# Collector (fleet)

One row per plant site's collector; the fleet page is `/admin/collectors`.

## Why this shape

The plant may be hours away, and we never connect into it. The collector asks (outbound only); the cloud answers with config, a release offer or a diagnostics request. Nothing in any of them can enable a write to a plant system.

## Shape

- `fleet_collector` (one per tenant and site), `fleet_config` (versioned, revert makes a new version), `fleet_diagnostics` (kept 30 days), `collector_release` (global, no tenant; canary, all, halted; pausable).
- Releases are Ed25519-signed offline (`packaging/release.py`); the collector verifies signature and hash, refuses older versions unless a plant administrator allows that one, installs to a side folder and rolls back by itself if the new version is not healthy in 5 minutes.
- Trusted keys (current and next) live in the program folder; a signed manifest can replace them. The MSI's nightly updater (`collector/updater.py`) applies the same rules (`collector/signing.py`).
- The API keeps the program file (brief 331, `api/routes/collector_releases.py`): parts in object storage under `platform/collector-releases/<sha256>/`, offered only when they hash to the signed manifest, served with Range to a plant's collector key.
- A release or one collector (`updates_paused`) can be paused. The installed service starts the agent and heartbeat (`collector/fleet_start.py`). A pushed tag map or read setting restarts the live connection it applies to (`collector/live/supervisor.py`).
- Server: `store/collector_fleet.py`, `api/routes/collector_fleet.py`. Plant PC: `collector/updates/`, `collector/signing.py`, `collector/updater.py`, `collector/diagnostics/`.

- The plant PC (brief 367): the heartbeat's `pc` block (`collector/pc_health.py`) is judged by `rules/plant_pc.py`, kept in `collector_pc` with the open problems (`api/plant_pc.py`, `store/collector_pc.py`), shown on the fleet page and the plant's status page, and told to admins by the worker (`worker/schedules/jobs.py`). A new field also goes in `docs/security/data-flow.md`.

## Connected to

- **joins:** [connection](../live-data/connection.md), [signal map](../live-data/signal-map.md) (a pushed tag map is also saved there)

## If you change this

- **Hits:** what every installed collector downloads, applies and uploads.
- **Does not hit:** readings already stored, or anything in the plant.

## See

- Source: [services/collector/src/collector/updates/agent.py](../../../services/collector/src/collector/updates/agent.py)
