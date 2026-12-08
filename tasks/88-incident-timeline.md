# 88 Incident timeline: one shared troubleshooting record, live

Why: during a breakdown, maintenance keeps its own thread, engineering arrives with no idea what was already tried, and shift handovers lose the story. One live timeline per incident fixes that: every check, action, result and handover with a timestamp, a summary anyone can read in 30 seconds, and action items that do not get lost.

Own: `db/migrations/0025_incidents.sql` (tenant tables above, RLS, append-only trigger on incident_event), `packages/store/src/store/incidents.py` (new) + tests, `services/api/src/api/routes/incidents.py` (new) + tests, `packages/ai/src/ai/features/incident_summary/**` (new) + tests,
`apps/web/app/incidents/**` (new), `apps/web/features/incidents/**` (new), `tests/e2e/test_incident_timeline.py`, `docs/screenshots/88/**`.

Data contract shared by 88 and 89 (88 owns it; 89 reads it through `store.incidents` only):
- `incident`: id, tenant_id, machine_id, line_id, title, status open|monitoring|resolved|closed, severity 1-4, fault_code, started_at, resolved_at, closed_at, downtime_event_id (nullable link to brief 75/85 data), opened_by, owner_id, summary (text, nullable), created_at.
- `incident_event`: id, incident_id, ts (server time; user may backdate with a reason), author_id, kind note|observation|action|check|part_used|handover|status_change|measurement|photo|ai_suggestion, text, result worked|did_not_work|partial|null, data JSON (measurement value/unit, part id, photo ref, handover to/from), created_at. Append-only: edits create a new event with `corrects` = old id.
- `incident_action`: id, incident_id, kind containment|corrective|preventive, title, owner_id, due_on, status open|done|cancelled, source_event_id, created_at, done_at.
- `store.incidents` functions 89 may call: `get(s, id)`, `list_events(s, id)`, `list_actions(s, id)`, `list_similar(s, machine_id, fault_code, text, limit)`, `search_resolved(s, query, limit)`.

- **Open fast**: from a machine page, a troubleshoot answer, a live "faulted" state (brief 86) or a downtime event; prefilled machine, fault code and start time. Also a plain "New incident" button. Phone-first.
- **Log fast** (gloves, noise, hurry): one-tap event types (Checked, Tried, Worked, Didn't work, Part used, Measurement, Photo, Handover), short text, optional photo. Voice-to-text uses the browser's own speech input when available. Server timestamps; backdating requires a reason and shows as such.
- **Handover**: "Hand over" event records from/to person and a required "where we are / next step" note; the incoming person sees a handover card at the top.
- **Live timeline view**: chronological, filter by type, durations between events, total downtime, who was involved, parts used (with lifecycle/spares status), linked troubleshoot answers and fault-code pages. Polls every 10 s so maintenance and engineering see the same record.
- **AI summary (labelled, cited)**: "What happened / what was tried and the result / current state / next step", every line citing event ids. Regenerated on demand and at resolve; a person can edit; edits are kept. Never invents actions not in the log.
- **Action items**: create from any event or from the summary's suggested items (a person confirms each); owner, due date, status; open items show on the dashboard and machine page (Integration notes for those files). Can become a work order (existing store).
- **Close-out**: resolve requires a short "what fixed it"; close requires all containment items done or explicitly deferred.
- **Learning loop, part 1**: on resolve, the incident becomes searchable knowledge: `list_similar` (same machine/model + fault code + text similarity, Postgres full-text; no embeddings needed yet) powers a "Seen before" panel on new incidents and is exposed for brief 73's troubleshoot tools and brief 87's assistant (Integration notes to add the tool).
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file the other brief (88 or 89) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
