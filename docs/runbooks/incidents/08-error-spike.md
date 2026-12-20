# Incident 08: errors spike (after a deploy or on their own)

Game-day scenario: `error_spike`

## Symptom
`/admin/health` shows an error rate of 10% or more for plants ("12% of 240 requests failed") or a new error group with a rising count.

## Detect
- `/admin/health` Error rate column (needs 20 requests before a rate counts) and the Errors table.
- `/metrics`: `sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))`.

## Checks
1. Open the top error group: source (API or browser), route, type, count, and the last request id.
2. Search the API log for that request id; the line carries the error code (`docs/error-codes.md`).
3. Did the first error appear right after a deploy? `first_seen` against the deploy time.
4. Is a dependency down (`/ready` shows database, queue or storage)? An outage of one dependency produces one error group across many routes.

## Fixes
1. Bad deploy: roll back to the previous version (`deploy.md`), then fix forward.
2. Dependency down: restore it; the API recovers on its own.
3. A single bug: open an issue with the fingerprint, route and request id (no customer data), fix and ship.
4. Confirm the error rate falls and the group stops counting.

## Escalate
Rollback does not clear it: page the on-call engineer.
