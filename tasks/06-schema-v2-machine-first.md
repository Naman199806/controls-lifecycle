# 06 Schema v2: machine-first model + AI provenance

Goal: every device belongs to a machine (servo press, ultrasonic welder, powder line, robot cell...),
and every AI-extracted fact is stored as a *proposal* with evidence until a person confirms it.

Own: `db/migrations/0002_machine_first_and_provenance.sql`, `db/tests/**` (new), `db/README.md`.
Do not edit 0001.

Requirements
- `machine`: add oem, model, serial_number, category (enum-like text check: plc_cell, servo_press,
  ultrasonic_welder, powder_coating, robot_cell, vision_system, conveyor, other), commissioned_year,
  criticality (1-5). Tenant RLS like the 0001 tables.
- `machine_profile` (shared catalog, read-only to tenants like catalog_part): oem, model, category,
  typical_components jsonb, manual_url, source_url required.
- `extraction`: tenant-scoped proposals from AI or parsers. Columns: source_kind (l5x, aml, gxworks_csv,
  nameplate_photo, manual_pdf, storeroom_csv, chat), source_document_id -> document, target_table,
  target_id (nullable until confirmed), payload jsonb, confidence numeric(4,3) 0..1, model text,
  status (proposed, confirmed, rejected, superseded), reviewed_by -> auth user, reviewed_at, created_at.
- `evidence`: extraction_id, kind (image_region, file_line, url, text_span), locator jsonb, excerpt text.
- `llm_call_log` (tenant-scoped, insert-only via service role): feature, model, input_tokens,
  output_tokens, latency_ms, cost_usd numeric, created_at. No prompt text stored.
- Indexes for the obvious lookups. All new tenant tables get the tenant_isolation policy.
- Tests: SQL syntax check with `pglast` (pip) for 0001+0002, plus a pytest that asserts every table
  with a tenant_id column has RLS enabled and a policy (parse the SQL, no live database needed).
- README: how to apply with the Supabase CLI.
