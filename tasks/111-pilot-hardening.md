# 111 Pilot hardening: SSO, security pack for OT review, export, and speed at line scale

Why: a plant's IT and OT security team signs off before a pilot. They ask the same questions: how do users sign in, what data leaves the plant, can you write to our PLCs, how do we get our data out, and does it stay fast with our real data.

This brief OWNS: `services/api/src/api/core/auth.py` (this wave only; others write notes), `services/api/src/api/core/sso.py` (new) + tests, `packages/store/src/store/tenant_admin.py` (new) + tests, `db/migrations/0044_tenant_admin.sql` (tenant_sso_config (provider, domain, enforced), export_request, deletion_request; RLS), `services/api/src/api/routes/tenant_admin.py` (new) + tests, `apps/web/app/settings/security/**` (new), `docs/security/**` (new), `tests/perf/**` (new), `tests/e2e/test_tenant_admin.py`, `docs/screenshots/111/**`.

## Work
1. **SSO**: OpenID Connect through Supabase Auth for Microsoft Entra ID and Google Workspace; per-tenant email domain; "SSO required" switch for admins; existing email login keeps working when SSO is off. Tests with a fake identity provider, no network.
2. **Security pack** (`docs/security/`): data-flow diagram, what is stored where, read-only proof (no write paths to PLC/MES/CMMS, how the collector is outbound-only, air-gapped mode), sub-processors, encryption, retention and deletion, incident response, a filled-in standard questionnaire (typical OT/IT security questions), each answer pointing to code or config.
3. **Export and deletion**: admin asks for a full tenant export (zip of CSV + JSON + uploaded files, signed link that expires); deletion request with a 7-day hold and an audit record.
4. **Audit export**: CSV of the audit log by date range.
5. **Speed at line scale**: a synthetic fixture (1 plant, 3 lines, 500 machines, 50,000 work orders, 5,000 parts, 2 years of KPIs); budgets: line overview API p95 < 300 ms, troubleshoot < 500 ms, search < 200 ms on CI hardware; fix the slow queries you find (indexes go in 0044).

## Done means
Auth/SSO tests with the fake provider; store/API tests incl. RLS for export and deletion; perf tests run in CI as a separate job with the budgets; e2e: enable SSO for a domain, export a tenant, request deletion. Security docs reviewed for accuracy against the code. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (107-111) owns. Exception: brief 111 owns `services/api/src/api/core/auth.py` this wave.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
