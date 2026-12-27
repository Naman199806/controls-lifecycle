# 367 The plant PC warns before it fails

`docs/runbooks/bad-days.md` names a gap: no alert watches the plant PC's free disk space. The collector is one Windows PC in a cabinet that nobody looks at. If it fills up, restarts every night or loses its service, we should say so days before the data stops.

1. The heartbeat carries: free disk and how fast it shrinks, the collector's memory, starts in the last 7 days and why (update, power, crash), how long Windows has been up, a pending restart, the service's start setting. Nothing about the person, the network or other programs.
2. Fixed rules with written limits: "Disk full in about 5 days at this rate", "Restarted 4 times this week, always near 2:00", "Will not start after a restart". A cause is named only when it was measured.
3. One notice per problem to the plant's admin and to us, none at night unless data is about to be lost, cleared by itself when it is fixed. Use the alert rules and routing that exist.
4. The fleet page and the plant's own page show the same line, with what to do in three steps a plant's IT can follow.
5. The IT security pack lists every new field that leaves the plant, and why. An older collector shows "not reported", never "fine".
6. Tests: a disk that fills slowly, one that is suddenly full, a crash loop, a clean nightly restart (not a problem), a removed service. The Windows installer workflow checks the start setting for real.

Owns: heartbeat fields, their rules and notices, the fleet page's lines. Not clocks (366). Read-only on the PC outside our own folder. Migration number 0367.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
