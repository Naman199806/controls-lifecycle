# Incident 02: the collector is offline

Game-day scenario: `collector_offline`

## Symptom
`/admin/health` shows "Collector offline: nothing received for over 30 minutes" (or "registered but has never reported"). Live data stops for every machine the collector feeds.

## Detect
- `/admin/health`, Collector last seen column (rule: offline after 30 minutes).
- Synthetic check "Line live view: data is fresh" fails.

## Checks
1. Is the collector machine on and the Windows service running? Ask the plant's IT to open Services and look for the collector.
2. Outbound HTTPS (443) to our API host reachable from that machine? Follow `collector-install.md` section 7 (Troubleshooting).
3. Did it ever report? "Never reported" means first-run configuration or key: check the API key is still valid and has the ingest scope.
4. Is our API healthy (`/ready`)? If the API is down, every collector looks offline: fix that first (incident 08).

## Fixes
1. Service stopped: start it, set it to restart on failure.
2. Key revoked or expired: issue a new one in Settings, update the collector config, restart.
3. Proxy or firewall change: have IT allow outbound 443 to the API host again.
4. The collector buffers while offline; confirm the backlog arrives (the live page catches up) and no gap remains in the day's counts.

## Escalate
Collector runs and reaches the API but nothing lands: capture the `X-Request-ID` of a failing upload from the collector log and search the API log for it.

## Never
Open an inbound port on the plant network. The collector only calls out.
