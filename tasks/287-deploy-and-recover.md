# 287 Deploy and recover with confidence

Why: a live pilot needs a staging copy, safe migrations and a tested restore. Today deploys are manual and restore has never been rehearsed.

Own: `deploy/**`, `.github/workflows/deploy*.yml` (new), `docs/runbooks/deploy.md` and `docs/runbooks/restore.md`.

1. **Staging:** a workflow that builds the web and API images, runs migrations against a staging database, and smoke-tests the top 10 routes. Connection details live in repository secrets the owner sets; never committed.
2. **Safe migrations:** a CI check that every new migration is backwards-compatible for one release (no drop or rename without a two-step) and runs in under 30 s on the 274 load seed.
3. **Backup and restore drill:** a scripted restore of a nightly dump into a scratch database, with row counts and checksums compared, on a schedule. The runbook gives the exact steps and the time it took.
4. **Rollback:** a documented one-command rollback of the web and API to the previous release, tested in the staging workflow.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
