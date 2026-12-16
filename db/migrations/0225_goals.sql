-- 0225 Goals that cascade from company to person (brief 225). Additive only.
--
--  * goal_setting: per company: quarterly or yearly periods, and whether peers see each other's goals (off).
--  * goal_period: a quarter or year. closed_at set = read-only (enforced in store.goals).
--  * goal: a KPI (brief 224) or a project milestone, its owner, baseline, target, date and parent goal. person_id is the
--    accountable person; agreement says whether both sides accepted it.
--  * goal_event: the history of every change. goal_checkin: one note per goal per week or month.
-- owner_id, person_id and the other user ids have no foreign key: an owner is a company, plant, department (brief 223)
-- or person. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table goal_setting (
  tenant_id       uuid primary key references tenant(id) on delete cascade,
  period_kind     text not null default 'quarterly' check (period_kind in ('quarterly', 'yearly')),
  peers_see_goals boolean not null default false,
  updated_at      timestamptz not null default now()
);

create table goal_period (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  name       text not null check (char_length(name) between 1 and 20),
  starts_on  date not null,
  ends_on    date not null,
  closed_at  timestamptz,
  constraint goal_period_window check (ends_on > starts_on),
  unique (tenant_id, name)
);

create table goal (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  kpi_key        text check (char_length(kpi_key) between 1 and 80),
  project_id     uuid references project(id) on delete set null,
  owner_kind     text not null check (owner_kind in ('company', 'plant', 'department', 'team', 'person')),
  owner_id       uuid not null,
  target         double precision not null,
  baseline       double precision not null,
  due            date not null,
  parent_goal_id uuid references goal(id) on delete set null,
  status         text not null check (status in ('on_track', 'at_risk', 'off_track', 'proposed')),
  title          text not null check (char_length(title) between 1 and 200),
  unit           text not null default '' check (char_length(unit) <= 20),
  direction      text not null check (direction in ('up', 'down')),
  period_id      uuid not null references goal_period(id) on delete cascade,
  person_id      uuid not null,
  person_name    text not null check (char_length(person_name) between 1 and 120),
  owner_name     text not null default '' check (char_length(owner_name) <= 120),
  agreement      text not null check (agreement in ('proposed', 'accepted', 'sent_back')),
  awaiting_id    uuid,
  proposed_by    uuid not null,
  cadence        text not null default 'weekly' check (cadence in ('weekly', 'monthly')),
  start_on       date not null,
  projected      double precision,
  has_data       boolean not null default false,
  copied_from    uuid,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index goal_person_idx on goal (tenant_id, person_id);
create index goal_period_idx on goal (tenant_id, period_id);
create index goal_parent_idx on goal (parent_goal_id);
create index goal_project_idx on goal (project_id);
create index goal_period_fk_idx on goal (period_id);

create table goal_event (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  goal_id    uuid not null references goal(id) on delete cascade,
  action     text not null check (action in ('proposed', 'set', 'changed', 'accepted', 'sent_back', 'copied')),
  actor_id   uuid not null,
  actor_name text not null check (char_length(actor_name) between 1 and 120),
  note       text not null default '' check (char_length(note) <= 2000),
  changes    jsonb not null default '{}'::jsonb,
  at         timestamptz not null default now()
);
create index goal_event_idx on goal_event (tenant_id, goal_id, at);
create index goal_event_goal_fk_idx on goal_event (goal_id);

create table goal_checkin (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  goal_id      uuid not null references goal(id) on delete cascade,
  period_start date not null,
  health       text not null check (health in ('on_track', 'at_risk', 'off_track')),
  note         text not null check (char_length(note) between 1 and 2000),
  value        double precision,
  previous     double precision,
  author_id    uuid not null,
  author_name  text not null check (char_length(author_name) between 1 and 120),
  created_at   timestamptz not null default now(),
  unique (goal_id, period_start)
);
create index goal_checkin_idx on goal_checkin (tenant_id, goal_id, period_start desc);

alter table goal_setting enable row level security;
alter table goal_period enable row level security;
alter table goal enable row level security;
alter table goal_event enable row level security;
alter table goal_checkin enable row level security;
create policy tenant_isolation on goal_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on goal_period for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on goal for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on goal_event for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on goal_checkin for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
