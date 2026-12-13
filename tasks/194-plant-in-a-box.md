# 194 Plant in a box: break it here before a plant does

Why: before we connect to a real plant, every data path (OPC UA, MQTT/Sparkplug, SQL, historian, watched folder) must survive a bad day on the floor: network drops, PLC restarts, renamed tags, alarm floods, the API being down. Today each source has unit tests against a test server, but nothing replays a whole shift with faults and checks that what Racklore stored matches what really happened.

Own: a new `services/plantsim/**` package, `tests/e2e/test_plant_in_a_box*.py`, a new workflow `.github/workflows/plant-rig.yml`, `docs/connect/test-before-plant.md`. You may fix bugs the rig finds in `services/collector/**`, each with its own test and listed in the PR. Agents for 191 and 193 run in parallel and only touch the web app: stay out of `apps/web`.

1. **Simulated line with ground truth.** `plantsim` runs one packaging line from a seeded scenario: machine state (running, stopped, faulted, starved, blocked), good and reject counters, stop reasons, alarms. It writes a ground-truth log (every stop, count and alarm with true timestamps). Serve the same line at once over:
   - OPC UA (reuse the pattern in `services/collector/tests/opcua/opcua_testserver.py`; record any write attempt),
   - MQTT Sparkplug B (reuse the broker fixture from `services/collector/tests/mqtt/mqtt_fixtures.py`),
   - a SQL stop table (SQLite),
   - a watched folder of CSV stop-log exports.
2. **Bad-day scenarios** as small YAML files, each runnable alone:
   - normal 8-hour shift (time compressed);
   - network drop for 5 minutes, and a flapping link;
   - PLC restart: tags go Bad quality, counters reset to 0;
   - tag renamed or removed mid-shift; Sparkplug rebirth with new aliases;
   - alarm flood (500 alarms in 1 minute) and a stuck alarm that never clears;
   - out-of-order and duplicate messages; clock 3 minutes off; DST change at 2 a.m.;
   - NaN, negative and huge values; a unit change;
   - slow or locked SQL table; half-written CSV; same CSV dropped twice;
   - Racklore API down for 2 hours, then back (outbox must replay with no duplicates);
   - collector restarted mid-shift; outbox disk nearly full.
3. **Checks per scenario**, run against what the API actually stored (use the e2e test harness and Postgres the other e2e tests use):
   - no lost stops and no duplicate stops versus ground truth;
   - total counts and availability within 1 point of ground truth (or exactly the documented, expected gap, e.g. data missing during the drop is marked as missing, never filled in);
   - the health/connection page shows the right warning, and it clears when the fault ends;
   - zero write attempts to any simulated plant system;
   - the collector never crashes and memory stays flat.
4. **Report.** `python -m plantsim run --scenario all --report out/` writes a "Plant readiness report" (Markdown and JSON): one row per scenario, pass/fail, what was checked, what differed. Label it clearly as a simulated test, never as validation on a real plant.
5. **Real-equipment mode.** `python -m plantsim soak --opcua opc.tcp://host:4840 --minutes 60` (and `--mqtt`) runs the collector read-only against the user's own demo gear (Siemens S7-1200 with OPC UA, Ignition Maker Edition, Microsoft OPC PLC, Kepware demo). There is no ground truth there, so it checks: connects, browses, data quality, sample rate, reconnect after the user pulls the cable, zero writes. Same report format, labelled "soak on demo equipment".
6. **CI.** `plant-rig.yml`: run all scenarios on pushes that touch `services/collector/**` or `services/plantsim/**`, plus nightly. Keep a full run under 10 minutes with time compression.
7. **Docs.** `docs/connect/test-before-plant.md`: what each scenario proves, how to run it, how to run the soak against your own PLC, and how to read the report. Link it from `docs/collector.md`.
8. Tests first: unit tests for the scenario engine and ground-truth comparison, then one e2e test per scenario.

Done means: collector tests, plantsim tests and the new e2e tests pass locally (Python only; no browser specs needed). Normal PR listing any collector bugs found and fixed. Report under 200 words.
