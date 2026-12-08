# 101 Compliance pack: audit trail, LOTO records, IATF/ISO evidence, on-site deployment

Why: plant IT and quality are where startups stall. A ready compliance pack (who did what and when, lockout records, 8D traceability, data export, an on-site deployment option) gets us through security review and makes quality managers want us.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `db/migrations/0035_audit.sql` (append-only audit_log table with RLS, triggers or store-level hooks for create/update/delete on key tables; loto_record table), `packages/store/src/store/audit.py` (new) + tests, `services/api/src/api/core/audit.py` (new middleware: logs mutating requests: actor, route, target, request id; no bodies with secrets) + tests, `services/api/src/api/routes/audit.py` + `routes/loto.py` (new) + tests, `apps/web/app/settings/audit/**`, `apps/web/app/lines/[id]/loto/**`, `apps/web/features/compliance/**` (new), `docs/compliance/**` (new: security overview, data flow, subprocessors, retention, SOC 2 control mapping as "in progress", IATF 16949/ISO 9001 evidence map for 8D/SOP/PFMEA), `deploy/onprem/**` (new: docker compose for a single-server on-site install, no cloud dependency except optional AI), `tests/e2e/test_compliance.py`, `docs/screenshots/101/**`.

- **Audit trail**: every confirm/approve/reject, incident event, report approval, token creation, setting change; searchable by person, line, date; CSV export; append-only (trigger test).
- **LOTO records**: digital lockout/tagout log per machine (energy sources from a template per machine, who locked, when, verification, release); printable; never controls equipment. Incidents with hands-on steps prompt a LOTO record.
- **Quality evidence**: a per-line evidence view mapping 8D reports, SOP approvals, PFMEA versions and training sign-offs to IATF 16949 / ISO 9001 clauses, exportable as a zip for an audit.
- **Data export and deletion**: full tenant export (JSON + files) and documented deletion; retention settings.
- **On-site deployment**: compose file + runbook; AI provider optional (features degrade cleanly, already supported).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
