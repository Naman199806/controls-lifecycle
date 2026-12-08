# 100 OEM and integrator portal (two-sided network)

Why: OEMs and system integrators own the manuals, fault codes and know-how; plants own the field failures. A portal where OEMs publish and see anonymised field data on their own machines makes both sides better and is hard to copy once OEMs are on it.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/store/src/store/oem.py` (new) + tests, `db/migrations/0034_oem_portal.sql` (tables with RLS: oem_org, oem_member, oem_product (model families), oem_publication (manual, fault code set, service bulletin) with versions, tenant_oem_share (a plant's opt-in per OEM and what it shares), oem_field_stat (aggregates only)), `services/api/src/api/routes/oem.py` (new) + tests, `packages/rules/src/rules/anonymise.py` (new: k-anonymity threshold (min 3 plants) before any aggregate is shown, no plant names, no free text) + tests, `apps/web/app/oem/**` (new, separate portal shell), `apps/web/features/oem/**` (new), `tests/e2e/test_oem_portal.py`, `docs/oem-portal.md`, `docs/screenshots/100/**`.

- **OEM side**: org signup (invite-only for now), publish manuals and fault-code sets per model (they feed the plant's troubleshoot and fault-code library as "published by the OEM", which outranks AI extraction), service bulletins that notify affected plants (machines matched by model).
- **Plant side**: opt in per OEM, choose what to share (failure counts by fault code and part, MTBF; never names, people, free text, or documents). Revocable anytime; shown in settings.
- **Field stats for the OEM**: only aggregates over at least 3 plants (rules.anonymise, tested): top fault codes per model, part failure intervals, common fixes (from approved root-cause categories, not text).
- Security: separate auth scope for OEM users; OEM users can never read tenant tables (RLS tests).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
