# 85 Live data, part 1: OPC UA read-only collector + collector upload API

Why: exports are a start; owning the line means live data. The on-prem collector reads OPC UA servers (most PLCs and SCADA expose one) strictly read-only and sends samples and machine states to the cloud.

Own: `services/collector/src/collector/opcua/**` (new) + tests, `services/collector/src/collector/upload.py` (new or extend the existing uploader) + tests, `services/api/src/api/routes/collector_ingest.py` (new) + tests, `packages/store/src/store/live.py` (new: writes samples/events into process_sample / downtime_event) + tests,
`db/migrations/0024_live_sources.sql` (tenant table, RLS: live_source with kind opcua|mqtt, machine_id, tag map JSON, last_seen; add 'opcua','mqtt' provenance where needed), `tests/e2e/test_live_opcua.py`, `docs/integrations/opcua.md` (new), `docs/screenshots/85/**`.

Collector upload shape (shared by 85 and 86, owned by 85): `POST /collector/samples` body `{"source": "opcua"|"mqtt", "machine_id": uuid, "samples": [{"tag": str, "ts": iso8601, "value": float, "unit": str|null}]}` (max 5000 samples per call) and `POST /collector/events` body `{"source": ..., "machine_id": uuid, "events": [{"kind": "state", "state": "running"|"stopped"|"faulted"|"idle", "ts": iso8601, "reason_code": str|null, "reason_text": str|null}]}`. Auth: API key with scope `ingest:write`. Samples land in `process_sample` (parameter auto-created by tag name); state changes become `downtime_event` rows (stopped/faulted start an event, running closes it).

- **Collector**: asyncua client, subscribe (or poll) configured node ids, map each to a tag name + unit + machine; state tags map to running/stopped/faulted/idle by a small rule table. Buffer to disk when offline, batch upload, backoff. Config file only, no inbound ports.
- **Read-only by design**: the OPC UA wrapper exposes read/subscribe/browse only; a test asserts no write/call method is reachable and that the session uses an anonymous or read-only user. Document how to create a read-only OPC UA user.
- **API**: validate, cap, dedupe by (parameter, ts), update `live_source.last_seen`. Samples feed brief 77's SPC on the next evaluation; events feed brief 75's KPIs.
- **Tests**: an in-process asyncua test server with synthetic nodes (no network beyond localhost). e2e: server -> collector -> API (fake store) -> samples and a downtime event.
- **Web**: none in this brief (brief 86 owns the live view); show last_seen on the existing collector/API-keys settings via Integration notes.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-18 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
