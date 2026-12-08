# 86 Live data, part 2: MQTT / Sparkplug B collector + live line status

Why: many newer lines publish over MQTT (often Sparkplug B). Adding MQTT plus a live line view lets a manager see what is running, stopped or faulted right now, with the reason.

Own: `services/collector/src/collector/mqtt/**` (new) + tests, `services/api/src/api/routes/live.py` (new: read endpoints for live status) + tests, `apps/web/app/lines/[id]/live/**` (new), `apps/web/features/live/**` (new), `tests/e2e/test_live_mqtt.py`, `docs/integrations/mqtt.md` (new), `docs/screenshots/86/**`.
Uses brief 85's upload API and `store.live`; do not edit them. If 85 is not merged when you finish, keep a local stub matching the shape below and note it.

Collector upload shape (shared by 85 and 86, owned by 85): `POST /collector/samples` body `{"source": "opcua"|"mqtt", "machine_id": uuid, "samples": [{"tag": str, "ts": iso8601, "value": float, "unit": str|null}]}` (max 5000 samples per call) and `POST /collector/events` body `{"source": ..., "machine_id": uuid, "events": [{"kind": "state", "state": "running"|"stopped"|"faulted"|"idle", "ts": iso8601, "reason_code": str|null, "reason_text": str|null}]}`. Auth: API key with scope `ingest:write`. Samples land in `process_sample` (parameter auto-created by tag name); state changes become `downtime_event` rows (stopped/faulted start an event, running closes it).

- **Collector**: paho-mqtt (or gmqtt) subscriber; plain JSON topics with a topic-to-tag map, and Sparkplug B (decode NBIRTH/DBIRTH/NDATA/DDATA metrics with the protobuf schema; handle rebirth and sequence numbers). Subscribe only: a test asserts the client never publishes (except the MQTT protocol itself) and never sends Sparkplug NCMD/DCMD.
- **Live status API**: per line, each machine's current state, since when, current stop reason, today's running %, and the last 30 values of watched parameters. Read-only, cheap queries.
- **Web**: Live page per line: machine tiles (state colour + text, not colour alone), stop reason and duration, mini sparkline per watched parameter; polls every 10 s, pauses when the tab is hidden. Mock mode with a simulated line.
- **Tests**: an in-process MQTT broker (amqtt or similar) with synthetic Sparkplug payloads.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-18 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
