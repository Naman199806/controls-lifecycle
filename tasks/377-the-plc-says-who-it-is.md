# 377 The PLC says who it is

"Test on one machine" (374) says "looks like a real machine: no sign of a simulator", because the collector never passes on what the source says about itself. A plant's IT also asks "which device is this?", and a swapped PLC or a changed address goes unnoticed.

1. On connect the collector reads, never writes, what the source offers. OPC UA: `Server/ServerStatus/BuildInfo` (manufacturer, product, version), the namespace array and the server's own certificate fingerprint. Direct PLC drivers: the identity request of that protocol (vendor, product name, revision, serial). MQTT: the broker's version if it publishes one, and the Sparkplug node. Nothing offered is a normal answer.
2. Kept with the connection, with the time first and last seen. Shown on the connection page and on the test's result, in the source's own words, marked "as the source reports it". It is what the device claims, not a proof, and the page says that.
3. Known simulators and vendor emulators (a short list in one file, each with the source of the name) read as "simulator" in the test. Everything else shows its name instead of a guess.
4. When the identity changes, the connection says so once, with before and after and the time, to the people who get its connection alerts. Values keep coming; nothing is blocked. A firmware update is told apart from another device where serial or certificate allow it.
5. An older collector that sends none still works. A source that refuses the read, answers late or sends rubbish (long, binary, HTML) never stops the reading of values, and is shown as plain text.
6. The serial number is plant data: tenant only, in the export, gone with the connection, not in logs.

Owns: the collector's sources and uplink, the connection's identity (store, API, page), `what_it_is` in `routes/machine_tests.py`. Migration number 0377.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
