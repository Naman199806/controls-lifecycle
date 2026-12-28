-- 0367 The plant PC warns before it fails (brief 367). Additive only.
--
--  * collector_pc: per plant site, the last facts its collector reported about its own PC (free disk, starts, the
--    service's start setting) and the problems the fixed rules found, with whether a notice has gone out. Nothing
--    about people, the network or other programs.
-- Read-only toward plant systems: nothing here is written to a PLC, SCADA, historian or MES. Tenant table, usual RLS.

create table collector_pc (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  site          text not null check (length(site) between 1 and 80),
  reported_at   timestamptz not null,
  facts         jsonb not null default '{}'::jsonb,
  problems      jsonb not null default '{}'::jsonb,      -- kind -> {code, urgent, values, opened_at, told, told_urgent}
  primary key (tenant_id, site)
);

alter table collector_pc enable row level security;
create policy tenant_isolation on collector_pc for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
