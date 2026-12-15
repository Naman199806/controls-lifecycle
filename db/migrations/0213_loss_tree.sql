-- 0213 The plant's loss tree and fault-code map (brief 213). Additive.
--  * loss_tree: one row per plant, the reasons (up to 3 levels, each leaf rolled up to one of the six big losses or planned
--    stops) as stable-id nodes in jsonb. `live_at` set = the plant is live: edits go through a change request.
--  * loss_tree_revision: every published version, so history can always be re-read and a re-roll-up compared.
--  * loss_fault_map: PLC fault code -> leaf reason, per machine or per machine model.
--  * loss_change / loss_change_decision: a change to the tree or the map after go-live; the plant's Production and Quality
--    teams must both approve (same all-teams-required rule as the line book, brief 202), with the before/after numbers
--    of re-rolling history stored on the request.
-- Read-only toward plant systems: these are records people maintain. No LLM decides a roll-up.
create table loss_tree (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  nodes       jsonb not null default '[]'::jsonb,
  version     integer not null default 1 check (version >= 1),
  source      text not null default 'sample' check (source in ('sample', 'csv', 'editor')),
  sample      boolean not null default true,
  live_at     timestamptz,
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now(),
  constraint loss_tree_nodes_array check (jsonb_typeof(nodes) = 'array'),
  constraint loss_tree_plant_uniq unique (tenant_id, plant_id)
);

create table loss_tree_revision (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  version     integer not null check (version >= 1),
  nodes       jsonb not null,
  summary     text not null default '' check (char_length(summary) <= 500),
  by_name     text not null default '' check (char_length(by_name) <= 120),
  change_id   uuid,
  created_at  timestamptz not null default now(),
  constraint loss_tree_revision_uniq unique (tenant_id, plant_id, version)
);

create table loss_fault_map (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  machine_id  uuid references machine(id) on delete cascade,
  model       text check (model is null or char_length(model) between 1 and 120),
  model_label text check (model_label is null or char_length(model_label) between 1 and 120),
  code        text not null check (char_length(code) between 1 and 60),
  code_key    text not null check (char_length(code_key) between 1 and 60),
  reason_id   text not null check (char_length(reason_id) between 1 and 64),
  source      text not null default 'manual' check (source in ('manual', 'csv', 'record')),
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now(),
  constraint loss_fault_map_one_scope check ((machine_id is null) <> (model is null))
);
create unique index loss_fault_map_machine_uidx on loss_fault_map (tenant_id, plant_id, machine_id, code_key) where machine_id is not null;
create unique index loss_fault_map_model_uidx on loss_fault_map (tenant_id, plant_id, model, code_key) where model is not null;
create index loss_fault_map_plant_idx on loss_fault_map (tenant_id, plant_id, code_key);

create table loss_change (
  id                 uuid primary key default gen_random_uuid(),
  tenant_id          uuid not null references tenant(id) on delete cascade,
  plant_id           uuid not null references plant(id) on delete cascade,
  ref                text not null,
  target             text not null check (target in ('tree', 'fault_map')),
  proposed           jsonb not null,
  title              text not null check (char_length(title) between 1 and 200),
  reason             text not null default '' check (char_length(reason) <= 2000),
  status             text not null default 'draft'
                       check (status in ('draft', 'in_review', 'changes_requested', 'approved', 'published', 'rejected', 'withdrawn')),
  required           jsonb not null default '[]'::jsonb,
  round              integer not null default 1,
  preview            jsonb,
  base_version       integer,
  effective_on       date,
  requested_by       uuid references auth.users(id) on delete set null,
  requested_by_name  text not null default '' check (char_length(requested_by_name) <= 120),
  submitted_at       timestamptz,
  decided_at         timestamptz,
  published_at       timestamptz,
  closed_reason      text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  constraint loss_change_ref_uniq unique (tenant_id, ref)
);
create index loss_change_plant_idx on loss_change (tenant_id, plant_id, status, created_at desc);

create table loss_change_decision (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  change_id   uuid not null references loss_change(id) on delete cascade,
  round       integer not null,
  team_id     uuid not null,
  team_name   text not null,
  decision    text not null check (decision in ('approve', 'reject', 'changes')),
  comment     text,
  by_id       uuid references auth.users(id) on delete set null,
  by_name     text not null default '',
  created_at  timestamptz not null default now()
);
create index loss_change_decision_idx on loss_change_decision (change_id, round, created_at);

alter table loss_tree enable row level security;
alter table loss_tree_revision enable row level security;
alter table loss_fault_map enable row level security;
alter table loss_change enable row level security;
alter table loss_change_decision enable row level security;
create policy tenant_isolation on loss_tree for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on loss_tree_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on loss_fault_map for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on loss_change for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on loss_change_decision for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
