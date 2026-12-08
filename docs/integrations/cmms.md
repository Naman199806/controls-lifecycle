# CMMS connectors: MaintainX and Fiix (read-only)

Plants keep assets and work orders in a CMMS. A connector reads them on a schedule so nobody has to
export a CSV. **We only read.** No code path can send a request that changes the CMMS:

* MaintainX: every request is an HTTP `GET`.
* Fiix: Fiix's API is a JSON RPC where reads are `POST`ed `FindRequest` messages. Only `FindRequest` /
  `FindByIdRequest` are allowed; `parser.cmms.check_read_only` refuses every other RPC (Add, Change,
  Remove, Batch...) and every other method before anything is sent (`PARSER_CMMS_WRITE_REFUSED`).
* `packages/parser/tests/cmms/test_clients.py` asserts the clients and transports have no method whose
  name suggests a write, and that every recorded request is a GET (MaintainX) or a FindRequest (Fiix).

## How it fits

```
Settings > Integrations (web)  ->  /integrations (api, scope admin)  ->  integration row (0022, RLS)
"Sync now" / daily beat        ->  job sync_cmms (worker/jobs_cmms.py)
   key from host secret or Vault  ->  parser.cmms client (read-only, paged, backoff)  ->  CmmsSnapshot
   parser.cmms.to_asset_result / to_work_order_result  ->  the same records a file import produces
   store.assets.save_import + store.work_orders.save_import (same dedupe, same review queue)
   store.integrations.finish_sync (cursor + counts, same transaction as the records)
```

* **Dedupe** is the file-import rule: machines by `(source_format, external_id)`, work orders by
  `(tenant, source_format, external_id)`. Fiix records use the record code (`strCode`), the same id a
  Fiix CSV export carries, so a Fiix sync updates machines a Fiix CSV import created. MaintainX uses its
  numeric record id under source format `maintainx`.
* **Review queue**: machines whose make, model or type fixed rules cannot resolve are offered to AI
  normalisation (when an LLM is configured) exactly like a file import; proposals wait in the review
  queue for a person. Without an LLM they stay in "unmatched" for a person.
* **Plant**: synced machines go to the plant set on the integration (`plant_id`), else the tenant's
  "Asset register" plant; lines are the CMMS location names.

## Keys

The database never stores a key. `integration.secret_ref` is one of:

| Reference | Where the key is | Who sets it |
|---|---|---|
| `env:CMMS_...` | An environment variable on the API/worker hosts | An operator; the admin enters only its name |
| `vault:<uuid>` | Supabase Vault (`vault.create_secret`), readable by the service role only | The admin pastes the key; the API stores it in Vault |

* Only names starting `CMMS_` are accepted (app check and a database check constraint), so an admin
  cannot point a connector at another host secret such as `DATABASE_URL`.
* A key is only ever sent to the vendor: MaintainX `https://api.getmaintainx.com/v1` (no override) and
  Fiix `https://<company>.macmms.com` (`parser.cmms.check_base_url`, checked on connect and again
  before each sync).
* The API never returns a key (`api_key` is write-only, `SecretStr`); nothing logs one; job results,
  error messages and `integration.last_error` never contain one. Tests assert this.
* Fiix keys are entered as one value `appKey:accessKey:secretKey`.
* Disconnect deletes a Vault secret we created; a host secret is the operator's and is left alone.

## Sync behaviour

* **Paging**: MaintainX `limit` + `cursor` / `nextCursor`; Fiix `maxObjects` + `startObjectIndex`, stop
  at `totalObjects` or a short page. A repeated cursor stops paging.
* **Limits**: 500 pages and 50,000 records per resource per sync (`PARSER_CMMS_LIMIT`); 30 s timeout
  per request; responses over 20 MB are refused.
* **Backoff**: 429 honours `Retry-After` (capped at 300 s), else exponential (1 s, 2 s, 4 s... capped at
  60 s); 5xx and connection errors retry the same way; at most 5 retries, then
  `PARSER_CMMS_RATE_LIMITED` / `PARSER_CMMS_UNAVAILABLE` (retryable: the job retries with its own
  backoff). 401/403 is `PARSER_CMMS_AUTH` (no retry: an admin must fix the key). Other 4xx:
  `PARSER_CMMS_REQUEST_REFUSED`.
* **Incremental**: the cursor is the largest `updatedAt` / `dtmDateLastModified` seen, per resource.
  Work orders are requested with the updated-since filter and filtered again locally (`>=`), so a
  server that ignores the filter costs bandwidth, never correctness. Assets, locations and parts are
  reference data needed to resolve work orders and are read in full; only assets changed since the
  cursor (plus their parents, so parent links survive) are written. The cursor advances in the same
  transaction as the records: a failed sync never skips data.
