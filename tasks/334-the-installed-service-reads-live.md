# 334 The installed service reads live data

Brief 331 noted it: the Windows service a plant installs reads export folders only. It starts no live connection, so a connection and tag map made on the web have nothing to run on. The live reading (OPC UA, MQTT, SQL, native PLC drivers) runs only from the command line. Check this first and write down what is true.

1. The service runs every live connection the plant has set up, beside the folders: it takes the approved map from the cloud, starts, stops and restarts a connection when the map changes, and one broken connection never stops the others.
2. Passwords and certificates for a connection are typed on the plant PC and stay there (the existing key store). The cloud never sees them. The web says "waiting for its password on the plant PC" until they are there.
3. The watchdog and the up / quiet / down health from 333, the buffer and the fleet agent work the same under the service.
4. The program that is really installed contains everything those sources need. Test the built exe, not only the Python code.
5. End to end: install the service's code, make a connection on the web, approve the map, see plantsim's values on the line's page; stop the PLC, restart the PC, change the map; nothing already read is lost.
6. `docs/pilot/collector-install.md`: the exact steps for a plant engineer, tried from an empty PC.

Read-only toward plant systems, always. Owns: `services/collector` service start-up, key store use, packaging, the connection's web status and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
