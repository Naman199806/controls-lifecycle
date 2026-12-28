# Racklore API v1: build on it

A small, stable, documented API for a plant's MES, BI tool or integrator, plus webhooks so you do not have to poll.
It is read-mostly. The only things you can write are assets (our own machine register, keyed by your ERP/CMMS id) and
webhook subscriptions. **Racklore never writes to a PLC, MES or CMMS**, and neither does this API.

- Contract: [v1.openapi.json](v1.openapi.json) (also rendered on **Settings > Developers**). Frozen promise: [v1.frozen.json](v1.frozen.json).
- Python client (standard library only): [clients/python](../../clients/python/README.md).
- Code: `services/api/src/api/routes/v1/`, `services/api/src/api/core/webhooks*.py`, `packages/store/src/store/webhooks.py`.

## Start in two minutes

1. **Settings > API keys > Create API key** with scope `plant:read` (add `plant:write` only if you will send assets). Copy the key once.
2. Call it:

```bash
curl -s "https://YOUR-API-HOST/v1/stops?from=2026-01-31T00:00:00Z&to=2026-02-01T00:00:00Z" -H "X-API-Key: rk_live_..."
```

## Rules every route follows

| | |
|---|---|
| Auth | `X-API-Key: rk_live_...`. Reads need `plant:read`; asset writes need `plant:write`. A key sees only its own company. |
| Paging | `limit` (1-200, default 50) and `cursor`. The answer is `{ "items": [...], "next_cursor": "..." }`; `next_cursor` is `null` on the last page. Never build a cursor yourself. |
| Time | ISO 8601 in UTC with a trailing `Z`. Query `from` (inclusive) and `to` (exclusive) accept any offset and are converted. |
| Errors | `{ "detail": "...", "error": { "code": "NOT_FOUND", "message": "...", "request_id": "..." } }`. The codes are the platform's ([error codes](../error-codes.md)). Quote `request_id` when you ask for help. |
| Versioning | v1 only gains fields, paths and optional parameters. It never removes, renames or retypes one. CI fails the build if it does (`tests/contracts/test_v1_contract.py`). Ignore fields you do not know. |

## Reference

| Route | What |
|---|---|
| `GET /v1/plants` | Plants. |
| `GET /v1/lines` | Lines (`plant_id` filter). |
| `GET /v1/assets` | Machines. Filter by `line_id`, or by `external_id` + `external_system` to find the machine your ERP/CMMS calls by that id. |
| `POST /v1/assets` | Create a machine. 409 if the external id already exists in that system. |
| `PATCH /v1/assets/{asset_id}` | Change a machine; only the fields you send change, `null` clears an optional one. |
| `POST /v1/assets/bulk` | Upsert up to 500 machines by (`external_system`, `external_id`) in one transaction. Same body twice = nothing changes the second time. A new machine needs `line_id`; an existing one does not. |
| `GET /v1/stops` | Stops (downtime events), oldest first. Filters: `line_id`, `machine_id`, `planned`, `from`, `to`. Every row says its `source`. `counted=true` (with `line_id`, `from`, `to`) gives the rows behind the downtime number. |
| `GET /v1/oee` | OEE. `grain=shift` (0-1, from shift reports) or `grain=day` (from the KPI library). |
| `GET /v1/work-orders` | Work orders (`machine_id`, `status=open|closed`, `from`, `to`). |
| `GET /v1/alarms` | What the machine said: raised / acked / cleared (not the same as an Alert: a person told). |
| `GET /v1/handovers` | Shift handovers: draft, signed, acknowledged. |
| `GET /v1/kpis` | Computed KPI values per line, machine, team, person or department. |
| `POST /v1/webhooks` | Subscribe. The signing secret is in this response only. Admin, signed-in member (not a key). |
| `GET /v1/webhooks` | Your subscriptions (never the secret). |
| `PATCH /v1/webhooks/{webhook_id}` | Pause or resume. |
| `DELETE /v1/webhooks/{webhook_id}` | Delete (and its delivery log). |
| `GET /v1/webhooks/events` | The event types. |
| `GET /v1/webhooks/deliveries` | The delivery log: status, attempts, every attempt's answer. |
| `POST /v1/webhooks/deliveries/{delivery_id}/replay` | Send that delivery again (same delivery id, same body). |
| `POST /v1/webhooks/dispatch` | Scan for new events and send what is due, now (the worker also does this on a schedule). |

