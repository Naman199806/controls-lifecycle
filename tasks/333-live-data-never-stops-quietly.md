# 333 Live data never stops quietly

The clock drill (`tests/chaos`, clock_skew: the plant PC's clock is set 10 minutes ahead, then corrected) failed twice on Dec 22, out of about 16 runs that day. After the correction new readings did not reach the database for 15 minutes, while the collector's heartbeat looked healthy and no request failed. Both jobs were cut off before saving their logs, so the cause is unknown.

What is known (check it, do not trust it):
- In good runs the first reading after the correction is stored within 5 s, and nothing is lost by the end.
- No API error was logged by the drill, so it is not the KPI route. The collector's back-off and map refresh use the monotonic clock.
- `source.check()` reads the server's state node, so it proves the link, not that the data-change subscription still delivers. A subscription that has died on a live link would look exactly like this.
- `libfaketime` itself can upset thread waits. The cause may be the drill and not the product. Say which, with evidence.

1. Make it happen on demand: a fast test of the real collector against plantsim's OPC UA server, with the clock moved forwards and back many times, and a job that repeats the clock drill 10 times. Save the logs always.
2. Find the cause and fix it at its source. No retry or longer wait in the drill.
3. Whatever the cause, the collector must notice this state by itself: connected, tags that normally change, and nothing delivered for longer than they ever stay quiet (or a direct read that shows a newer value than the last one delivered). Then it subscribes again, reads the current values, writes why in its log, and the data-health page says it happened. A tag that is simply constant must not trigger it. Same for the MQTT and polling sources where it applies.
4. The heartbeat says "up" only when data is really being delivered; otherwise "connected, no new values since ...".
5. Tests: a subscription killed on a live link recovers with no reading lost that the server still held; a constant tag stays quiet; clock jumps of +-10 min and +-1 h.

Read-only toward plant systems. Owns: `services/collector` sources and runner, `tests/chaos`, the health fields they need and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
