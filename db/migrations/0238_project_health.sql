-- 0238 Projects that report themselves (brief 238). Additive only.
--
--  * project.no_result_reason: a project closes with a measured result, or with the written reason there is none.
--  * project_weekly_update: the Monday draft of a project's status, filled from facts by a fixed template
--    (rules.project_health). A person may edit it; posting it makes a project_status_post. No AI writes it.
-- Health itself is not stored: it is computed from milestones, tickets, KPI values and updates when read.
-- Read-only toward the plant.

alter table project add column no_result_reason text check (char_length(no_result_reason) <= 1000);

create table project_weekly_update (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  project_id   uuid not null references project(id) on delete cascade,
  week_start   date not null,
  health       text not null check (health in ('on_track', 'at_risk', 'off_track')),
  body         text not null check (char_length(body) between 1 and 2000),
  edited       boolean not null default false,
  posted_at    timestamptz,
  posted_by    uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (project_id, week_start)
);
create index project_weekly_update_idx on project_weekly_update (tenant_id, project_id, week_start desc);

alter table project_weekly_update enable row level security;
create policy tenant_isolation on project_weekly_update for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