### Adding up stops to get our downtime number

Racklore's downtime for a line and a window is **not** the sum of `duration_seconds` over the stop log: planned stops
are left out, a stop counts only inside the window, overlapping time on one machine counts once, and a line whose stop
log does not cover the window is counted from its failure work orders instead (never both).

Ask for `GET /v1/stops?line_id=...&from=...&to=...&counted=true`, follow `next_cursor` to the end, and add up
`counted_seconds`. Each row's `source` says `stop_log` or `work_orders`. The rule is in
[../impact-method.md](../impact-method.md#2-which-records-count-as-stops).

## Assets in and out

`external_system` is one of `generic` (default), `maximo`, `sap_pm`, `fiix`, `maintainx`. The pair (`external_system`, `external_id`) is unique per company and maps your id to our machine.

```bash
curl -s -X POST https://YOUR-API-HOST/v1/assets/bulk -H "X-API-Key: rk_live_..." -H "Content-Type: application/json" \
  -d '{"items":[{"external_id":"ERP-1001","external_system":"sap_pm","line_id":"<line id>","name":"Filler 3","manufacturer":"Siemens"}]}'
```
The answer lists, per item, `created`, `updated` or `unchanged`, with our `id`. An error in any item (for example `items[3]: line_id is required to create ...`) rejects the whole request: nothing is kept.

## Webhooks

Events: `stop.started`, `stop.ended`, `oee.shift_closed`, `alert.raised`, `work_order.changed`, `handover.signed`.
They are facts Racklore already holds. A new subscription gets events from the moment it is created, not history (pull history with the reads above).
`stop.started` is sent when the stop is recorded (a stop is stored once it has ended), with its real start time in `occurred_at`.

Each delivery is `POST` with a JSON body:

```json
{ "id": "<event id>", "type": "stop.ended", "api_version": "v1", "occurred_at": "2026-03-01T06:07:00Z", "data": { "...": "..." } }
```
and headers `X-Racklore-Event`, `X-Racklore-Delivery` (the same id on retries and replays: dedupe on it), `X-Racklore-Timestamp` (unix seconds)
and `X-Racklore-Signature: v1=<hex>`, the HMAC-SHA256 of `"<timestamp>.<raw body>"` with your secret.

Verify on the **raw bytes**, check the timestamp is within five minutes, compare in constant time:

```python
import hashlib, hmac, time

def verify(secret, headers, body: bytes) -> bool:
    ts = headers["X-Racklore-Timestamp"]
    if abs(time.time() - int(ts)) > 300:
        return False
    want = "v1=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, headers["X-Racklore-Signature"])
```

- **Answer 2xx** within 10 seconds. Anything else (including a redirect or a timeout) is a failed attempt.
- **Retries** after 30 s, 2 min, 10 min, 1 h and 6 h (six attempts in all, about 7 hours), then the delivery shows `failed`. **Replay** it from Settings > Developers or `POST /v1/webhooks/deliveries/{delivery_id}/replay`.
- **Address rules**: https only (http only in development); not a private, loopback or link-local address, and no credentials in the URL. Redirects are not followed.
- **Secret**: shown once. Lost it? Delete the subscription and make a new one.
- The delivery log keeps the last 10 attempts of each delivery.

## Keeping v1 honest (for us)

```bash
python docs/api/export_v1.py            # after a change: rewrite v1.openapi.json and the web copy
python docs/api/export_v1.py --check    # CI: stale document, or a break of v1.frozen.json
python docs/api/export_v1.py --freeze   # once additive changes have shipped
python clients/python/generate.py       # regenerate the Python client from the document
```
