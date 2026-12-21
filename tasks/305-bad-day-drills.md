# 305 Bad-day drills

Why: in a pilot, things break at the worst time: the API restarts mid-shift, the database fails over, the plant PC loses power, the network flaps for an hour. We must prove no data is lost and the right people hear about it.

Own: `tests/chaos/**` (new), `.github/workflows/chaos.yml` (nightly), `docs/runbooks/bad-days.md`.

1. **Drills against the docker stack with plantsim streaming:** kill and restart the API during ingest; restart Postgres; kill the collector without shutdown (power loss) and bring it back; drop the network for 60 min then restore; fill the collector disk to 95%; skew the plant PC clock by 10 min.
2. **For each drill assert:** no reading lost or duplicated (count against plantsim truth), live numbers recover within 2 min of recovery, the ops alert (291) fires and clears, the plant sees a plain-words status, not an error page.
3. **Report** per drill in the job summary: time to detect, time to recover, data lost (must be zero).
4. **Runbook:** what an engineer does in each case, read-only toward the plant.
5. Runs nightly and on PRs touching the collector, ingest or store; under 30 min.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need their `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
