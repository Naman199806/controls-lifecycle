# CMMS connectors: MaintainX and Fiix live (read-only), everything else by file

Plants keep assets and work orders in a CMMS. A connector reads them on a schedule so nobody has to
export a CSV. **We only read.** No code path can send a request that changes the CMMS:

* MaintainX: every request is an HTTP `GET`.
* Fiix: Fiix's API is a JSON RPC where reads are `POST`ed `FindRequest` messages. Only `FindRequest` /
  `FindByIdRequest` are allowed; `parser.cmms.check_read_only` refuses every other RPC (Add, Change,
  Remove, Batch...) and every other method before anything is sent (`PARSER_CMMS_WRITE_REFUSED`).
* `packages/parser/tests/cmms/test_clients.py` asserts the clients and transports have no method whose
  name suggests a write, and that every recorded request is a GET (MaintainX) or a FindRequest (Fiix);
  `test_check.py` and `tests/e2e/test_cmms_check.py` assert the same for the connection check.

## Which CMMS connects how

| CMMS | How | Setup screen (Settings > Integrations) |
|---|---|---|
| MaintainX | **Live**, read-only REST API, daily + "Sync now" | `?setup=maintainx`: create a key, paste, Test connection, Connect |
| Fiix | **Live**, read-only FindRequest API, daily + "Sync now" | `?setup=fiix`: create an API application, paste the three keys + address, Test, Connect |
| IBM Maximo | File: asset list + work-order list download | `?setup=maximo`: what to export, then the migration center (`/migrate`) |
| SAP PM | File: IE05/IH08 equipment list + IW39/IW49N order list | `?setup=sap_pm` |
| UpKeep | File: assets export + work-order CSV export | `?setup=upkeep` |
| Limble CMMS | File: assets export + completed-tasks export | `?setup=limble` |
| eMaint | File: asset list + work-order list export | `?setup=emaint` |

The upload recognises each file vendor's export (`parser.migration` source profiles;
`tests/e2e/test_cmms_file_exports.py` proves the headers the setup screen asks for map every required
field). New live connections wait for a plant that needs one (brief 146).

Export steps shown on the setup screens, from vendor docs checked 2026-12-10:

| Vendor | Export | Source | Status |
|---|---|---|---|
| UpKeep | Work Orders > Import & Export > Export Current Work Orders > Standard Export (CSV, up to 500 per export) | https://help.onupkeep.com/en/articles/9736598-how-to-export-work-orders | confirmed |
| UpKeep | Assets > Export | the help-center collection has the import article only | **unconfirmed** (typical path) |
| Limble | Dashboard widget > cloud icon > Export All Data (.xlsx, desktop app) | https://help.limblecmms.com/en/articles/6836752-how-to-externally-share-export-dashboard-data | confirmed (widget export) |
| Limble | Assets > Export | no export article found | **unconfirmed** |
| Maximo | Assets / Work Order Tracking list view > Download | https://www.ibm.com/docs/en/maximo-manage (did not render for us) | **unconfirmed** |
| SAP PM | IE05/IH08, IW39/IW49N > List > Export > Spreadsheet | https://help.sap.com/ (did not render for us) | **unconfirmed** |
| eMaint | Asset list / Work Order list > Export | https://www.emaint.com/customer-support-center (articles are in the customer portal) | **unconfirmed** |

The screen labels unconfirmed steps "Typical path; menus vary by version and site setup".

## Prove a connection: `scripts/cmms_check.py`