* Reconnecting resets the cursor (a new key may be a new account); imports dedupe, so nothing doubles.
* One sync per integration at a time; a sync that crashed stops blocking after one hour.
* **Schedule**: daily (`worker.daily_cmms_sync`, beat entry in the PR's integration notes) plus "Sync
  now". One integration failing is recorded on it and never blocks the others.

## Field mappings

Sources: MaintainX public REST API reference (https://api.getmaintainx.com/v1/docs, `GET /assets`,
`/locations`, `/parts`, `/workorders`) and the Fiix API documentation
(https://fiixlabs.github.io/api-documentation/, `FindRequest`, classes `Asset`, `WorkOrder`,
`WorkOrderAsset`, `MaintenanceType`, `Part`). These were written from the vendors' published
documentation as we understood it, **without access to a live tenant**. Every row marked
**unverified** must be checked against a real (sandbox) account before a pilot; tests run on synthetic
recordings (`packages/parser/tests/cmms/fixtures/`) shaped like this table.

### MaintainX (auth: `Authorization: Bearer <key>`)

| Our field | MaintainX | Status |
|---|---|---|
| asset external id | `asset.id` | expected (vendor docs) |
| machine name | `asset.name` (else `description`) | expected (vendor docs) |
| manufacturer | `asset.manufacturer`, else custom field `Manufacturer` / `Make` | **unverified** |
| model / serial | `asset.model` / `asset.serialNumber`, else custom fields | **unverified** |
| line (location) | `asset.locationId` -> `location.name` | expected (vendor docs) |
| parent | `asset.parentId` | **unverified** |
| criticality | `asset.criticality`, else custom field `Criticality` / `Priority` (1-5, A/B/C, high/medium/low) | **unverified** |
| install year | custom field `Year installed` / `Install date` | **unverified** |
| category | `asset.assetTypes[0]`, else custom field `Category` / `Asset type` | **unverified** |
| updated-at cursor | `updatedAt`; work orders requested with `updatedAtFrom` | **unverified filter name** (local filter makes it safe) |
| paging | `limit`, `cursor`, response `nextCursor` | expected (vendor docs) |
| work order external id | `workOrder.id` (display number `sequentialId` kept in provenance) | expected (vendor docs) |
| opened / closed | `createdAt` / `completedAt` | expected (vendor docs) |
| asset | `assetId` -> asset name (what the work-order matcher compares) | expected (vendor docs) |
| type | first of `categories` that maps to corrective / preventive / inspection | **unverified** |
| part | `parts[].partId` -> `part.partNumber` (else `name`), normalised with `normalize_catalog_number` | **unverified** |
| failure code | custom field `Failure code` / `Problem code` | **unverified** |
| downtime | not read (no documented field) | open question |

### Fiix (auth: HMAC-SHA256 request signature)

| Our field | Fiix | Status |
|---|---|---|
| signing | query `service=cmms, appKey, accessKey, signatureMethod=HmacSHA256, signatureVersion=1, timestamp` (ms); header `Authorization` = hex HMAC-SHA256(secret key, request URL without scheme) | **unverified** |
| paging | `maxObjects`, `startObjectIndex`, response `objects`, `totalObjects` | **unverified field names** |
| asset external id | `Asset.strCode` (same as the Fiix CSV "Code") | expected (vendor docs) |
| machine name / make / model / serial | `strName` / `strMake` / `strModel` / `strSerialNumber` | expected (vendor docs) |
| line (location) | `intSiteID` -> the site asset's `strName`; sites are assets with `bolIsSite = 1` | **unverified** |
| parent | `intAssetParentID` -> parent's `strCode` | **unverified** |
| criticality / category | `intPriority` / `strCategory` | **unverified** |
| updated-at cursor | `dtmDateLastModified`, filter `{"ql": "dtmDateLastModified >= ?"}`; dates read as UTC | **unverified** (timezone of Fiix dates) |
| work order external id | `WorkOrder.strCode` (same as the Fiix CSV "Work Order Code") | expected (vendor docs) |
| opened / closed | `dtmDateCreated` / `dtmDateCompleted` | expected (vendor docs) |
| asset | `WorkOrderAsset (intWorkOrderID, intAssetID)` -> asset `strName` | **unverified** |
| type | `intMaintenanceTypeID` -> `MaintenanceType.strName` | **unverified** |
| parts | `Part` read for counts; work-order part link not mapped yet | open question |
| failure code / downtime | not read yet | open question |

## Troubleshooting

| Symptom (Settings > Integrations) | Look here |
|---|---|
| "Sync failed (PARSER_CMMS_AUTH)" | The key or its read permission in the CMMS; replace the key |
| "host secret CMMS_... is not set on this server" | The operator sets that environment variable on the worker hosts |
| "Sync failed (PARSER_CMMS_INVALID_RESPONSE)" | The vendor changed a response shape: compare with the tables above |
| Work orders imported but unmatched | Asset names in the CMMS vs machine names; `GET /work-orders/unmatched` |
| Stuck on "Syncing" | Worker log by `job_id`; a crashed sync unblocks after one hour |
