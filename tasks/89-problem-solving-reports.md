# 89 Problem solving: 3D / 8D reports, root cause tools, learning from every incident

Why: after the fire is out, the plant needs a proper problem-solving record (3D for quick containment reporting, 8D for customer or recurring issues) with a real root cause, short- and long-term fixes, and verification. Today engineers rebuild this by hand from memory. We draft it from the incident timeline, guide the root-cause work, and feed confirmed root causes back into troubleshooting.

Own: `db/migrations/0026_problem_reports.sql` (tenant table, RLS: problem_report with incident_id FK, kind 3d|8d, status draft|in_review|approved, disciplines JSON, rca JSON, approved_by, version), `packages/rules/src/rules/problem_solving.py` (new: report schemas, completeness checks per discipline, 5-Why and fishbone structure validation, recurrence rules) + tests,
`packages/ai/src/ai/features/problem_report/**` (new) + tests, `packages/store/src/store/problem_reports.py` (new) + tests, `services/api/src/api/routes/problem_reports.py` (new) + tests, `apps/web/app/incidents/[id]/report/**` (new), `apps/web/features/problem-reports/**` (new), `tests/e2e/test_problem_report.py`, `docs/problem-solving.md` (new), `docs/screenshots/89/**`.
Builds on brief 88's tables and `store.incidents` (contract below); if 88 is not on main when you start, code against the contract with a local fake and say so in the PR.

Data contract shared by 88 and 89 (88 owns it; 89 reads it through `store.incidents` only):
- `incident`: id, tenant_id, machine_id, line_id, title, status open|monitoring|resolved|closed, severity 1-4, fault_code, started_at, resolved_at, closed_at, downtime_event_id (nullable link to brief 75/85 data), opened_by, owner_id, summary (text, nullable), created_at.
- `incident_event`: id, incident_id, ts (server time; user may backdate with a reason), author_id, kind note|observation|action|check|part_used|handover|status_change|measurement|photo|ai_suggestion, text, result worked|did_not_work|partial|null, data JSON (measurement value/unit, part id, photo ref, handover to/from), created_at. Append-only: edits create a new event with `corrects` = old id.
- `incident_action`: id, incident_id, kind containment|corrective|preventive, title, owner_id, due_on, status open|done|cancelled, source_event_id, created_at, done_at.
- `store.incidents` functions 89 may call: `get(s, id)`, `list_events(s, id)`, `list_actions(s, id)`, `list_similar(s, machine_id, fault_code, text, limit)`, `search_resolved(s, query, limit)`.

- **3D**: D1 problem description (what/where/when/how much), D2 containment actions, D3 root cause and corrective action. **8D**: D0 plan/emergency response, D1 team, D2 problem (is / is-not), D3 interim containment, D4 root cause (occurrence and escape), D5 permanent corrective actions chosen, D6 implemented and validated, D7 prevent recurrence (PM change, standard work, design change, lessons learned), D8 closure and recognition.
- **Draft from the timeline**: AI fills each discipline from incident events, actions, parts, downtime and KPIs, citing event ids; empty where the log has no evidence (never invented). People edit everything.
- **Root cause tools**: guided 5-Why (each why needs evidence or is marked "hypothesis"), fishbone / Ishikawa (6M: man, machine, method, material, measurement, environment) with causes linked to evidence, and is / is-not. AI may suggest candidate causes from similar past incidents and manuals, always as suggestions a person accepts or rejects.
- **Short- vs long-term**: containment and corrective actions tagged short-term vs long-term (permanent); long-term items can link to brief 78 improvement proposals (cost and payback come only from `rules.payback`) and brief 83 parts.
- **Checks** (`rules.problem_solving`, deterministic): a report cannot go to review with a D missing required fields, a root cause without evidence, permanent actions without owner/due date, or no verification step; recurrence rule flags the same machine + fault code (or root cause category) within a configurable window and suggests an 8D instead of a 3D.
- **Approval and export**: review and approve (approver recorded, version kept), PDF export in a clean standard layout (reuse the report PDF helpers), share link inside the tenant.
- **Learning loop, part 2**: approved root causes and permanent fixes become "confirmed knowledge" attached to the machine/model + fault code. Troubleshoot (brief 73) and Ask the line (brief 87) rank confirmed root causes first, cited to the report; open long-term actions and recurrences surface on the line page. Learning means retrieval of confirmed knowledge, not model training on customer data; say so in `docs/problem-solving.md`.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file the other brief (88 or 89) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
