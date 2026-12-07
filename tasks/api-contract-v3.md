# API contract v3: persistence and plant hierarchy (lead-owned; briefs 29 and 31 follow it)

All v1/v2 rules apply (auth scopes, error envelope, X-Request-ID). Every list endpoint is cursor-paginated:
`?cursor=<opaque>&limit=<1..200, default 50>` -> `{ items: T[], next_cursor: string|null }`.
Tenant comes from the principal; it is never a request parameter.

Plant hierarchy (scope `plant:read` / `plant:write`)
- POST /plants {name, site_code?} -> Plant           GET /plants -> Page[Plant]
- POST /plants/{id}/lines {name} -> Line             GET /plants/{id}/lines -> Page[Line]
- POST /lines/{id}/machines {name, oem?, model?, serial_number?, category?, criticality?} -> Machine
- GET /lines/{id}/machines -> Page[Machine]          GET /machines/{id} -> Machine
- GET /machines/{id}/devices -> Page[StoredDevice]   GET /devices/{id} -> StoredDevice

Ingest into a machine (scope `ingest:write`)
- POST /machines/{id}/ingest (multipart file) -> 202 {job_id, state}; the job parses the file, stores the
  document, and upserts devices into that machine (idempotent by machine + device name).
- GET /jobs/{id} result for machine ingests: {document_id, devices_upserted, warnings[]}.

Storeroom (scope `inventory:write`)
- POST /plants/{id}/storerooms {name} -> Storeroom
- PUT /storerooms/{id}/items (multipart .csv) -> {items_written, rejected[]}
- GET /machines/{id}/coverage -> {matches: Match[]} (devices of the machine vs all storerooms of its plant)

Types: Plant{id,name,site_code,created_at}, Line{id,plant_id,name}, Machine{id,line_id,name,oem,model,
serial_number,category,criticality}, StoredDevice{id,machine_id,device: Device,first_seen_at,last_seen_at,
source_document_id}, Storeroom{id,plant_id,name}. Category values per db 0002 check constraint.
