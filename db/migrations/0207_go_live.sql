-- 0207 First plant live in a day (brief 207): the simulated readiness report ("rehearsal") a plant ran before connecting
-- real equipment. Additive. One row per run, newest wins on the go-live page. Always simulated: the check refuses
-- anything else, so a simulated report can never be shown as validation on the real plant. Read-only toward plant systems.
create table go_live_rehearsal (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  report      jsonb not null,
  simulated   boolean not null default true check (simulated),
  passed      integer not null check (passed >= 0),
  total       integer not null check (total >= 0 and passed <= total),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  constraint go_live_rehearsal_report_object check (jsonb_typeof(report) = 'object')
);
create index go_live_rehearsal_plant_idx on go_live_rehearsal (tenant_id, plant_id, created_at desc);

alter table go_live_rehearsal enable row level security;
create policy tenant_isolation on go_live_rehearsal for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
