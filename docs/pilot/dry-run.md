# The pilot dry run (brief 285)

Every pilot piece is tested alone. The first real pilot crosses all of them in one go. The `pilot-dry-run` workflow
rehearses that path so nothing breaks between the pieces. **Simulated**: synthetic data, simulators on localhost,
nothing written to any plant system. It is never validation on a real plant.

Run it yourself: `pytest tests/pilot` (add `STORE_TEST_DATABASE_URL` to include the IT self-check hop; set
`PILOT_REPORT_DIR` to keep the report and the sample case-study files).

## The ten hops

| # | Hop | What it does | What it asserts |
|---|---|---|---|
| 1 | Start the simulators | plantsim's OPC UA server and an S7 simulator (280) | both read with good values; the S7 sim sees only read requests |
| 2 | Install the collector | the config 277 writes, a key, `collector doctor`, a `[[plc]]` table | the key is encrypted at rest; doctor catches a key without the ingest scope and is green with the right one; the PLC is read within its poll budget |
| 3 | Map the tags | 281 suggests a mapping from a synthetic L5X, a person adds the reject counter, 10 minutes of values | every role has evidence; the saved collector map has the accepted signals; the live watch confirms the Filler |
| 4 | A live shift over OPC UA | plantsim's `network_drop` scenario through the real OPC UA wire and collector | stops and counts stored by the API equal what the simulated line did |
| 5 | 30 days through the edge | 30 compressed days through the collector's `SignalBuffer` and `Uplink` into the real connection routes, with the network down 90 minutes, one answer lost, and two restarts | nothing lost, nothing stored twice, backfill flagged late, edge health delivered, stops, availability and counts equal ground truth |
| 6 | Live numbers (284) | **skipped until 284 merges** | the report says so; the hop fails loudly the day a live module appears so it gets wired |
| 7 | Weekly review and pilot scorecard | the weekly review for 4 weeks, a locked 28 day baseline, the scorecard (278) | sample label, four KPIs, scorecard status ok with minutes recovered and a confidence statement |
| 8 | Numbers agree | each week on the simulated line, the rules, the API's line page, the review page and the scorecard (273) | equal at the printed precision; the scorecard differs from the review only by stops that cross Monday, and the difference is computed; the roll-up is the formula over summed parts |
| 9 | Sign-off and case study | approve with the digest that was shown, export the draft | a stale digest is refused; the audit trail verifies; the draft is anonymous and uses the approved number; a disputed line gives nothing |
| 10 | IT self-check | `/security/self-check` on a migrated database (276) | TLS, row-level security, audit, backups and outbound-only collector all ok. Skipped (and said so) without a database |

When a hop breaks, the hops after it are listed as *not run* and name the hop that broke first.

## Time budget

Under 20 minutes on CI. The report prints each hop's time and the total; the run fails when it goes over (`BUDGET_S` in
`tests/pilot/hops.py`). Time is compressed: only timestamps are simulated, and the collector flushes every 30 simulated
minutes instead of every few seconds, so a value may wait an hour before it counts as backfill.

## When it runs

Nightly, and on pull requests that touch the collector, the edge, plantsim, the rules, reports, the tag mapper, the
connection routes or the pilot, impact, go-live and IT-review web features.

## What the dry run stands in for

- Hop 5 feeds the edge pieces and the real API routes directly. The OPC UA wire is exercised by hop 4, not for 30 days
  (a full simulated hour costs about a second on the rig, so 30 days would be about 12 minutes).
- The API runs on the e2e in-memory store stand-ins, as plantsim does. The IT self-check hop is the one that uses Postgres.
- The S7 simulator proves 280's driver and `doctor`; the 30 day stream is addressed by the mapped tag names.
