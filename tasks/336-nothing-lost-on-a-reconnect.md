# 336 Nothing lost on a reconnect

Brief 333 left this open: when an OPC UA session drops and comes back, the collector reads current values only. What the plant published in between is gone, and the line's numbers have a hole.

1. After a reconnect, ask the server for the missed stretch when it keeps history (OPC UA HistoryRead), and use a longer server-side queue on the subscription so a short drop loses nothing even without history. Both are reads. Check what each vendor's server really supports and write it down with sources.
2. MQTT: a persistent session with QoS 1 where the broker allows it. Sparkplug: use the birth message and historical flag correctly.
3. Filled readings keep their own time, are never stored twice, and the roll-ups and KPIs for that stretch are worked out again.
4. A stretch that cannot be filled is shown as a gap on the line's page and in the KPI's trust label. Never drawn as a straight line and never counted as "running" or "stopped".
5. The chaos drill for a network drop between the PLC and the collector asserts all this, with and without history on the server.
6. Also fix two leftovers: the e2e modules that share a cached database engine (329), and `clock-repeat` runs nightly.

Read-only toward plant systems. Owns: the OPC UA and MQTT sources, plantsim's history option, the gap record and its display, the drill and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
