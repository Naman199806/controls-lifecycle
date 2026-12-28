# 368 Silence has a proof

A stopped machine often sends nothing. Since #447 the server takes silence as "nothing changed" only while the collector was heard without a break of 5 minutes (`heard_since`, `_heard` in `routes/connections.py`). That is a guess from outside. Two cases are still wrong: the internet is down for 10 minutes over a full hour while the plant PC keeps reading a stopped line (the stop is cut at the outage), and the PC was off and came back (the hour it returns is counted from its start, though nobody read then). Only the collector knows when it was reading. Let it say so.

1. The collector keeps, on its own disk, the stretches in which each connection was really being read: start, last moment known good, why it ended (stopped, source down, PC off). It survives a power cut: after one, the stretch ends at the last moment written, at most a minute early, never late.
2. It sends them with uploads and heartbeats, also after an outage, in order. A resend changes nothing.
3. The server uses them in place of `heard_since`. Inside a stretch, silence means nothing changed. Outside all stretches is "not read": the same gap that `connection_gap` and `store/not_read.py` already show. No second kind of gap.
4. A stop running when reading ended ends there and says "not read after this". If the machine is still stopped when reading returns, that is a new stop from the first reading. Never join them, never fill the hours between.
5. An older collector sends no stretches: today's rule stays for it.
6. Tests: a generated day of states, outages, power cuts, restarts and late uploads, in any batch size, compared with what the simulated machine did. Every minute is running, stopped or not read, and they add up to the day. Add the two cases above to the weekly rehearsal.

Owns: the reading stretches in `services/collector`, their fields, `_heard` and `_running` in `routes/connections.py`. Start after 367 is merged (both change the heartbeat). Needs a collector release. Migration number 0368.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
