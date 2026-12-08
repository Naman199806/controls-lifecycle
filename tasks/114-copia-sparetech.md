# 114 Integrations: Copia (PLC code) and SPARETECH (spare-part master data)

Why: Copia and SPARETECH are partners, not competitors. Copia already holds many plants' PLC projects with version history; SPARETECH cleans and enriches spare-part master data. Pulling from both means a plant that uses them is live on Racklore without uploading files, and we sell alongside them.

This brief OWNS: `packages/integrations/copia/**` and `packages/integrations/sparetech/**` (new, or under the existing integrations package if one exists; check `docs/ARCHITECTURE.md`) + tests, `packages/store/src/store/partner_links.py` (new) + tests, `db/migrations/0046_partner_links.sql` (tenant tables, RLS: partner_connection (partner, account label, scope, status, last_sync), partner_object_link (partner id ↔ our machine/part/project, last revision seen)), `services/worker/src/worker/tasks/partner_sync.py` (new) + tests, `services/api/src/api/routes/partners.py` (new) + tests, `apps/web/app/settings/integrations/partners/**` (new), `apps/web/features/partners/**` (new), `docs/integrations/copia.md`, `docs/integrations/sparetech.md`, `tests/e2e/test_partner_integrations.py`, `docs/screenshots/114/**`.

## Rules
- **Read-only.** We never write back to Copia or SPARETECH.
- **Use only their published or partner API documentation.** Do not guess endpoints. Build each client behind an adapter interface with a fake for tests, and put the real endpoint details in one file per partner with a link to the doc they came from. If a capability is not in their docs, leave it out and list it under Open questions.
- Tokens are stored encrypted per tenant (reuse the integrations secret store); never logged.

## Copia
- Connect an account; pick repositories/devices that map to our machines (auto-match by name, a person confirms).
- On sync (scheduled, plus webhook if their docs offer one): fetch the latest PLC project revision and feed it to our existing parsers (L5X etc.); new revisions feed PLC change tracking (brief 97) as a change with Copia's commit message and author.
- Troubleshoot: when we cite a rung, show "view in Copia" with a link to that revision.

## SPARETECH
- Connect an account; sync the cleaned material master (manufacturer, manufacturer part number, classification, lifecycle status where provided) for the plant's storerooms.
- Match their records to our parts by normalised catalog number (`normalize_catalog_number`); conflicts go to the review queue, never overwritten silently.
- Lifecycle or obsolescence data from SPARETECH is shown as a cited source in our risk and spares views; our own rules still decide the verdict.

## Done means
Adapter tests with fakes and recorded sample payloads written from their docs; store/API/worker tests incl. RLS; a no-write test; e2e: connect fake Copia and SPARETECH accounts → a new Copia revision appears as a PLC change → SPARETECH lifecycle data shows on a part with its source. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (112-115) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
