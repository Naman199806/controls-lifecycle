# 106 Engineering library and machine knowledge: upload, edit, revise, export

Why (founder feedback): a line owner needs everything about their line in one place: maintenance documents, knowledge, PFMEAs, DFMEAs/equipment FMEAs, DOEs, designs, fixtures, old → new revisions; and each machine needs editable knowledge that keeps improving. Navigation stays simple: Line › Engineering and Machine › Knowledge (tabs added by brief 104; this brief builds the pages).

Own: `db/migrations/0039_library.sql` (tenant tables, RLS: `library_item` (scope line|machine, scope_id, kind, title, tags, current_revision), `library_revision` (item, rev label e.g. A/B/C or 1.0/1.1, file ref or structured body JSON, change note, status draft|released|superseded, released_by/at), `machine_note` (machine, section, markdown body, version, edited_by), `fmea` + `fmea_row` (type pfmea|dfmea|efmea, revision, rows with function/failure mode/effect/S/cause/O/control/D/AP/actions), `doe_study` (factors, levels, design, runs, responses, analysis JSON)), `packages/store/src/store/library.py` + tests, `packages/rules/src/rules/doe.py` (new, deterministic: full and fractional factorial designs (2-level, up to 7 factors, resolution shown), randomised run order with seed, main effects and 2-way interactions, ANOVA-lite with p-values, Pareto of effects; no AI) + tests, `packages/rules/src/rules/fmea.py` (new: AIAG-VDA action priority, RPN, completeness checks; reuse brief 94's `rules.pfmea` where it fits) + tests, `services/api/src/api/routes/library.py` (new) + tests, `packages/ai/src/ai/features/knowledge_suggest/**` (new) + tests, `apps/web/app/lines/[id]/engineering/**` (new), `apps/web/app/machines/[id]/knowledge/**` (new), `apps/web/features/library/**` (new), `tests/e2e/test_library.py`, `docs/screenshots/106/**`.

## Line › Engineering
- **Library**: upload any file (PDF, DWG/DXF, STEP, XLSX, DOCX, images) with kind (maintenance, design, fixture, drawing, FMEA, DOE, procedure, other), tags, machine link; **revisions**: upload a new revision with a change note → old one marked superseded, history list, compare metadata and (for PDFs/images) side-by-side preview; release requires a named approver. Download any revision; export the whole line library as a zip with an index.
- **FMEAs**: PFMEA / DFMEA / equipment FMEA editors (table, inline edit, AP computed, completeness checks), import from XLSX (common AIAG-VDA layouts), export to XLSX, revisions like documents; brief 94's data-driven PFMEA proposals appear as suggestions to accept.
- **DOE**: create a study (factors, levels, responses), get the design and run sheet (export XLSX), enter results, see effects, interactions and the recommended setting with the stats shown; export a PDF summary. Links to the process parameters of the machine.
- **Designs & fixtures**: library filtered to designs/fixtures, including brief 83 CAD parts (link, do not duplicate).
- SOPs, Skills, Safety: link to existing pages (brief 95/101), no rebuild.

## Machine › Knowledge
- **Editable knowledge page** per machine (markdown sections: overview, known issues and fixes, settings, tips, contacts), versioned with who/when, restore old version.
- **AI suggests updates** from resolved incidents, approved 8D root causes and new work orders ("add: cam wear causes infeed jams, fixed by …", cited); a person accepts, edits or rejects; never auto-edits.
- Manuals, SOPs, drawings and library items linked to the machine appear here.
- Export the machine's knowledge as PDF/Markdown.

## Done means
Rules tests for DOE (known textbook designs and effects) and FMEA AP; store/API tests incl. RLS and revision supersede rules; e2e: upload rev A → rev B supersedes → export zip; FMEA import/export round trip; DOE design → results → effects; knowledge edit + AI suggestion accept. Screenshots. Lint/test/build/check:api. PR, report under 200 words.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file brief 104 or 105 owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
