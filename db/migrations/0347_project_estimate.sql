-- 0347 The estimate a project was started from (brief 347). Additive only.
--
--  * project_estimate: the what-if answer a person kept as an improvement project: its range, the readings and days
--    it rests on and the assumed values, copied as they were. Insert-only for the app (no update or delete policy),
--    so a wrong estimate stays visible beside what was measured later. It goes only when its project goes.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

create table project_estimate (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  project_id  uuid not null references project(id) on delete cascade,
  run_id      uuid references sim_run(id) on delete set null,
  estimate    jsonb not null check (jsonb_typeof(estimate) = 'object'),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  primary key (tenant_id, project_id)
);
create index project_estimate_project_idx on project_estimate (project_id);
create index project_estimate_run_idx on project_estimate (run_id);
create index project_estimate_created_by_idx on project_estimate (created_by);

alter table project_estimate enable row level security;
create policy tenant_isolation on project_estimate for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_insert on project_estimate for insert to authenticated
  with check (tenant_id in (select my_tenant_ids())
              -- foreign keys bypass RLS: the project must be this tenant's own
              and exists (select 1 from project p where p.id = project_id and p.tenant_id = project_estimate.tenant_id));
