# 303 The customer owns their data

Why: every IT and legal review asks what happens to the plant's data at the end of a pilot. We need a one-click export, a provable delete and clear retention, before the first pilot signs.

Own: `packages/store/src/store/tenant_export.py`, `packages/store/src/store/tenant_delete.py`, `services/worker/src/worker/jobs/tenant_*.py`, `apps/web/features/admin-data/**`, `docs/security/data-lifecycle.md`.

1. **Export everything:** a tenant admin starts a full export (CSV per table plus Parquet for readings, files and photos, a manifest with row counts and checksums); runs as a job, emailed link valid 7 days, audited.
2. **Delete for real:** a two-person confirmation (admin requests, second admin approves, 7-day hold with cancel) then deletes every row, file and backup reference for the tenant; produces a signed deletion certificate listing counts per table. Partitions (293) and the edge buffer are included; collectors are deauthorised.
3. **Retention settings** visible and editable per tenant (readings, photos, audit log), shown on the trust page.
4. **Test:** a store test that seeds every tenant table (generated from the schema, so a new table without delete handling fails the test), exports, deletes, and proves zero rows remain for the tenant and other tenants are untouched.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need their `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
