---
type: object
cluster: live-data
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: A frozen group of readings on the plant PC, resent with the same id until the API acknowledges it.
entity: services/collector/src/collector/mapping/buffer.py
---

# Edge buffer batch

Deleting a company (brief 303) deletes its collector keys, so buffered batches are refused; the buffer on the plant PC is not wiped by the server.

The batch lives in the collector's SQLite file (`SignalBuffer`), never in the cloud.

## Why this shape

Exactly once, in order: a batch is frozen the first time it is asked for (UUID and row range saved), so a lost answer or a restart resends the same batch and the API dedupes. Nothing is evicted by age, only by the disk cap, and an eviction of rows under 7 days old raises a warning.

## Shape

- `SignalBuffer` store-and-forward in SQLite (`buffer.py:63`).
- Uplink posts oldest first, at most 5000 values per call (`mapping/uplink.py:112`; contract in `routes/connections.py:688`).
- `Outbox` for file uploads, with capped backoff (`outbox.py:43`, `:38`).

Citations: `services/collector/src/collector/mapping/buffer.py:63`; `services/collector/src/collector/outbox.py:43`; `services/collector/src/collector/mapping/uplink.py:112`

## Connected to

- **owned-by:** the collector on one plant PC
- **looks-like-but-is-not:** [reading](../live-data/reading.md) (the cloud-side row)

## If you change this

- **Hits:** the retention promise, the health report to data-health, batch size and dedupe on the API.
- **Does not hit:** the signal map (a map change does not reshape frozen batches).

## Points in from outside

- **Plant PCs** run installed collectors with a buffer file on disk; changing the batch id or row format breaks resend after an upgrade.

## Surfaces

| Surface | Role |
|---|---|
| Collector | writes and sends |
| API | dedupes on (connection, address, ts) |

## See

- Source: [services/collector/src/collector/mapping/buffer.py](../../../services/collector/src/collector/mapping/buffer.py)
