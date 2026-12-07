# API contract v2 (lead-owned; briefs 14 and 15 both follow this exactly)

All endpoints: JSON responses, `X-API-Key` auth as in v1. Every error body:
`{ "detail": str, "error": { "code": str, "message": str, "request_id": str } }` (detail kept for v1 clients).
Every response carries `X-Request-ID`. Source of truth for shapes: `contracts/openapi.json`.

POST /ingest/file            (v1, unchanged) -> IngestResult
POST /storeroom/import       multipart `file` (.csv) -> { items: StoreroomItem[], rejected: {row:int, reason:str}[] }
POST /match                  { devices: Device[], items: StoreroomItem[] } -> { matches: Match[] }
POST /nameplate              multipart `file` (jpeg/png/webp <=10MB), optional form `hint`
                             -> NameplateProposal | 503 { detail: "AI provider not configured" }
POST /copilot/ask            { question: str, devices: Device[], items?: StoreroomItem[], history?: {role, text}[] }
                             -> { text: str, citations: str[], tool_calls_made: str[] } | 503 as above

Types (snake_case, mirror the Python dataclasses):
Device            name, catalog_number, series|null, raw_catalog_number, vendor|null, firmware|null,
                  parent|null, slot|null, address|null, keying|null, inhibited, is_controller
StoreroomItem     catalog_number, series|null, raw_catalog_number, description|null, manufacturer|null,
                  qty_on_hand, bin_location|null, min_qty|null, unit_cost|null (string decimal)
Match             device_name, catalog_number, series|null, match_type ("exact"|"series_mismatch"|"no_spare"),
                  qty_available, bins[], mismatch_series[], mismatch_qty, mismatch_bins[]
NameplateProposal manufacturer, catalog_number, catalog_number_normalized, series, product_type,
                  serial_number, firmware, voltage, current, frequency, date_code,
                  confidence: {field: number}, overall_confidence, unreadable_fields[], notes[]
                  (all scalar fields nullable)
