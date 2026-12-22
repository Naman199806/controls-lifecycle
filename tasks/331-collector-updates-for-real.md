# 331 Collector updates, for real

Brief 326 made the collector accept only signed releases. Its notes say the chain around it is not connected: the collector service never starts `RemoteAgent` (from 302), the updater falls back to `GET /collector/releases/latest`, which the API does not serve, and nothing hosts the program file.

1. The service starts the fleet agent: check-ins, health and the offered release. If the agent fails, reading the plant goes on.
2. The API serves the newest signed offer and the file, to that plant's collector key only, outbound HTTPS from the plant, with resume for a slow line. The file is stored as it was signed; the API can neither sign nor alter it.
3. An admin picks which collectors get a release and when (302's rings), sees each one's version and the reason for a refusal, and can pause.
4. End to end on a real stack with a stand-in exe and a key made at run time: release, offer, download, verify, install, check-in with the new version; then a tampered file, a wrong key, a cut-off download and a broken new version that rolls back. No reading is lost during an update.
5. `docs/pilot/collector-install.md` and the questionnaire say what is now true, and what still waits for the founder: the two release keys and a code-signing certificate.

Never commit a key. Read-only toward plant systems. Owns: `services/collector` agent start-up and updater transport, the release routes, the fleet page and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
