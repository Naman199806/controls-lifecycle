-- 0019 MES / downtime imports for line KPIs (brief 75). Additive only.
--
--  * mes_import: one row per imported file (provenance: file name, kind, file type, row counts,
--    rejected rows). Tenant table with the usual RLS policy.
--  * production_run: good / scrap counts for one shift (or other period) of a line, or of one machine,
--    with the ideal cycle time used for performance.
--  * downtime_event: one stop with its reason code / text and whether it was planned. Planned stops
--    are excluded from availability (rules.kpi documents the definitions).
-- Read-only toward the MES: these rows are copies of an export, never written back. Each row keeps
-- the reference it was matched on (machine_ref / line_ref) and the file row it came from.

create table mes_import (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  filename            text not null,
  kind                text not null check (kind in ('downtime', 'production')),
  file_type           text not null check (file_type in ('csv', 'xlsx')),
  column_map          jsonb not null default '{}'::jsonb,
  total_rows          integer not null default 0 check (total_rows >= 0),
  imported_rows       integer not null default 0 check (imported_rows >= 0),
  rejected_rows       integer not null default 0 check (rejected_rows >= 0),
  matched_rows        integer not null default 0 check (matched_rows >= 0),
  rejected            jsonb not null default '[]'::jsonb,   -- [{row, reason}], capped by the app
  unmatched           jsonb not null default '[]'::jsonb,   -- [{row, machine_ref, line_ref, reason}], capped
  imported_by         uuid references auth.users(id),
  created_at          timestamptz not null default now()
);
create index mes_import_tenant_idx on mes_import (tenant_id, created_at desc);

alter table mes_import enable row level security;
create policy tenant_isolation on mes_import for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table production_run (
  id                   uuid primary key default gen_random_uuid(),
  tenant_id            uuid not null references tenant(id) on delete cascade,
  import_id            uuid references mes_import(id) on delete set null,
  line_id              uuid references line(id) on delete cascade,
  machine_id           uuid references machine(id) on delete cascade,
  line_ref             text,
  machine_ref          text,
  natural_key          text not null,          -- line_ref|machine_ref|start: a re-import updates the row
  shift                text,
  started_at           timestamptz not null,
  ended_at             timestamptz not null,
  good_count           integer not null check (good_count >= 0),
  scrap_count          integer not null default 0 check (scrap_count >= 0),
  ideal_cycle_seconds  double precision not null check (ideal_cycle_seconds > 0),
  source_row           integer check (source_row >= 1),
  match_method         text,
  match_reason         text,
  created_at           timestamptz not null default now(),
  check (ended_at > started_at)
);
create unique index production_run_natural_uidx on production_run (tenant_id, natural_key);
create index production_run_line_idx    on production_run (line_id, started_at);
create index production_run_machine_idx on production_run (machine_id, started_at);
create index production_run_tenant_idx  on production_run (tenant_id, started_at);
create index production_run_import_idx  on production_run (import_id);

alter table production_run enable row level security;
create policy tenant_isolation on production_run for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table downtime_event (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references tenant(id) on delete cascade,
  import_id      uuid references mes_import(id) on delete set null,
  line_id        uuid references line(id) on delete cascade,
  machine_id     uuid references machine(id) on delete cascade,
  line_ref       text,
  machine_ref    text,
  natural_key    text not null,                -- machine_ref|line_ref|start
  started_at     timestamptz not null,
  ended_at       timestamptz not null,
  reason_code    text,
  reason_text    text,
  planned        boolean not null default false,
  source_row     integer check (source_row >= 1),
  match_method   text,
  match_reason   text,
  created_at     timestamptz not null default now(),
  check (ended_at >= started_at)
);
create unique index downtime_event_natural_uidx on downtime_event (tenant_id, natural_key);
create index downtime_event_line_idx    on downtime_event (line_id, started_at);
create index downtime_event_machine_idx on downtime_event (machine_id, started_at);
create index downtime_event_tenant_idx  on downtime_event (tenant_id, started_at);
create index downtime_event_import_idx  on downtime_event (import_id);

alter table downtime_event enable row level security;
create policy tenant_isolation on downtime_event for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
