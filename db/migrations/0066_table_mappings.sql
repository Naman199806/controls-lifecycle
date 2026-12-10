-- 0066 Saved table mappings (brief 145: bring any table). Additive only.
--
--  * table_mapping: how one source of a line's tables (an Excel stop log, a SQL Server query result, an MES
--    report) maps to a target (stops | work_orders | production), as a person confirmed it column by column.
--    One row per line per source (source_key = the source name folded to letters and digits). `signature` is
--    the shape of the table (its folded headers in order, hashed): next week's export with the same signature
--    imports with no questions; a changed header asks again. `mapping` is header -> field (or 'notes' /
--    'skip'); `options` keeps what the person chose for the source (plant locale for dates, sheet, duration
--    units, ideal cycle time). `last_summary` is the last import's counts (imported, skipped by reason).
--  * The imported rows themselves go to the existing tables (downtime_event / production_run via mes_import,
--    work_order via work_order_import, resolved incident for a stop whose log says what fixed it), so the
--    pilot report, KPIs and "seen before" read them like any other source.
-- Read-only toward the plant: nothing here is written to a PLC, MES, CMMS or the plant's database. Files are
-- read in memory and not kept.

create table table_mapping (
  id             uuid primary key,                                  -- UUIDv7 from the app
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid not null references line(id) on delete cascade,
  source_name    text not null check (char_length(btrim(source_name)) between 1 and 120),
  source_key     text not null check (source_key ~ '^[a-z0-9]{1,120}$'),
  target         text not null check (target in ('stops', 'work_orders', 'production')),
  signature      text not null check (signature ~ '^[0-9a-f]{32}$'),
  headers        text[] not null check (cardinality(headers) between 1 and 200),
  mapping        jsonb not null check (jsonb_typeof(mapping) = 'object'),
  options        jsonb not null default '{}'::jsonb check (jsonb_typeof(options) = 'object'),
  confirmed_by   uuid references auth.users(id) on delete set null,
  confirmed_at   timestamptz not null default now(),
  use_count      integer not null default 0 check (use_count >= 0),
  last_used_at   timestamptz,
  last_summary   jsonb,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint table_mapping_source_uniq unique (tenant_id, line_id, source_key)
);
create index table_mapping_line_idx on table_mapping (line_id, id);
create index table_mapping_confirmed_by_idx on table_mapping (confirmed_by);

alter table table_mapping enable row level security;
create policy tenant_isolation on table_mapping for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
