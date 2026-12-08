# 91 Lineside HMI integration: read alarms, show answers on the HMI

Why: the error code lives on the lineside HMI and in the PLC. Racklore should see it the moment it appears and put the answer back in front of the operator on that same screen, read-only, no typing.

Own: `services/collector/src/collector/opcua/alarms.py` (new) + tests, `services/collector/src/collector/watchlist.py` (new) + tests, `packages/parser/src/parser/hmi/**` (new: HMI alarm config + alarm log parsers) + tests, `packages/store/src/store/live_watch.py` and `packages/store/src/store/alarm_maps.py` (new) + tests,
`db/migrations/0027_hmi_alarms.sql` (tenant tables, RLS: `live_watch_tag` per contract; `alarm_map` machine_id, alarm number/text, fault_code, tag, bit, source file; HMI view tokens: machine_id, token hash, created_by, revoked_at), `services/api/src/api/routes/hmi.py` (new) + tests, `apps/web/app/hmi/**` (new, outside the app shell), `apps/web/features/hmi/**` (new), `tests/e2e/test_hmi_alarms.py`, `docs/integrations/hmi.md` (new), `docs/screenshots/91/**`.

Watch-list contract (91 owns, 92 uses through `store.live_watch` only): table `live_watch_tag` (tenant_id, machine_id, tag, reason fault_trace|hmi|manual, requested_by, expires_at nullable, created_at; unique tenant+machine+tag). `store.live_watch.add(s, machine_id, tags, reason, ttl_minutes=None)`, `store.live_watch.list(s, machine_id)`. Collectors fetch `GET /collector/watchlist?machine_id=` (API key, `ingest:write`) and subscribe those tags read-only; values arrive through the existing `POST /collector/samples` and are read back with `store.process_params` latest values.

- **Alarm maps** from HMI configuration exports: FactoryTalk View alarm XML (digital/analog alarm triggers → tag, bit, message), WinCC (TIA) alarm list export (CSV/XLSX: ID, text, trigger tag, bit), Weintek/Pro-face alarm CSV where simple. defusedxml for XML. Review screen to confirm the map; unmatched codes listed.
- **Alarm word decoding**: a configured alarm word/DINT plus the map turns bit changes into fault codes. Collector reads OPC UA Alarms & Conditions events where the server supports them, else polls mapped alarm tags. A new active alarm becomes a `faulted` state event with `reason_code` = fault code (existing upload shape), so KPIs, live status and incidents all see it.
- **Alarm history import**: HMI alarm log CSV exports (FactoryTalk, WinCC) as downtime/alarm events for lines with no live connection.
- **Auto-open incident** (behind a per-machine setting, default on): on a new fault with no open incident, create one through brief 88's `store.incidents` (if 88 is not on main, put the hook behind a feature check and list it in Integration notes).
- **HMI view** `/hmi/{machine_id}?t=<token>`: full-screen, high contrast, large type, no login form, auto-refresh 5 s, works at 800×480 and 1280×800. Shows: current fault code + meaning + manual page, first checks (troubleshoot), spare on shelf (brief 90's availability API), "seen before" (incidents), open incident with a QR code to continue on a phone. View only: no buttons that change anything.
- **Tokens**: per machine, view-only, revocable, hashed at rest; created from the machine settings page (link via Integration notes); the HMI view API accepts only its own machine.
- **Network**: document the two supported paths: HMI → on-site collector proxy (collector serves the view locally and relays to the cloud) or HMI → plant DMZ. Never require the HMI to reach the internet directly. Include a one-page note for plant IT/OT.
- **QR fallback**: printable QR sticker per machine (PDF) for HMIs that cannot embed web pages.
- Read-only always: no HMI or PLC writes; test that the collector alarm module exposes no write methods.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file briefs 88, 89, 90 or the other of 91/92 own.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
