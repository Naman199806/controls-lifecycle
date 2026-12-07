-- Schema v2: machine-first model + AI provenance.
-- Every AI/parser-extracted fact is stored as a proposal with evidence until a person confirms it.
-- 0001 is not edited; machine.criticality (1-5) already exists there.

-- ---------------------------------------------------------------------------
-- machine: descriptive columns
-- ---------------------------------------------------------------------------
alter table machine
  add column oem                text,
  add column model              text,
  add column serial_number      text,
  add column category           text not null default 'other'
    check (category in ('plc_cell', 'servo_press', 'ultrasonic_welder', 'powder_coating',
                        'robot_cell', 'vision_system', 'conveyor', 'other')),
  add column commissioned_year  smallint
    check (commissioned_year is null or commissioned_year between 1950 and 2100);

create index machine_tenant_category_idx on machine (tenant_id, category);
create index machine_line_idx on machine (line_id);
create index machine_tenant_criticality_idx on machine (tenant_id, criticality desc);
create index device_panel_idx on device (panel_id);
create index device_catalog_part_idx on device (catalog_part_id);
create index panel_machine_idx on panel (machine_id);

-- ---------------------------------------------------------------------------
-- machine_profile: shared catalog of known machine types (read-only to tenants)
-- ---------------------------------------------------------------------------
create table machine_profile (
  id                  uuid primary key default gen_random_uuid(),
  oem                 text not null,
  model               text not null,
  category            text not null
    check (category in ('plc_cell', 'servo_press', 'ultrasonic_welder', 'powder_coating',
                        'robot_cell', 'vision_system', 'conveyor', 'other')),
  typical_components  jsonb not null default '[]'::jsonb,
  manual_url          text,
  source_url          text not null,          -- every profile cites its source
  created_at          timestamptz not null default now(),
  unique (oem, model)
);
create index machine_profile_category_idx on machine_profile (category);

-- ---------------------------------------------------------------------------
-- extraction: proposals from AI or parsers, confirmed by a person
-- ---------------------------------------------------------------------------
create table extraction (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  source_kind         text not null
    check (source_kind in ('l5x', 'aml', 'gxworks_csv', 'nameplate_photo', 'manual_pdf',
                           'storeroom_csv', 'chat')),
  source_document_id  uuid references document(id) on delete set null,
  target_table        text not null,
  target_id           uuid,                    -- null until confirmed
  payload             jsonb not null,
  confidence          numeric(4, 3) not null check (confidence between 0 and 1),
  model               text,                    -- null for deterministic parsers
  status              text not null default 'proposed'
    check (status in ('proposed', 'confirmed', 'rejected', 'superseded')),
  reviewed_by         uuid references auth.users(id),
  reviewed_at         timestamptz,
  created_at          timestamptz not null default now(),
  check (status <> 'confirmed' or (target_id is not null and reviewed_by is not null and reviewed_at is not null))
);
create index extraction_tenant_status_idx on extraction (tenant_id, status, created_at desc);
create index extraction_document_idx on extraction (source_document_id);
create index extraction_target_idx on extraction (target_table, target_id);

-- ---------------------------------------------------------------------------
-- evidence: where an extraction came from
-- ---------------------------------------------------------------------------
create table evidence (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references tenant(id) on delete cascade,  -- denormalized for RLS
  extraction_id  uuid not null references extraction(id) on delete cascade,
  kind           text not null check (kind in ('image_region', 'file_line', 'url', 'text_span')),
  locator        jsonb not null,
  excerpt        text
);
create index evidence_extraction_idx on evidence (extraction_id);
create index evidence_tenant_idx on evidence (tenant_id);

-- ---------------------------------------------------------------------------
-- llm_call_log: usage and cost only. No prompt or response text is stored.
-- ---------------------------------------------------------------------------
create table llm_call_log (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references tenant(id) on delete cascade,
  feature        text not null,
  model          text not null,
  input_tokens   integer not null check (input_tokens >= 0),
  output_tokens  integer not null check (output_tokens >= 0),
  latency_ms     integer not null check (latency_ms >= 0),
  cost_usd       numeric(12, 6) not null check (cost_usd >= 0),
  created_at     timestamptz not null default now()
);
create index llm_call_log_tenant_created_idx on llm_call_log (tenant_id, created_at desc);
create index llm_call_log_feature_idx on llm_call_log (tenant_id, feature, created_at desc);

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------
alter table extraction enable row level security;
create policy tenant_isolation on extraction for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table evidence enable row level security;
create policy tenant_isolation on evidence for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Insert-only via the service role (which bypasses RLS); tenants may only read their own rows.
alter table llm_call_log enable row level security;
create policy tenant_isolation on llm_call_log for select to authenticated
  using (tenant_id in (select my_tenant_ids()));

-- Shared catalog: read-only for signed-in users; writes only through the service role.
alter table machine_profile enable row level security;
create policy catalog_read on machine_profile for select to authenticated using (true);
