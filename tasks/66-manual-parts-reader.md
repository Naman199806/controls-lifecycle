# 66 OEM manual and spare-parts-list reader

Why: for machines without PLC files, the parts list lives in the OEM manual (PDF). Turning it into a cited parts list gives every machine a bill of spares.

Own: `packages/parser/src/parser/documents/**` (new: PDF text + page extraction, deterministic) + tests, `packages/ai/src/ai/features/manual_parts.py` (new) + tests,
`services/api/src/api/routes/manuals.py` (new) + tests, `services/worker/src/worker/jobs_manuals.py` (new) + tests, `apps/web/features/manuals/**` (new), `apps/web/app/machines/[id]/manuals/**` (new),
`tests/e2e/test_manual_parts.py`, `docs/screenshots/66/**`.

- Upload a PDF manual or spare-parts list for a machine (size cap, PDF only, parsed safely: no external entities, no JavaScript execution; pypdf or pdfminer).
- Deterministic first: extract text per page; detect parts tables (part number / description / qty columns) with rules where possible.
- AI (`manual_parts`) proposes parts rows only where rules can't, each with the **page number and the exact quoted line** as evidence. Proposals go to the review queue; confirmed rows become the machine's spare-parts list (catalog parts with the manufacturer in full).
- Job-based (new job kind `extract_manual_parts`, under Integration notes), progress shown with JobProgress. Synthetic PDF fixtures generated in tests (reportlab).
- Web: Manuals tab on the machine page: upload, status, extracted parts with page links, "AI suggestion · needs review" labels.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (only brief 63 may edit it), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/**` (nav), `data/taxonomy/equipment.yml` and `db/migrations/0015_all_equipment.sql` (already merged: use them, do not change them).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only, no real customer data). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms in the review queue, fixed rules decide. No LLM or network in tests (FakeLLM, fake fetchers). Commit, push, open the PR. Final report under 200 words.
