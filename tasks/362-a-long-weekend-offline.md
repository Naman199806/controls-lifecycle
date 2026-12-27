# 362 A long weekend offline

358 measured it: with the default buffer, a collector that cannot reach the server keeps about 36 hours for 14 machines and about 8 hours for 60. The health warning speaks of 7 days. A plant that loses its internet on Friday evening has lost part of Saturday by Monday. 358 says so honestly; this brief makes it rare.

1. Goal: 60 machines for 7 days on the default settings, within a disk limit the installer names (at most 2 GB). Measure rows, bytes and write speed first and put the numbers in the PR.
2. Store less per value before storing fewer values: addresses as numbers instead of text, times as differences, closed stretches packed. Every value comes back exactly: a property-based test over generated values proves it (see `.claude/skills/property-based-testing`).
3. If the disk limit is still reached, thin the oldest stretch of fast analog values before dropping anything. Never thin counters, states or faults. A thinned stretch is marked as thinned and that mark reaches the server. Nothing is averaged without saying so.
4. The limit is disk space, not rows, with a floor of free space the collector never uses. The heartbeat and `collector doctor` say "holds about N hours at the current rate", from the measured rate. The warning uses that number, not 7 days.
5. An upgrade keeps what is in the old buffer. A power cut in the middle of packing loses nothing: test it by killing the process.
6. After a long outage the upload catches up without slowing live values. Say how long 7 days for 60 machines takes.
7. The older buffers in `upload.py` and `mqtt/upload.py`: are they still reachable from the installed service? Give them the same rule or remove them.

Owns: `services/collector` buffer, upload order, heartbeat numbers and the rehearsal case. Read-only toward the plant. Not 357, 359 or `features/line-3d`.

Done means: tests first, a rehearsal case with a long outage, the Windows installer workflow green, docs in `docs/connect` and the collector's `CONTEXT.md`. Synthetic data only. No key-shaped literals. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
