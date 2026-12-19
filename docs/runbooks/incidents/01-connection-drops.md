# Incident 01: a connection drops or goes stale

Game-day scenario: `connection_down`

## Symptom
A plant's live page shows machines greyed out or "no data". `/admin/health` shows the plant as **Act now** with
"N of M connections down (no data for over an hour)" or **Needs a look** with "stale" (no data for 15 minutes).

## Detect
- `/admin/health`, Plants table, Connections column (rule: `api/core/tenant_health.py`: fresh under 15 min, stale under 1 h, down after).
- Synthetic check "Connections: data is fresh" fails and the team gets the alert e-mail.

## Checks
1. Open the plant's Connections page, then the connection's health (`GET /connections/{id}/health`): which addresses are stale, and is the collector reporting?
2. Is it one connection or all of them? All of them points at the collector or the plant network (incident 02), one at that source.
3. Did the plant change something (a PLC download, a server restart, a firewall rule)? Ask the plant contact; do not guess.
4. Look at the connection's event list (`GET /connections/{id}/events`) for `down` / `degraded` and the time it started.

## Fixes
1. Source restarted or moved: have the plant confirm the endpoint address, then run **Test** on the connection again.
2. Credentials or certificate changed on the plant's side: the plant updates the read-only account, we re-test. We never ask for a write account.
3. Network blocked: send the plant's IT the port list from `docs/connect/` and re-run the pre-flight tool.
4. After the fix, wait one poll and confirm the plant turns **Healthy** on `/admin/health`.

## Escalate
The connection tests fine but data stays stale for over 1 hour: treat as a collector or API problem (incident 02, then 08) and page the on-call engineer.

## Never
Write to a PLC, MES or CMMS to "kick" a connection. Everything we do here is read-only.
