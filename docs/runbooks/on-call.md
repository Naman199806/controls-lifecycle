# On-call: what each alert means and the first 3 checks

Brief 291. We find out before the plant manager calls. Alerts come from fixed rules (`services/api/src/api/core/telemetry_rules.py`),
not from a model. Everything here is **read-only toward the plant**: you look at our own pages, logs and the collector PC's service
and log files. You never connect to a PLC, never write to a controller, MES or CMMS, and never ask the plant to open an inbound port.

**Where you see it:** the alert sink (a JSON log line `ops alert`, plus a chat/paging webhook when `OPS_ALERT_WEBHOOK_URL` is set) and
the staff page `/admin/ops` (Admin > Ops status). A cause alerts once when it starts, again hourly while it lasts
(`OPS_ALERT_REPEAT_MIN`), and once when it clears. The plant's own status page, `/trust/status/<tenant id>`, shows only up, degraded or down.

## Quick map

| Alert | Severity | Fires when | Section |
|---|---|---|---|
| `site_silent` | page | no heartbeat from a site for 5 minutes | [1](#1-site_silent) |
| `buffer_high` | page | collector buffer over 50% full | [2](#2-buffer_high) |
| `clock_drift` | warn | collector clock off by more than 2 s | [3](#3-clock_drift) |
| `slo_availability_burn` | page / warn | 5xx errors burn the 7-day 99.5% budget too fast | [4](#4-slo_availability_burn) |
| `slo_latency_burn` | page / warn | requests over 500 ms burn the p95 budget too fast | [5](#5-slo_latency_burn) |

First look every time: `/admin/ops`. It lists every site (status, last heartbeat, newest tag value, buffer, clock), the SLOs with budget
left, the firing alerts, and the routes with the most errors.

## 1. `site_silent`
**Means:** the collector at that site has not reported for 5 minutes: the service stopped, the PC is off or rebooting, or outbound
HTTPS to our API is blocked. Live data for that site is going stale; the collector keeps buffering to disk, so nothing is lost yet.
1. `/admin/ops`: is it one site or every site? **Every site** at once means we are the problem, not them: check API `/ready` and the
   availability alert (section 4) first, then incident 08.
2. Is the site's last tag time also old? Then the PC or service is down. If tags were fresh until the heartbeat stopped, only the
   heartbeat path is blocked (proxy change). Ask the plant's IT to confirm the collector service is running and the PC is on.
3. Can that PC reach us? Follow `collector-install.md` (troubleshooting), run `collector doctor`, and check the API key is still valid
   with the `ingest:write` scope (Settings > API keys).

Then see incident 02 for the fixes. Clears by itself with the first heartbeat after the collector is back.

## 2. `buffer_high`
**Means:** the collector's disk buffer is over half full: values are arriving faster than they are being uploaded, or uploads are
failing. Past 100% the oldest values are dropped, so act before that.
1. `/admin/ops`: how fast is the buffer rising across refreshes? Is the site also near silent (uploads blocked) or still sending?
2. Is the API accepting uploads? Look for 4xx/5xx on the collector routes in "Routes with errors" and search the API log for the site's
   `X-Request-ID`. A burst of 413/422 means a bad batch the collector drops; a 401/403 means a revoked key.
3. Is the uplink slow (plant network, proxy)? Ask IT for the collector PC's outbound bandwidth and any recent firewall change.

Fix the cause, never clear the buffer by hand: it is the only copy of values not yet uploaded.

## 3. `clock_drift`
**Means:** the collector PC's clock differs from ours by more than 2 s. Values the collector stamps itself are shifted onto our clock,
but values stamped by the PLC are not, so shift totals and stop times can disagree.
1. `/admin/ops`: how large, and is it growing (a dead CMOS battery or a stopped time service drifts steadily)?
2. On the PC: is the Windows Time service running and pointed at the plant's NTP source? (Read the status; do not change it for them.)
3. Is the PC a VM that was paused or restored? A one-off jump after a restore settles after the next sync.

Fix: have the plant's IT restore time sync. Expect the alert to clear within two heartbeats.

## 4. `slo_availability_burn`
**Means:** the API is returning 5xx fast enough to use up the 7-day error budget (99.5% of requests must not be a 5xx).
Page = fast burn (1 h and 5 min both at 14.4x or more); warn = slow burn (6 h and 30 min both at 6x or more).
1. `/admin/ops` > "Routes with errors": one route or all? One route points at a recent deploy or a bad import; all routes point at the
   database, the queue or storage (`/ready`).
2. Take a `request_id` from the error groups on `/admin/health` and grep it across api, worker and web logs.
3. Did a deploy go out in the last hour? If so, follow `deploy.md` to roll back before debugging.

## 5. `slo_latency_burn`
**Means:** too many requests are slower than 500 ms (p95 must stay under 500 ms over 7 days).
1. `/admin/ops` p95 and "Slowest pages" on `/admin/health`: one route or everything?
2. Database or queue saturation: see `capacity.md`; is a heavy job (large import, report) running?
3. Check recent deploys and AI/provider timeouts (they degrade AI features, never the core app).

## Settings (environment only)

| Variable | Meaning |
|---|---|
| `OPS_ALERT_WEBHOOK_URL` | where alerts are POSTed as JSON; unset = log only |
| `OPS_ALERT_WEBHOOK_TOKEN` | sent as `Authorization: Bearer ...` to the webhook |
| `OPS_ALERT_REPEAT_MIN` | re-notify a lasting cause after this many minutes (default 60, 0 = never) |
| `OPS_MONITOR_INTERVAL_S` | how often the API re-evaluates the rules (default 30, 0 = only when a page is opened) |

Alert payload: `state` (firing/resolved), `kind`, `severity`, one sentence, `tenant_id`, `site`, `key`, `at`. It carries no secret,
customer file or person's name.

## Known limits
**Plant PC notices** (brief 367, kinds `plant_pc_disk`, `plant_pc_restarts`, `plant_pc_service`) are sent once, once more
if they become urgent, and once when fixed; none from 22:00 to 06:00 plant time unless urgent. The line on the Collectors
page says what to do in three steps. They are kept in the database, so an API restart does not send them again.

State is held in the API process, like the metrics registry: with several API instances each one alerts on the heartbeats it received,
and a restart forgets history until the next heartbeats (about a minute). A shared store is the follow-up.
