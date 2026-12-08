-- 0038 Migration center (brief 105). Additive only.
--
--  * migration_project: one guided move of a plant (or one line first) from a source system (CMMS,
--    spreadsheets, SQL behind Power BI, MES, historian, PLC/robot/HMI projects, manuals) to Racklore.
--    `phase` walks discover -> line_pilot -> parallel_run -> expand -> cutover. The optional cut-over
--    checklist (which workflows move first, what stays in the CMMS, sign-off) is the customer's decision.
--  * migration_step: insert-only log of what was done (map, dry_run, import, resync, phase, cutover) with
--    counts and the report JSON (rejected rows with reasons, duplicates, unmatched machines, reconciliation).
--  * mapping_template: the column mapping a tenant saved for one source and entity, reused next time and
--    for other lines. `version` counts the edits.
-- Read-only toward the plant: nothing here writes to a CMMS, MES, historian, database or PLC, and nothing
-- is deleted or written back in any phase. Stopping a migration is just stopping.

create table migration_project (
  id            uuid primary key,                          -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  name          text not null check (length(name) between 1 and 200),
  source        text not null check (source ~ '^[a-z0-9_]{1,40}$'),   -- parser.migration.SOURCES key
  scope         text not null check (scope in ('line', 'plant')),
  plant_id      uuid not null references plant(id) on delete cascade,
  line_id       uuid references line(id) on delete set null,
  phase         text not null default 'discover'
                check (phase in ('discover', 'line_pilot', 'parallel_run', 'expand', 'cutover')),
  cutover       jsonb not null default '{}'::jsonb,        -- {move_first, stays_in_source, signed_off_by, ...}
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint migration_project_tenant_id_uniq unique (tenant_id, id),   -- target of tenant-scoped FKs
  constraint migration_project_line_scope check (scope <> 'line' or line_id is not null),
  constraint migration_project_cutover_object check (jsonb_typeof(cutover) = 'object')
);
create index migration_project_tenant_idx on migration_project (tenant_id, id);
create index migration_project_plant_idx on migration_project (plant_id);
create index migration_project_line_idx on migration_project (line_id);
create index migration_project_created_by_idx on migration_project (created_by);

alter table migration_project enable row level security;
create policy tenant_isolation on migration_project for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table migration_step (
  id            uuid primary key,                          -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  project_id    uuid not null,
  kind          text not null check (kind in ('map', 'dry_run', 'import', 'resync', 'phase', 'cutover')),
  entity        text check (entity is null or entity ~ '^[a-z_]{1,40}$'),
  status        text not null check (status in ('done', 'warning', 'failed')),
  filename      text check (length(filename) <= 255),
  counts        jsonb not null default '{}'::jsonb,
  report        jsonb not null default '{}'::jsonb,
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  constraint migration_step_counts_object check (jsonb_typeof(counts) = 'object'),
  constraint migration_step_report_object check (jsonb_typeof(report) = 'object'),
  -- FK checks bypass RLS: pairing tenant_id with the project stops a step pointing at another tenant's project
  constraint migration_step_project_fk foreign key (tenant_id, project_id)
    references migration_project (tenant_id, id) on delete cascade
);
create index migration_step_project_idx on migration_step (tenant_id, project_id, id);
create index migration_step_created_by_idx on migration_step (created_by);

alter table migration_step enable row level security;
create policy tenant_isolation on migration_step for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table mapping_template (
  id            uuid primary key,                          -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  source        text not null check (source ~ '^[a-z0-9_]{1,40}$'),
  entity        text not null check (entity ~ '^[a-z_]{1,40}$'),
  column_map    jsonb not null,                            -- field -> source header
  version       integer not null default 1 check (version >= 1),
  updated_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint mapping_template_one_per_source unique (tenant_id, source, entity),
  constraint mapping_template_is_object check (jsonb_typeof(column_map) = 'object')
);
create index mapping_template_updated_by_idx on mapping_template (updated_by);

alter table mapping_template enable row level security;
create policy tenant_isolation on mapping_template for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
