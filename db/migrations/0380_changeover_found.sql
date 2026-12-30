-- 0380 What we found in the values stays (brief 380). Additive only.
--  * changeover_found: a changeover worked out from the product tag, the good counter and the stops, stored once the hour
--    it ended in is finished, with the rule used and the values it came from. The raw values are removed after the
--    company's raw setting (0376); these rows stay. settled_at is when it could no longer change: its end, or the
--    longest a changeover may last after its start when it has none. No foreign key to the connection: a row outlives it.
--  * changeover_found_state: per line, up to where (settled_at) the stored rows are complete (null: not worked out yet),
--    and the changeover stops they were made from, so a reason given later is noticed.
-- People's steps, crew and notes stay in changeover_run (0216), matched when read. Read-only toward the plant.
create table changeover_found (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid not null references line(id) on delete cascade,
  started_at     timestamptz not null,
  ended_at       timestamptz,
  settled_at     timestamptz not null,
  connection_id  uuid not null,
  from_product   text check (from_product is null or char_length(from_product) <= 500),
  to_product     text check (to_product is null or char_length(to_product) <= 500),
  status         text not null check (status in ('done', 'never_reached_rate', 'no_count_data')),
  trigger_kind   text not null check (trigger_kind in ('tag', 'stop', 'tag_and_stop')),
  stop_ids       jsonb not null default '[]'::jsonb check (jsonb_typeof(stop_ids) = 'array'),
  rule           text not null check (char_length(rule) <= 1000),
  came_from      jsonb not null default '[]'::jsonb check (jsonb_typeof(came_from) = 'array'),
  stored_at      timestamptz not null default now(),
  primary key (line_id, started_at)
);
create index changeover_found_settled_idx on changeover_found (tenant_id, line_id, settled_at);

create table changeover_found_state (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  line_id    uuid not null references line(id) on delete cascade,
  upto       timestamptz,
  stops      jsonb not null default '[]'::jsonb check (jsonb_typeof(stops) = 'array'),
  primary key (line_id)
);
create index changeover_found_state_tenant_idx on changeover_found_state (tenant_id);

alter table changeover_found enable row level security;
alter table changeover_found_state enable row level security;
create policy tenant_isolation on changeover_found for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on changeover_found_state for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
