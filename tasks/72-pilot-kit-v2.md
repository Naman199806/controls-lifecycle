# 72 Pilot kit v2 for every asset

Why: the pilot documents still describe a PLC-only product and a paid hosting setup. Plants and their IT teams need accurate, current documents.

Own: `docs/pilot/**` except `docs/pilot/guided-pilot.md` (brief 71), `scripts/sample_report.py` (new) + test, `docs/security-overview.md` if present at root, `docs/screenshots/72/**`.

- Update one-pager, pilot plan, security overview and security questionnaire: all equipment (asset lists, PLC projects, OEM manuals, photos), read-only, data flow (browser → Netlify → Render API → Supabase Postgres/Storage), where data lives, retention and deletion, RLS tenant isolation, AI usage (what is sent to the model provider, nothing used for training, AI proposes and people confirm), subprocessors list (Supabase, Render, Netlify, OpenAI) with links to their security pages.
- Add `data-request.md`: exactly which exports to ask a plant for and how to produce them (Maximo, SAP PM, Fiix, Studio 5000 L5X, TIA Portal AML, GX Works2 CSV, storeroom list, work orders), with what to strip (no personal data).
- Add `pilot-agreement-outline.md`: plain-language outline of a free pilot (scope, duration, data use, confidentiality, deletion at end). Mark clearly as not legal advice; to be reviewed by a lawyer.
- `scripts/sample_report.py`: generates a sample PDF and Excel risk report from the demo dataset using the existing report code, into `docs/pilot/sample/` (synthetic data only).
- No claims of certifications we do not have (no SOC 2 claim; say "planned").

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `data/taxonomy/equipment.yml`, and any file another wave-15 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms, fixed rules decide. No LLM or network in tests. Commit, push, open the PR. Final report under 200 words.
