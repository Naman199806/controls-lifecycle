-- 0020 Process parameters and drift (brief 77). Additive only.
--
--  * process_parameter: one watched parameter per machine (temperature, pressure, torque, cycle time),
--    with its engineering unit, spec limits (target / LSL / USL, from a spec CSV or typed in), an
--    optional baseline period, and the last SPC evaluation (status, Cpk, control limits) so lists
--    stay cheap. The evaluation is computed by rules.spc (deterministic); nothing here is AI.
--  * process_import: one row per imported historian / MES / PLC-log CSV (provenance + counts).
--  * process_sample: the time series. One value per parameter per timestamp (a re-import of an
--    overlapping export updates instead of duplicating). Retention cap: the app keeps at most
--    100 000 samples per parameter and deletes the oldest beyond that (store.process_params).
--  * process_event: SPC rule flags and out-of-spec runs from the last evaluation, each citing its
--    rule source. Replaced on every evaluation.
-- Read-only toward plant systems: these are copies of exports, never written to a PLC, MES or historian.

create table process_parameter (
  id               uuid primary key,                       -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  name             text not null check (length(name) between 1 and 200),
  unit             text check (length(unit) <= 40),
  target           double precision,
  lsl              double precision,
  usl              double precision,
  spec_source      text check (spec_source in ('csv', 'manual')),
  spec_note        text check (length(spec_note) <= 300),
  spec_updated_at  timestamptz,
  spec_updated_by  uuid references auth.users(id) on delete set null,
  baseline_start   timestamptz,
  baseline_end     timestamptz,
  status           text not null default 'insufficient_data'
    check (status in ('in_control', 'drifting', 'out_of_spec', 'insufficient_data')),
  flag_count       integer not null default 0 check (flag_count >= 0),
  event_count      integer not null default 0 check (event_count >= 0),
  cpk              double precision,
  center           double precision,
  ucl              double precision,
  lcl              double precision,
  sample_count     integer not null default 0 check (sample_count >= 0),
  first_ts         timestamptz,
  last_ts          timestamptz,
  last_value       double precision,
  evaluated_at     timestamptz,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint process_parameter_name_uniq unique (tenant_id, machine_id, name),
  constraint process_parameter_tenant_id_uniq unique (tenant_id, id),   -- target of tenant-scoped FKs
  constraint process_parameter_limits check (lsl is null or usl is null or lsl < usl),
  constraint process_parameter_target check (
    target is null or ((lsl is null or target >= lsl) and (usl is null or target <= usl))),
  constraint process_parameter_baseline check (
    (baseline_start is null) = (baseline_end is null) and (baseline_start is null or baseline_start < baseline_end))
);
create index process_parameter_machine_idx on process_parameter (machine_id, id);
create index process_parameter_spec_by_idx on process_parameter (spec_updated_by);

alter table process_parameter enable row level security;
create policy tenant_isolation on process_parameter for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table process_import (
  id                uuid primary key,                      -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  machine_id        uuid not null references machine(id) on delete cascade,
  filename          text not null check (length(filename) between 1 and 300),
  layout            text not null check (layout in ('wide', 'long')),
  total_rows        integer not null default 0 check (total_rows >= 0),
  imported_samples  integer not null default 0 check (imported_samples >= 0),
  rejected_rows     integer not null default 0 check (rejected_rows >= 0),
  rejected          jsonb not null default '[]'::jsonb,   -- [{row, column, reason}], capped by the app
  parameters        jsonb not null default '[]'::jsonb,   -- parameter names in the file
  imported_by       uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now()
);
create index process_import_tenant_idx on process_import (tenant_id, created_at desc);
create index process_import_machine_idx on process_import (machine_id);
create index process_import_by_idx on process_import (imported_by);

alter table process_import enable row level security;
create policy tenant_isolation on process_import for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table process_sample (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  parameter_id  uuid not null,
  ts            timestamptz not null,
  value         double precision not null check (value not in ('NaN', 'Infinity', '-Infinity')),
  import_id     uuid references process_import(id) on delete set null,
  source_row    integer check (source_row >= 1),
  primary key (parameter_id, ts),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's parameter
  foreign key (tenant_id, parameter_id) references process_parameter (tenant_id, id) on delete cascade
);
create index process_sample_tenant_idx on process_sample (tenant_id, parameter_id);
create index process_sample_import_idx on process_sample (import_id);

alter table process_sample enable row level security;
create policy tenant_isolation on process_sample for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table process_event (
  id            uuid primary key,                          -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  parameter_id  uuid not null,
  kind          text not null check (kind in ('spc_rule', 'out_of_spec')),
  rule_id       text not null check (rule_id ~ '^(nelson_[1-8]|above_usl|below_lsl)$'),
  title         text not null check (length(title) between 1 and 200),
  direction     text check (direction in ('high', 'low', 'up', 'down')),
  start_ts      timestamptz not null,
  end_ts        timestamptz not null,
  sample_count  integer not null check (sample_count >= 1),
  peak          double precision,
  limit_value   double precision,
  citation      text not null check (length(citation) between 1 and 600),
  created_at    timestamptz not null default now(),
  constraint process_event_span check (start_ts <= end_ts),
  foreign key (tenant_id, parameter_id) references process_parameter (tenant_id, id) on delete cascade
);
create index process_event_machine_idx on process_event (tenant_id, machine_id, start_ts desc, id desc);
create index process_event_machine_fk_idx on process_event (machine_id);
create index process_event_parameter_idx on process_event (tenant_id, parameter_id);

alter table process_event enable row level security;
create policy tenant_isolation on process_event for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
