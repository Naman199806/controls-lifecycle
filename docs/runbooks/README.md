# Runbooks

Operations notes for the people who run the platform. Deploys and setup are in the files beside this one.
On-call alerts (brief 291): [on-call.md](on-call.md) says what each ops alert means and the first 3 checks.

Bad days (brief 305): [bad-days.md](bad-days.md): API, database, power, network, disk and clock failures, drilled nightly.

Collector updates (brief 326): [collector-release-keys.md](collector-release-keys.md): the release key, releasing, replacing it, a leak, and upgrading old collectors.

Pilot incidents (brief 279) are in [`incidents/`](incidents/): each has a symptom, how we detect it, checks, fixes and when to escalate.

| # | Incident | Detected by |
|---|---|---|
| 01 | [A connection drops or goes stale](incidents/01-connection-drops.md) | `/admin/health`, synthetic |
| 02 | [The collector is offline](incidents/02-collector-offline.md) | `/admin/health`, synthetic |
| 03 | [A page shows old numbers](incidents/03-stale-data-on-a-page.md) | synthetic |
| 04 | [Stop reasons look wrong](incidents/04-wrong-stop-reasons.md) | plant complaint, coverage |
| 05 | [Permission complaint](incidents/05-permission-complaint.md) | plant complaint, 403s |
| 06 | [A page is slow](incidents/06-slow-page.md) | `/admin/health`, metrics |
| 07 | [A bad import](incidents/07-bad-import.md) | plant complaint, error groups |
| 08 | [Errors spike](incidents/08-error-spike.md) | `/admin/health`, metrics |
| 09 | [People cannot sign in](incidents/09-sign-in-fails.md) | synthetic, 401s |
| 10 | [The checker or its alerts went quiet](incidents/10-synthetic-checker-silent.md) | `/admin/health` |

**Game day:** `python ops/gameday.py` drills every incident: it makes the failure, checks that our detection sees it and that the runbook has its checks and fixes.

**Where things are:** `/admin/health` (errors, synthetic runs, plants) · `docs/runbooks/observability.md` (metrics, traces) · `docs/error-codes.md` · one request id finds a bug across api, worker and web.
