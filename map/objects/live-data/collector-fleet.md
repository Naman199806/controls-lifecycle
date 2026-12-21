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

- `fleet_collector` (one per tenant and site), `fleet_config` (versioned, revert makes a new version), `fleet_diagnostics` (kept 30 days), `collector_release` (global, no tenant; canary, all, halted).
- Releases are Ed25519-signed offline; the collector verifies signature and hash, installs to a side folder and rolls back by itself if the new version is not healthy in 5 minutes.
- Server: `store/collector_fleet.py`, `api/routes/collector_fleet.py`. Plant PC: `collector/updates/`, `collector/diagnostics/`.

## Connected to

- **joins:** [connection](../live-data/connection.md), [signal map](../live-data/signal-map.md) (a pushed tag map is also saved there)

## If you change this

- **Hits:** what every installed collector downloads, applies and uploads.
- **Does not hit:** readings already stored, or anything in the plant.

## See

- Source: [services/collector/src/collector/updates/agent.py](../../../services/collector/src/collector/updates/agent.py)
