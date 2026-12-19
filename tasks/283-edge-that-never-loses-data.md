# 283 An edge that never loses data

Why: plant networks drop, PCs restart and clocks drift. Real-time numbers are only accurate if every sample arrives once, in order, with the right time.

Own: `services/collector/src/collector/outbox.py`, `mapping/buffer.py`, `uplink.py`, and API ingest routes.

1. **Store and forward:** buffer at least 7 days on disk with a size cap and oldest-first eviction warnings. Deliver exactly once (idempotent batch ids), in order per machine. Backfill after an outage marks the data late but valid.
2. **Time you can trust:** timestamps taken at the edge from the PLC where the protocol gives them, otherwise the collector clock. Clock-skew detection against the server and NTP with a visible warning. Plant time zone and daylight-saving tests.
3. **Derivation at the edge:** running, stopped, starved and blocked states derived by fixed rules from mapped signals, with debounce. Micro-stops are counted, not lost.
4. **Health:** samples per minute per machine, lag, buffer depth and last error, sent with each batch, and shown in data health.
5. **Chaos tests:** kill the network for an hour, restart mid-batch, skew the clock by 5 minutes. Zero lost or duplicated samples.

Hard rule from CLAUDE.md: read-only toward plant systems, always. No code path may write a tag, download a program, change a mode or acknowledge an alarm; a test proves each driver has no write call. Synthetic data and simulators only. Done means: your own unit tests, tsc and lint where web is touched, and simulator tests in CI. Normal PR, report under 200 words.
