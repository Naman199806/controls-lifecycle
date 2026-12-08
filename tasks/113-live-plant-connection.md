# 113 Live plant connection: KPIs, performance and automation come from the plant's own systems

Why: the founder's rule is that automation, performance and KPIs need a live, read-only connection to the plant's systems. File imports are fine for a first look, but a line owner will not upload a CSV every shift. Today a machine with no import shows "No KPI data". After this brief, a line is connected once and OEE, downtime, MTBF/MTTR and fault events flow in by themselves.

This brief OWNS: `services/collector/src/collector/sources/**` (new adapters), `services/collector/src/collector/mapping/**` (new), `packages/rules/src/rules/signals.py` (new: state, count and fault signals → events → OEE, downtime by reason, MTBF/MTTR; deterministic) + tests, `packages/store/src/store/connections.py` (new) + tests, `db/migrations/0045_connections.sql` (tenant tables, RLS: connection (kind, scope line, endpoint label, status, last_seen, health), signal_map (connection, tag/topic/column → machine + role: run_state, good_count, reject_count, fault_code, speed), connection_event (health log)), `services/api/src/api/routes/connections.py` (new) + tests, `apps/web/app/settings/integrations/connections/**` (new), `apps/web/features/connections/**` (new), `docs/connect/**` (new: one page per source), `tests/e2e/test_live_connection.py`, `docs/screenshots/113/**`. Reuse the existing collector (OPC UA, MQTT, read-only SQL) and the KPI store; do not change their public interfaces.

## Work
1. **Sources, all read-only and outbound from the plant**: OPC UA (exists; add browse and subscribe), MQTT including Sparkplug B, read-only SQL (exists), historian REST (OSIsoft/AVEVA PI Web API, Canary; adapters behind one interface, fakes in tests), MES export over REST or SQL view (Ignition, FactoryTalk, generic). Each adapter: connect, browse, read, subscribe. No write calls exist in the code, and a test proves it.
2. **Connect wizard per line**: pick source → enter endpoint (secrets stay in the collector's local config, never in our database) → test connection → browse tags/topics/columns → map each machine's run state, good count, reject count, fault code and speed (auto-suggest from names; a person confirms) → preview 10 minutes of events → turn on.
3. **Signals to KPIs** (`rules.signals`): state changes become run/stop events with reasons from fault codes; counts give performance and quality; planned stops come from the shift calendar; OEE, downtime by reason, MTBF and MTTR are computed per machine and per line, with each number traceable to the raw events.
4. **Health**: last value seen, gaps, stale tags, clock drift; a "connection down" alert on the line (brief 109 delivers it if merged).
5. **Automation hooks**: a fault event can open an incident automatically (rule, off by default) and starts troubleshooting with the fault code filled in.
6. **Collector packaging**: one Windows service and one Docker image, store-and-forward when the internet drops, outbound HTTPS only, documented in `docs/connect/collector.md` for plant IT.

## Done means
Adapter tests against fakes (OPC UA test server, MQTT broker in-process, SQLite, recorded historian JSON); rules tests for event building and KPI math against hand-worked examples; store/API tests incl. RLS; a no-write test over all adapters; e2e: connect a fake OPC UA source for one line, map tags, events flow, the machine Performance page shows OEE and downtime with no file import. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (112-115) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
