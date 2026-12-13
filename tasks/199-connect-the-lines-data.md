# 199 Connect the line's data from the app

Why: the collector already reads OPC UA, MQTT/Sparkplug, SQL, PI/Canary and watched folders, but setting it up means editing config files. A line owner should connect a line's data from the app and see live values before trusting a KPI.

Own: a new `features/line-data/**`, `app/lines/[id]/data/**`, collector config endpoints only if needed (`services/collector` read-only browse/test commands, `services/api` connection routes), browser specs under your own names. Agents for 195 to 198 run in parallel: stay in your files. 194 (plant in a box) may change collector internals: coordinate via integration notes, don't refactor shared collector code.

1. **Connections page per plant:** add a source (OPC UA endpoint, MQTT broker, SQL query, historian, folder) with a Test button that shows connect/browse result in plain words. Secrets go to the collector's local config/env, never stored in the browser or shown again.
2. **Map signals to the line:** for each machine from the line setup (196), pick tags for State, Good count, Reject count, Stop reason, Alarms; browse the tag tree or search; preview live values for 30 seconds before saving.
3. **What you get:** a data checklist per line, e.g. "Availability: ready. Performance: needs ideal rate. Quality: needs reject count." Fixed rules.
4. **Health:** last value time, quality, gaps; warning when a mapped tag stops updating; links to the existing connection-down notifications.
5. Read-only: no tag writes, ever; a visible "Read-only connection" label; a test asserting no write calls.
6. Demo mode uses the line simulator, labelled sample.
7. Tests first: unit tests for mapping validation and checklist rules; collector tests for browse/test commands against the OPC UA test server; browser specs for add source, map, preview, phone 390px.

Done means: web tests, tsc, lint, collector and touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
