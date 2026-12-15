-- 0216 Changeovers (brief 216). Additive only.
--  * changeover_setting: per line, where the product tag and the good counter are and the rates that end a changeover.
--  * changeover_template: standard steps (internal / external, SMED) per product pair; ('', '') is the line's default.
--  * changeover_run: what people add to a changeover (steps, crew, notes, planned minutes). The times of a changeover are
--    worked out from connection_signal and downtime_event when read, never stored.
--  * changeover_tap: append-only step ticks and undos. client_id is made on the phone, so a retry stores once.
--  * changeover_project: which project (brief 201) is the SMED work for a product pair.
-- Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
create table changeover_setting (
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  connection_id       uuid references connection(id) on delete set null,
  product_address     text check (product_address is null or char_length(product_address) between 1 and 500),
  count_address       text check (count_address is null or char_length(count_address) between 1 and 500),
  ideal_rate_per_min  double precision not null check (ideal_rate_per_min > 0),
  target_pct          double precision not null default 90 check (target_pct > 0 and target_pct <= 100),
  sustain_minutes     double precision not null default 5 check (sustain_minutes between 1 and 120),
  ideal_by_product    jsonb not null default '{}'::jsonb check (jsonb_typeof(ideal_by_product) = 'object'),
  updated_by          uuid references auth.users(id) on delete set null,
  updated_at          timestamptz not null default now(),
  primary key (tenant_id, line_id)
);

create table changeover_template (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  from_product     text not null default '' check (char_length(from_product) <= 120),
  to_product       text not null default '' check (char_length(to_product) <= 120),
  planned_minutes  double precision check (planned_minutes is null or planned_minutes > 0),
  steps            jsonb not null default '[]'::jsonb check (jsonb_typeof(steps) = 'array'),
  updated_at       timestamptz not null default now(),
  constraint changeover_template_pair_uniq unique (tenant_id, line_id, from_product, to_product)
);

create table changeover_run (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  from_product     text not null default '' check (char_length(from_product) <= 120),
  to_product       text not null default '' check (char_length(to_product) <= 120),
  started_at       timestamptz not null,
  finished_at      timestamptz,
  planned_minutes  double precision check (planned_minutes is null or planned_minutes > 0),
  steps            jsonb not null default '[]'::jsonb check (jsonb_typeof(steps) = 'array'),
  crew             text not null default '' check (char_length(crew) <= 200),
  notes            text not null default '' check (char_length(notes) <= 2000),
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint changeover_run_tenant_id_uniq unique (tenant_id, id)
);
create index changeover_run_line_idx on changeover_run (tenant_id, line_id, started_at desc);

create table changeover_tap (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  run_id      uuid not null,
  step_id     text not null check (char_length(step_id) between 1 and 80),
  tapped_at   timestamptz not null,
  undo        boolean not null default false,
  client_id   text not null check (char_length(client_id) between 8 and 80),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  constraint changeover_tap_run_fk foreign key (tenant_id, run_id) references changeover_run (tenant_id, id) on delete cascade,
  constraint changeover_tap_client_uniq unique (tenant_id, client_id)
);
create index changeover_tap_run_idx on changeover_tap (tenant_id, run_id, tapped_at);

create table changeover_project (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  project_id    uuid not null references project(id) on delete cascade,
  line_id       uuid not null references line(id) on delete cascade,
  from_product  text not null default '' check (char_length(from_product) <= 120),
  to_product    text not null default '' check (char_length(to_product) <= 120),
  created_at    timestamptz not null default now(),
  primary key (tenant_id, project_id)
);
create index changeover_project_line_idx on changeover_project (tenant_id, line_id);

alter table changeover_setting enable row level security;
alter table changeover_template enable row level security;
alter table changeover_run enable row level security;
alter table changeover_tap enable row level security;
alter table changeover_project enable row level security;
create policy tenant_isolation on changeover_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on changeover_template for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on changeover_run for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on changeover_tap for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on changeover_project for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
