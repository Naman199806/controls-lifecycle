# Error codes

Every typed error subclasses `parser.core.errors.AppError` and carries a stable `code`.
The API maps codes to HTTP status in one place (`api/core/errors.py`). Adding an error class
requires a row here (enforced by `tests/test_errors.py` in each package).

| code | meaning | raised by | HTTP status suggestion | retryable | what to check |
|---|---|---|---|---|---|
| `APP_ERROR` | Generic base; should not be raised directly | `AppError` | 500 | no | Find the more specific subclass that should be raised |
| `PARSER_L5X_INVALID` | Rockwell L5X file is not valid or not a supported export | `L5XParseError` (`parser.formats.rockwell_l5x`) | 422 | no | File is an unmodified L5X export (not ACD); XML well-formed |
| `PARSER_AML_INVALID` | Siemens AutomationML file is invalid | `AMLParseError` (`parser.formats.siemens_aml`) | 422 | no | File is a TIA Portal AML export; XML well-formed |
| `PARSER_GX_INVALID` | Mitsubishi GX Works CSV is invalid | `GXParseError` (`parser.formats.mitsubishi_gx`) | 422 | no | Header row and encoding of the exported CSV |
| `PARSER_STOREROOM_INVALID` | Storeroom/spares spreadsheet is invalid | `StoreroomParseError` (`parser.inventory.storeroom`) | 422 | no | Required columns present; file is CSV/XLSX as expected |
| `PARSER_WORKORDERS_INVALID` | CMMS work-order export (Maximo, SAP PM, Fiix, generic CSV) is invalid or over the row limit (`details.max_rows`) | `WorkOrderParseError`, `WorkOrderLimitError` (`parser.workorders`) | 422 | no | Header row matches a known export or the column mapping; split files over the row limit |
| `PARSER_PDF_INVALID` | OEM manual / spare-parts list is not a readable PDF (`details.reason`: not_pdf, too_large, encrypted, unreadable) | `ManualPdfError` and subclasses (`parser.documents`) | 422 | no | File is a PDF under 25 MB without an open password; text is selectable (scanned images have no text) |
| `PARSER_ROBOT_INVALID` | FANUC .LS / controller summary, ABB RAPID module / system summary, or robot alarm-log CSV is not readable, binary, or over a limit (`details.limit`) | `RobotParseError` (`parser.robots`) | 422 | no | File is an ASCII/text export (not a compiled .TP or backup image); alarm CSV has Code and Time columns; under 5 MB / 20,000 rows |
| `RULES_DATA_INVALID` | Rule data file failed validation; nothing from it is loaded | `RuleDataError` (`rules.loader`) | 500 | no | Rule YAML schema, cited source present, rules CI job |
| `RULES_FIRMWARE_INVALID` | Firmware string is not a dotted numeric revision | `FirmwareParseError` (`rules.firmware`) | 422 | no | Raw firmware string from the device record |
| `AI_PROVIDER_NOT_CONFIGURED` | LLM provider key, model or package missing | `ProviderConfigError` (`ai.core.config`), `ConfigError` (`ai.providers.openai_client`) | 503 | no | `AI_PROVIDER`, `AI_MODEL`, API key env vars; optional extras installed |
| `AI_PROVIDER_UNAVAILABLE` | Provider call failed (transport, rate limit, 5xx, retries exhausted) | `LLMProviderError` (`ai.providers.anthropic_client`) | 502 | yes (unless raised with `retryable=False`, e.g. missing key or 4xx) | Provider status, rate limits, `llm_call_log` by request_id |
| `AI_OUTPUT_INVALID` | Model did not return JSON matching the schema after one repair | `StructuredOutputError` (`ai.core.structured`) | 502 | no | Prompt/schema for the feature; eval set |
| `AI_INPUT_INVALID` | Nameplate image missing, too large, or unsupported type | `NameplateInputError` (`ai.features.nameplate`) | 400 | no | Upload size and content type |
| `AI_EXTRACTION_FAILED` | Nameplate extraction never produced valid output | `NameplateExtractionError` (`ai.features.nameplate`) | 502 | no | Image legibility; nameplate eval set |
| `STORE_NOT_FOUND` | Row does not exist or is not visible to this tenant (RLS) | `StoreNotFound` (`store.errors`) | 404 | no | Id is correct; caller's tenant owns the row |
| `STORE_INVALID_TRANSITION` | Extraction is not `proposed`, or confirm has no `target_id` | `StoreInvalidTransition` (`store.errors`) | 409 | no | Current extraction status; pass `target_id` on confirm |
| `STORE_INVALID_CURSOR` | Pagination cursor is malformed or belongs to another list | `StoreInvalidCursor` (`store.errors`) | 400 | no | Pass back `next_cursor` unchanged, to the same list |
| `STORE_INVALID_INPUT` | A value the database would reject, caught before SQL (e.g. unknown extraction `source_kind`) | `StoreInvalidInput` (`store.errors`) | 422 | no | Use one of the allowed values listed in `details.allowed` |
| `STORAGE_DOCUMENT_TOO_LARGE` | Upload exceeds the document store size limit (S3_MAX_BYTES) | `jobqueue.storage_s3` | 413 | no | File size vs S3_MAX_BYTES |
| `STORAGE_NOT_CONFIGURED` | DOCUMENT_STORE=s3 but bucket/credentials are missing | `jobqueue.storage_s3` | 503 | no | S3_* environment variables |
| `STORAGE_REQUEST_FAILED` | Object storage returned an error or timed out | `jobqueue.storage_s3` | 502 | yes | Bucket status, credentials, network; retry |
| `STORE_FORBIDDEN` | Caller is not a member of the tenant, or their role cannot manage members | `TenantForbidden` (`store.tenants`) | 403 | no | Caller's membership and role (owner/admin manage members) |
| `STORE_LAST_OWNER` | Removing this member would leave the tenant without an owner | `LastOwnerError` (`store.tenants`) | 409 | no | Promote or invite another owner first |
| `STORE_SANDBOX_FULL` | Too many live sandboxes right now | `SandboxFull` (`store.sandbox`) | 503 | yes | Try again in a few minutes |
| `LINE_HUB_HANDOVER_REQUIRED` | The member still owns line work (workspace drafts, open change requests, steward roles) | `HandoverRequiredError` (`store.tenants`) | 409 | no | Hand the work over at `/workspace/handover`, or record a skip with a reason, then remove the member |
| `ALERTS_EMAIL_NOT_CONFIGURED` | `ALERTS_EMAIL_PROVIDER` names an unknown email provider | `worker.jobs_alerts` (permanent job error) | 500 | no | Set `ALERTS_EMAIL_PROVIDER` to a supported provider (default `console`) |
| `ALERTS_INVALID_THRESHOLD` | Alert job `risk_threshold` is outside 1-100 | `worker.jobs_alerts` (permanent job error) | 422 | no | Pass a threshold between 1 and 100 or omit it to use the rule default |
| `PARSER_ASSETS_INVALID` | Asset register (Maximo, SAP PM, Fiix, generic CSV/XLSX) is invalid or over the row limit (`details.max_rows`) | `AssetParseError`, `AssetLimitError` (`parser.assets`) | 422 | no | Header row matches a known export or the column mapping; split files over the row limit; save .xls as .xlsx |
| `PARSER_MES_INVALID` | MES export (downtime log or production counts, CSV/XLSX) is invalid, needs a kind or column mapping, or is over the row limit (`details.max_rows`) | `MesParseError`, `MesLimitError` (`parser.mes`) | 422 | no | Pick the kind and map the columns (`details.missing`); split files over the row limit; save .xls as .xlsx |
| `PARSER_MIGRATION_INVALID` | Migration center: unknown source, an entity the source does not provide, an empty file, or a mapping the importer refuses | `MigrationParseError` (`parser.migration`) | 422 | no | Pick the entity and map the fields in `details.missing`; `details.importer_code` names the importer's own code |
| `PARSER_PROCESS_INVALID` | Process-data export (historian / MES / PLC-log CSV, wide or long) or spec-limit CSV is invalid or over a cap (`details.max_rows`, `details.max_parameters`, `details.max_samples_per_parameter`) | `ProcessParseError`, `ProcessLimitError` (`parser.process`) | 422 | no | Name the timestamp / tag / value columns; split files over a cap by date |
| `PARSER_CMMS_ERROR` | Base of the CMMS connector errors; should not be raised directly | `CmmsError` (`parser.cmms`) | 422 | no | Find the more specific subclass |
| `PARSER_CMMS_AUTH` | MaintainX / Fiix refused the stored key (HTTP 401/403) | `CmmsAuthError` (`parser.cmms`) | 422 | no | Reconnect in Settings > Integrations with a key that has read access; Fiix keys are `appKey:accessKey:secretKey` |
| `PARSER_CMMS_RATE_LIMITED` | The CMMS kept answering 429 after the bounded retries (Retry-After honoured, capped) | `CmmsRateLimited` (`parser.cmms`) | 422 | yes | Wait for the next sync; check other tools sharing the same API key |
| `PARSER_CMMS_UNAVAILABLE` | CMMS unreachable, timed out or answered 5xx after the bounded retries | `CmmsUnavailable` (`parser.cmms`) | 422 | yes | Vendor status page; outbound HTTPS from the worker host |
| `PARSER_CMMS_REQUEST_REFUSED` | CMMS answered another 4xx (wrong Fiix address, unknown resource), or the integration is misconfigured | `CmmsRequestError` (`parser.cmms`) | 422 | no | `base_url` of the integration; `details.status` |
| `PARSER_CMMS_INVALID_RESPONSE` | CMMS answer is not JSON or not the shape we read | `CmmsInvalidResponse` (`parser.cmms`) | 422 | no | API version; compare with the field table in docs/integrations/cmms.md |
| `PARSER_CMMS_LIMIT` | More pages or records than one sync reads (`details.max_pages`, `details.max_items`) | `CmmsLimitError` (`parser.cmms`) | 422 | no | Very large CMMS: raise the limit deliberately or sync per site |
| `PARSER_CMMS_WRITE_REFUSED` | A request that could change the CMMS was about to be sent and was refused (connectors are read-only) | `CmmsWriteRefused` (`parser.cmms`) | 422 | no | A bug: only GET and Fiix `FindRequest` may be sent |
| `COLLECTOR_OPCUA_UNAVAILABLE` | OPC UA server unreachable or the session dropped | `collector.opcua.readonly` | n/a (collector) | yes | Endpoint URL, network path from the collector PC, read-only user; the collector retries with backoff |
| `COLLECTOR_MQTT_PAYLOAD_INVALID` | MQTT message could not be decoded (bad JSON or Sparkplug B protobuf) | `collector.mqtt.errors` | n/a (collector) | no | Topic map and payload format (plain JSON vs Sparkplug B) |
| `COLLECTOR_MQTT_READ_ONLY` | Something tried to publish or send a Sparkplug command; refused (collector is subscribe-only) | `collector.mqtt.errors` | n/a (collector) | no | A bug: the collector never publishes NCMD/DCMD or data |
| `COLLECTOR_SQL_NOT_SELECT` | A query for the read-only SQL source is not one plain SELECT (or WITH ... SELECT), or contains a write/DDL/exec keyword | `collector.sql` | n/a (collector) | no | Fix the allow-list entry; only SELECT runs (docs/migration/sql-database.md) |
| `COLLECTOR_SOURCE_UNAVAILABLE` | A live source (OPC UA, MQTT, historian, MES) cannot be reached or browsed | `collector.sources` | n/a (collector) | yes | Check the endpoint and the plant firewall; the health page shows the last value seen (docs/connect/) |
| `COLLECTOR_SOURCE_READ_ONLY` | Something asked a source adapter to write; adapters have no write path | `collector.sources` | n/a (collector) | no | A bug: report it. Racklore never writes to plant systems |
| `PARTNER_COPIA_AUTH` | Copia: the token was refused | `integrations.copia` | 502 | no | See docs/integrations/copia.md |
| `PARTNER_COPIA_UNAVAILABLE` | Copia: Copia did not answer | `integrations.copia` | 502 | yes | See docs/integrations/copia.md |
| `PARTNER_COPIA_RATE_LIMITED` | Copia: Copia asked us to slow down | `integrations.copia` | 502 | yes | See docs/integrations/copia.md |
| `PARTNER_COPIA_INVALID_RESPONSE` | Copia: Copia sent a reply we could not read | `integrations.copia` | 502 | no | See docs/integrations/copia.md |
| `PARTNER_COPIA_REQUEST_REFUSED` | Copia: Copia refused the request | `integrations.copia` | 502 | no | See docs/integrations/copia.md |
| `PARTNER_COPIA_WRITE_REFUSED` | Copia: something tried a write call; the client is read-only | `integrations.copia` | 500 | no | See docs/integrations/copia.md |
| `PARTNER_COPIA_LIMIT` | Copia: a sync hit its page or size limit | `integrations.copia` | 502 | yes | See docs/integrations/copia.md |
| `PARTNER_COPIA_ERROR` | Copia: any other Copia error | `integrations.copia` | 502 | yes | See docs/integrations/copia.md |
| `PARTNER_SPARETECH_AUTH` | SPARETECH: the token was refused | `integrations.sparetech` | 502 | no | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_UNAVAILABLE` | SPARETECH: SPARETECH did not answer | `integrations.sparetech` | 502 | yes | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_RATE_LIMITED` | SPARETECH: SPARETECH asked us to slow down | `integrations.sparetech` | 502 | yes | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_INVALID_RESPONSE` | SPARETECH: SPARETECH sent a reply we could not read | `integrations.sparetech` | 502 | no | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_REQUEST_REFUSED` | SPARETECH: SPARETECH refused the request | `integrations.sparetech` | 502 | no | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_WRITE_REFUSED` | SPARETECH: something tried a write call; the client is read-only | `integrations.sparetech` | 500 | no | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_LIMIT` | SPARETECH: a sync hit its page or size limit | `integrations.sparetech` | 502 | yes | See docs/integrations/sparetech.md |
| `PARTNER_SPARETECH_ERROR` | SPARETECH: any other SPARETECH error | `integrations.sparetech` | 502 | yes | See docs/integrations/sparetech.md |
| `COLLECTOR_SQL_NOT_ALLOWED` | The query or its parameters are not on the site's allow list | `collector.sql` | n/a (collector) | no | Plant IT adds the query to the allow list (queries.toml) |
| `COLLECTOR_SQL_TOO_MANY_ROWS` | An allow-listed query returned more rows than its `max_rows` | `collector.sql` | n/a (collector) | no | Narrow the query (date range, site) or raise `max_rows` |
| `RULES_RETROFIT_INVALID` | Retrofit request is invalid (card, channel or sensor does not fit) | `RetrofitInputError` (`rules.wiring`) | 422 | no | Pick a free channel of the right type; check sensor output (PNP/NPN) and voltage |
| `CAD_ERROR` | Generic CAD error base | `CadError` (`cad.errors`) | 500 | no | Find the specific subclass |
| `CAD_TEMPLATE_UNKNOWN` | No such fixture/bracket template | `cad.errors` | 422 | no | Use a template id from `GET /cad/templates` |
| `CAD_PARAMS_INVALID` | Template parameters out of range or failing a DFM check (`details.errors`) | `cad.errors` | 422 | no | Fix the listed parameters |
| `CAD_BUILD_UNAVAILABLE` | Geometry kernel (build123d) not installed on the worker | `cad.errors` | 500 | no | Install the worker's `cad` extra |
| `CAD_BUILD_FAILED` | Geometry build or export failed | `cad.errors` | 500 | no | Parameters near a limit; see the job error detail |
| `CAD_TEMPLATE_CHANGED` | Template version changed since the part was drafted; rebuild needed | `jobs_cad` (job-level) | 409 | no | Re-open the part and rebuild with the current template |
| `PARSER_HMI_INVALID` | HMI alarm configuration export or alarm log could not be read | `HmiParseError` (`parser.hmi`) | 422 | no | Export it again from the HMI project (FactoryTalk alarm XML, WinCC alarm list, alarm log CSV) |
| `JOBS_INLINE_BUSY` | Inline job pool (JOBS_MODE=inline) is full; the job was not run | `api.core.inline_jobs` (job-level failure) | 503 | yes | Retry later, or raise `JOBS_INLINE_*` limits; use the Celery worker for heavy load |
| `TICKET_*` (in `details.ticket_code`) | A ticket rule refused the change: `TICKET_OWNER_REQUIRED`, `TICKET_TITLE_REQUIRED`, `TICKET_WAIT_REASON_REQUIRED`, `TICKET_CLOSE_REASON_UNKNOWN`, `TICKET_DUPLICATE_TARGET_REQUIRED`, `TICKET_DUPLICATE_OF_SELF`, `TICKET_FILE_TOO_LARGE` (422, `STORE_INVALID_INPUT`); `TICKET_VERIFY_NEEDS_DONE`, `TICKET_COMMENT_NOT_YOURS`, `TICKET_COMMENT_STRUCK` (409, `STORE_INVALID_TRANSITION`). A Restricted ticket the caller may not open is a plain 404 | `store.tickets` | 422 / 409 / 404 | no | Read the message: it says what to add (an owner, a wait reason, the original ticket) or why it is closed to edits |
