# 302 A collector you never have to visit

Why: the pilot plant may be hours away. Once the collector is installed, we must be able to update it, change what it reads and diagnose it without a site visit, while staying read-only toward the plant and outbound-only.

Own: `services/collector/src/collector/updates/**`, `services/collector/src/collector/diagnostics/**`, `services/api/src/api/routes/collector_fleet.py`, `apps/web/features/collector-fleet/**`.

1. **Auto-update:** the collector polls (outbound) for a signed release manifest; verifies the signature and hash, installs to a side folder, restarts as a Windows service, and rolls back on its own if the new version fails its health check within 5 minutes. Rings: canary site first, then all. Never updates during a plant's blocked windows (shift start, set per site).
2. **Config from the cloud:** tag maps and read settings are versioned in Racklore and pulled by the collector; every change is audited and can be reverted. No setting can enable a write.
3. **Diagnostics bundle:** one button on the fleet page asks the collector to upload logs, versions, buffer state, clock offset and connection tests, with secrets and IPs redacted; kept 30 days.
4. **Fleet page** (Racklore staff and tenant admins): every collector, version, ring, last heartbeat (291), pending config.
5. **Test:** unit tests for signature checks and rollback; e2e with plantsim: push a bad version, see rollback; push a tag-map change, see it applied without data loss.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need their `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
