-- 0054 Engineering projects: short and long-term line projects, KPI result proven from data (brief 124).
-- Additive only.
--
--  * project: one piece of work on one line (a fixture change this week, a retrofit next year): kind, owner,
--    sponsor, status, dates, budget vs actual cost, the target KPI with its baseline and target value, the machines
--    it touches. When a project is marked done, rules.project_impact compares that KPI before and after from the
--    line's MES data; the result and its data window are kept on the row (result, result_version).
--  * project_link: points at an existing improvement proposal (brief 78), roadmap scenario (brief 99) or workspace
--    item (brief 121). A reference only, never a copy. The target is checked by the app (same tenant, visible).
--  * project_milestone: the timeline: dated steps with a done date.
--  * project_update: notes, status changes, the result check, and summaries a person saved (ai_drafted keeps who
--    wrote it: an AI draft is never saved without a person).
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table project (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  title            text not null check (char_length(title) between 1 and 200),
  description      text not null default '' check (char_length(description) <= 4000),
  kind             text not null check (kind in ('quick_fix', 'improvement', 'retrofit', 'capex', 'npi')),
  owner_name       text not null check (char_length(owner_name) between 1 and 120),
  owner_id         uuid references auth.users(id) on delete set null,
  sponsor          text check (sponsor is null or char_length(sponsor) between 1 and 120),
  status           text not null default 'idea' check (status in ('idea', 'planned', 'in_progress', 'done', 'dropped')),
  start_date       date,
  due_date         date,
  budget           numeric(14, 2) check (budget is null or budget >= 0),
  actual_cost      numeric(14, 2) check (actual_cost is null or actual_cost >= 0),
  kpi              text not null default 'oee' check (kpi in ('oee', 'availability', 'performance', 'quality')),
  kpi_baseline     numeric(8, 3) check (kpi_baseline is null or kpi_baseline between 0 and 200),   -- percent
  kpi_target       numeric(8, 3) check (kpi_target is null or kpi_target between 0 and 200),
  machine_ids      uuid[] not null default '{}' check (cardinality(machine_ids) <= 50),
  completed_on     date,
  result           jsonb,                       -- rules.project_impact output, set when marked done
  result_version   text,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint project_dates_order check (start_date is null or due_date is null or due_date >= start_date),
  constraint project_done_has_date check (status <> 'done' or completed_on is not null)
);
create index project_tenant_line_idx on project (tenant_id, line_id, id);
create index project_line_idx on project (line_id);
create index project_status_idx on project (tenant_id, status);

alter table project enable row level security;
create policy tenant_isolation on project for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table project_link (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  project_id   uuid not null references project(id) on delete cascade,
  kind         text not null check (kind in ('improvement_proposal', 'roadmap_scenario', 'workspace_item')),
  ref_id       uuid not null,
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  constraint project_link_once unique (project_id, kind, ref_id)
);
create index project_link_project_idx on project_link (tenant_id, project_id);

alter table project_link enable row level security;
create policy tenant_isolation on project_link for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table project_milestone (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  project_id   uuid not null references project(id) on delete cascade,
  title        text not null check (char_length(title) between 1 and 200),
  due_date     date not null,
  done_on      date,
  position     integer not null default 0,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index project_milestone_project_idx on project_milestone (tenant_id, project_id, due_date);

alter table project_milestone enable row level security;
create policy tenant_isolation on project_milestone for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table project_update (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  project_id   uuid not null references project(id) on delete cascade,
  kind         text not null check (kind in ('note', 'status', 'result', 'summary', 'next_steps')),
  body         text not null check (char_length(body) between 1 and 4000),
  ai_drafted   boolean not null default false,
  ai_model     text,
  author_id    uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now()
);
create index project_update_project_idx on project_update (tenant_id, project_id, created_at desc);

alter table project_update enable row level security;
create policy tenant_isolation on project_update for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