Before a pilot depends on a connection, run the check with a trial (or the plant's) key. The key stays in
your own environment variable; it is never on the command line, in the repo or in chat.

```powershell
$env:CMMS_CHECK_MAINTAINX_KEY = "<paste the key>"
python scripts/cmms_check.py --vendor maintainx            # --org-id 12345 for a multi-organization key
$env:CMMS_CHECK_FIIX_KEY = "<appKey>:<accessKey>:<secretKey>"
python scripts/cmms_check.py --vendor fiix --base-url https://acme.macmms.com
```

It reads with the same clients and read-only guard as the sync (up to 20 pages per resource, `--pages`),
and prints, per resource: the count, the field **names** of the first record, which of our mapped fields
were found, and which needed ones are missing. Never a value, never the key (the output is also scrubbed
for any piece of the key). Exit 0: works and covered; 1: works, a needed field is missing; 2: the connection
failed (reason + what to do); 3: no key variable or bad arguments. Paste the output into the pilot notes or
the PR.

"Test connection" on the setup screen runs the same check (one page per resource, short retries) through
`POST /integrations/test`, with a pasted key (used once, not stored), a host secret name, or an existing
connection. Failures come back as `ok: false` with one `reason`:

| reason | When | What the screen says to do |
|---|---|---|
| `wrong_key` | 401, malformed Fiix key, Fiix auth error | copy the key again / all three Fiix values |
| `no_permission` | 403 | make the key as a user who can view assets, locations, parts and work orders |
| `rate_limited` | 429, or Fiix code 1100, after retries | wait a minute |
| `wrong_address` | DNS failure, 404, an address outside `*.macmms.com` | MaintainX: leave it empty; Fiix: the sign-in address |
| `needs_organization` | MaintainX 400 "Missing x-organization-id" | enter the organization id |
| `unavailable` | 5xx, timeouts | check the server can reach the vendor over HTTPS |
| `unexpected_response` | not the JSON we read (often a wrong address) | check the address |

The messages are fixed text (`parser.cmms.check.MESSAGES`, mirrored in `apps/web/features/integrations/logic.ts`;
a test keeps them equal). A vendor's own error text is never shown or logged, since it could echo input.

## How it fits

```
Settings > Integrations (web)  ->  /integrations (api, scope admin)  ->  integration row (0022, RLS)
"Test connection"              ->  POST /integrations/test -> parser.cmms.run_check (read-only, nothing stored)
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
  "Asset register" plant; lines are the CMMS location names (Fiix: the asset's location, else its site).
* **Settings** (`integration.config`, non-secret): `base_url` (Fiix), `organization_id` (MaintainX, only for
  a key made for several organizations; sent as `x-organization-id`), `plant_id`.

## Keys

The database never stores a key. `integration.secret_ref` is one of:

| Reference | Where the key is | Who sets it |
|---|---|---|
| `env:CMMS_...` | An environment variable on the API/worker hosts | An operator; the admin enters only its name |
| `vault:<uuid>` | Supabase Vault (`vault.create_secret`), readable by the service role only | The admin pastes the key; the API stores it in Vault |

* Only names starting `CMMS_` are accepted (app check and a database check constraint), so an admin
  cannot point a connector at another host secret such as `DATABASE_URL`.
* A key is only ever sent to the vendor: MaintainX `https://api.getmaintainx.com/v1` (no override) and
  Fiix `https://<company>.macmms.com` (`parser.cmms.check_base_url`, checked on connect, on test and again
  before each sync).
* The API never returns a key (`api_key` is write-only, `SecretStr`); nothing logs one; job results,
  error messages, test reports and `integration.last_error` never contain one. Tests assert this.
* Fiix keys are entered as one value `appKey:accessKey:secretKey`.
* Disconnect deletes a Vault secret we created; a host secret is the operator's and is left alone.

## Sync behaviour

* **Paging**: MaintainX `limit` (100; max 200) + `cursor` / `nextCursor`; Fiix `maxObjects` + `startIndex`,
  stop at a short page (`totalObjects` is not trusted alone: the docs do not say whether it counts the page
  or everything). A repeated cursor stops paging.
* **Limits**: 500 pages and 50,000 records per resource per sync (`PARSER_CMMS_LIMIT`); 30 s timeout
  per request; responses over 20 MB are refused.
* **Backoff**: 429 honours `Retry-After`, else MaintainX's `X-Rate-Limit-Reset` (capped at 300 s); Fiix's
  throttle answer (HTTP 200, error code 1100) waits `P_CLIENT_AUTO_RETRY_WAIT_ADVISORY_MS`; otherwise
  exponential (1 s, 2 s, 4 s... capped at 60 s). 5xx and connection errors retry the same way; at most 5
  retries, then `PARSER_CMMS_RATE_LIMITED` / `PARSER_CMMS_UNAVAILABLE` (retryable: the job retries with its
  own backoff). 401/403 is `PARSER_CMMS_AUTH` (no retry: an admin must fix the key). Other 4xx:
  `PARSER_CMMS_REQUEST_REFUSED` (details carry `reason: needs_organization | not_found` when known).
* **Fiix errors** arrive as HTTP 200 with an `error` object. They raise (auth words -> `PARSER_CMMS_AUTH`,
  else `PARSER_CMMS_REQUEST_REFUSED`, with the Fiix code only, never the vendor's text) instead of being
  read as an empty list.
* **Incremental**: the cursor is the largest `updatedAt` (MaintainX) / `intUpdated` (Fiix, epoch ms) seen,
  per resource. Work orders are requested with the updated-since filter and filtered again locally (`>=`),
  so a server that ignores the filter costs bandwidth, never correctness. Assets, locations and parts are
  reference data needed to resolve work orders and are read in full; only assets changed since the
  cursor (plus their parents, so parent links survive) are written. The cursor advances in the same
  transaction as the records: a failed sync never skips data.
* Reconnecting resets the cursor (a new key may be a new account); imports dedupe, so nothing doubles.
  A cursor saved by the earlier Fiix mapping (`dtmDateLastModified`) is an ISO time and still works.
* One sync per integration at a time; a sync that crashed stops blocking after one hour.
* **Schedule**: daily (`worker.daily_cmms_sync`, beat entry in the PR's integration notes) plus "Sync
  now". One integration failing is recorded on it and never blocks the others.

## Field mappings

**Checked 2026-12-10** against the vendors' published API documentation. We still have not run against a
live tenant from CI: the first `scripts/cmms_check.py` run against the MaintainX trial is what turns
"documented" into "proven". Record its output in the PR or pilot notes. Tests run on synthetic recordings
(`packages/parser/tests/cmms/fixtures/`) shaped like these tables.

Sources:
* **MX-API**: MaintainX OpenAPI document, https://api.getmaintainx.com/v1/openapi.json (the machine-readable
  form of https://api.getmaintainx.com/v1/docs): `GET /assets`, `/locations`, `/parts`, `/workorders`,
  `/assetcriticalities`, their parameters and response schemas.
* **MX-AUTH**: https://help.getmaintainx.com/build/authentication and https://help.getmaintainx.com/build/getting-started
  (key creation, `x-organization-id`). **MX-RATE**: https://help.getmaintainx.com/build/rate-limiting.
  **MX-POLL**: https://help.getmaintainx.com/build/polling-for-changes (`updatedAt[gte]`).
* **FX-REF**: Fiix API reference pages, https://fiixlabs.github.io/api-documentation/views/code/asset.html,
  `workorder.html`, `workorderasset.html`, `workorderpart.html`, `maintenancetype.html`, `assetcategory.html`,
  `error-response-js.html`, `method-find-js.html` (the reference at https://fiixlabs.github.io/api-documentation/
  loads these).
* **FX-GUIDE**: https://fiixlabs.github.io/api-documentation/guide.html (keys, base URI, find example).
* **FX-JS**: Fiix's official client, https://github.com/fiixlabs/fiix-cmms-client-js `src/fiix-cmms-client.js`
  (URL parameters, signature). **FX-JAVA**: https://github.com/fiixlabs/fiix-cmms-api
  `src/com/ma/cmms/api/crud/FindRequest.java`, `Error.java` (`startIndex`, throttle code 1100).

### MaintainX (auth: `Authorization: Bearer <key>`, MX-AUTH)

| Our field | MaintainX | Source | Status |
|---|---|---|---|
| auth | `Authorization: Bearer <key>`; `x-organization-id` only for a multi-organization key (else 400) | MX-AUTH | documented (**added**: organization id) |
| paging | `limit` (max 200) + `cursor`; answer `nextCursor` (+ `nextPageUrl`) | MX-API | documented |
| asset external id | `asset.id` | MX-API | documented |
| machine name | `asset.name` (else `description`) | MX-API | documented |
| manufacturer / model | `asset.manufacturer` / `asset.model` (strings), **only with `expand=manufacturer,model`**; else custom field `Manufacturer` / `Make` / `Model` | MX-API | documented (**fixed**: expand was missing) |
| serial | `asset.serialNumber`, else custom field | MX-API | documented |
| line (location) | `asset.locationId` -> `location.name` | MX-API | documented |
| parent | `asset.parentId` | MX-API | documented |
| criticality | `asset.criticalityId` -> `GET /assetcriticalities` `label` (High/Normal/... -> 1-5), else custom field `Criticality` / `Priority` | MX-API | documented (**fixed**: there is no `criticality` field) |
| install year | custom field `Year installed` / `Install date` (`expand=extra_fields`) | MX-API | documented field; the label is per plant |
| category | `asset.assetTypes[0]` (`expand=asset_types`), else custom field `Category` / `Asset type` | MX-API | documented (**fixed**: expand) |
| updated-at cursor | `updatedAt`; work orders requested with `updatedAt[gte]=2026-10-20T18:35:34.139Z` | MX-API, MX-POLL | documented (**fixed**: was `updatedAtFrom`) |
| work order external id | `workOrder.id` (display number `sequentialId` kept in provenance) | MX-API | documented |
| opened / closed | `createdAt` / `completedAt` | MX-API | documented |
| asset | `assetId`, else the expanded `asset.id` / `asset.name` (`expand=asset`) | MX-API, MX-POLL | documented (**fixed**: the list schema has `asset`, the polling example `assetId`; both are read) |
| type | first of `categories` (`expand=categories`) that maps to corrective / preventive / inspection, else `type` (`REACTIVE` -> corrective, `PREVENTIVE` -> preventive) | MX-API | documented (**fixed**: `type` added) |
| part | `parts[].id` (`expand=parts`) -> the part's vendor part number `vendors[].partNumber` (`expand=vendors`), else custom field `Part number`, else the part `name`; normalised with `normalize_catalog_number` | MX-API | documented (**fixed**: no `partId`, no `partNumber` on parts) |
| failure code | custom field `Failure code` / `Problem code` (`expand=extra_fields`) | MX-API | documented field; the label is per plant |
| downtime | not read (asset `status.downtimeType` exists; work orders carry no downtime minutes) | MX-API | open question |
| rate limit | 429; wait `X-Rate-Limit-Reset` seconds (100/min per user, 500/min per organization) | MX-RATE | documented (**fixed**) |
| key permissions | a key acts as the user who made it; no read-only key type is documented | MX-AUTH | **unconfirmed**: which roles may create keys |
| plan | "API access is available on Premium and Enterprise plans" | MX-API | documented |

### Fiix (auth: HMAC-SHA256 request signature, FX-JS)

| Our field | Fiix | Source | Status |
|---|---|---|---|
| endpoint | `POST https://<tenant>.macmms.com/api/`, body JSON sent as `Content-Type: text/plain` | FX-GUIDE, FX-JS | documented (**fixed**: content type) |
| signing | query `action=FindRequest&service=cmms&accessKey&appKey&timestamp(ms)&signatureVersion=1&signatureMethod=HmacSHA256`, in that order; header `Authorization` = lower-case hex HMAC-SHA256(secret key, that full URI without `https://`) | FX-JS | documented (**fixed**: `action` was missing) |
| paging | body `maxObjects` + `startIndex`; answer `objects`, `totalObjects` | FX-JAVA, FX-REF | documented (**fixed**: was `startObjectIndex`) |
| errors | HTTP 200 with `error {leg, code, message}`; code 1100 = throttled, wait `error.object.P_CLIENT_AUTO_RETRY_WAIT_ADVISORY_MS` | FX-REF, FX-JAVA | documented (**fixed**: was read as an empty list) |
| asset kinds | one `Asset` class; `intKind` 1 Locations and Facilities, 2 Equipment, 3 Tools, 4 Parts and Supplies; `bolIsSite` for sites | FX-REF (asset, assetcategory) | documented (**fixed**: there is no `Part` class) |
| asset external id | `Asset.strCode` (same as the Fiix CSV "Code") | FX-REF | documented |
| machine name / make / model / serial | `strName` / `strMake` / `strModel` / `strSerialNumber` | FX-REF | documented |
| machines | assets with `intKind` 2 (or no kind returned); tools, parts and places are not machines | FX-REF | documented |
| line (location) | `intAssetLocationID` -> that location asset's `strName`, else `intSiteID` -> the site's `strName` | FX-REF | documented (**fixed**: location added) |
| parent | `intAssetParentID` -> the parent's `strCode` | FX-REF | documented |
| criticality | `strCriticality` (read-only string) | FX-REF | documented (**fixed**: was `intPriority`, not an Asset field) |
| category | `intCategoryID` -> `AssetCategory.strName` | FX-REF | documented (**fixed**: was `strCategory`, not a field) |
| updated-at cursor | `intUpdated` (epoch ms, on every class); work orders filtered `{"ql": "intUpdated >= ?", "parameters": [<ms>]}` | FX-REF, FX-GUIDE (ql filters) | documented (**fixed**: Asset has no `dtmDateLastModified`) |
| work order external id | `WorkOrder.strCode` (same as the Fiix CSV "Work Order Code") | FX-REF | documented |
| opened / closed | `dtmDateCreated` / `dtmDateCompleted` | FX-REF | documented; **unconfirmed**: format and time zone (read as UTC) |
| asset | `WorkOrderAsset (intWorkOrderID, intAssetID)` -> the asset's `strName` | FX-REF | documented |
| type | `intMaintenanceTypeID` -> `MaintenanceType.intSysCode` (1 preventive, 2 damage / 3 corrective -> corrective, 8 inspection), else its `strName` | FX-REF | documented (**fixed**: the system code survives tenant renames) |
| parts | parts counted from assets with `intKind` 4; the work-order link `WorkOrderPart (intWorkOrderID, intPartID)` is not mapped yet | FX-REF | open question: which part field is the catalog number |
| failure code / downtime | `intRCAProblemID` (Enterprise tenants) not read yet | FX-REF | open question |
| key permissions | keys act as their user; the guide recommends a less privileged group | FX-GUIDE | documented |

## Troubleshooting

| Symptom (Settings > Integrations) | Look here |
|---|---|
| Test connection: "Wrong key" / "No permission" | The key or its user's access in the CMMS; the screen says where to fix it |
| "Sync failed (PARSER_CMMS_AUTH)" | The key or its read permission in the CMMS; replace the key |
| "host secret CMMS_... is not set on this server" | The operator sets that environment variable on the API and worker hosts |
| "Sync failed (PARSER_CMMS_INVALID_RESPONSE)" | The vendor changed a response shape: run `scripts/cmms_check.py` and compare with the tables above |
| Test connection says a needed field is missing | The tenant hides or renamed that field; the check output names it |
| Work orders imported but unmatched | Asset names in the CMMS vs machine names; `GET /work-orders/unmatched` |
| Stuck on "Syncing" | Worker log by `job_id`; a crashed sync unblocks after one hour |
