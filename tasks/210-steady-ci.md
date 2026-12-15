# 210 Steady CI: no test that passes or fails by luck

Why: CI now fails on runs that changed nothing related: the plant-in-a-box e2e fails a different bad-day scenario each run on GitHub (network_drop, tag_renamed, collector_restart, outbox_nearly_full: stops lost or shifted by minutes), and `packages/store/tests/test_notification_events_db.py::test_digest_facts_read_open_tickets_teams_and_signoffs` fails on CI (team members come back empty) but passes on a fresh local database. Flaky tests hide real bugs and slow every merge.

Own: `services/plantsim/**`, `tests/e2e/test_plant_in_a_box*.py`, `services/collector/**` only for clock/timing injection, `packages/store/tests/**` for the notification test, `.github/workflows/ci.yml` only for job settings. Others run in parallel: stay in your files.

1. **Plant-in-a-box deterministic:** the simulator, the collector and the outbox must all use one injected simulated clock in rig runs (no `time.time()`/`sleep` on the wall clock inside a scenario). Polling, reconnect backoff and outbox replay advance on simulated ticks. Same seed → same stored stops, byte for byte, on a slow runner and a fast laptop. Add a test that runs each scenario twice and compares results exactly.
2. **Find the real bugs first:** before changing timing, reproduce each CI failure locally under CPU throttling (e.g. `taskset -c 0` plus a busy loop) and decide: rig timing, or a real collector bug (lost stop on reconnect, reason dropped on a long stop). Fix real bugs in the collector with a test. Never loosen tolerances to pass.
3. **Store test isolation:** make the notification DB tests independent of other tests (own tenant, own users, no reliance on order); find why team members read back empty on CI (RLS role, shared tenant, or another test deleting rows) and fix the cause.
4. Run the e2e rig 5 times in CI on your PR (a temporary matrix) and show 5/5 green in the PR; remove the matrix before merge.

Done means: store, collector, plantsim and e2e tests green 5/5. Normal PR. Report under 200 words.
