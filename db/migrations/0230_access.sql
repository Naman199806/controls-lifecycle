-- 0230 Access by role and department (brief 230). Additive only.
--
--  * access_grant: a plant admin WIDENS one page for one department (and level). The fixed matrix is in rules.access;
--    there is no row that takes access away, and which pages may be widened is checked there before a row is written.
-- Every change also writes an audit_log row. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table access_grant (
  tenant_id       uuid not null references tenant(id) on delete cascade,
  page_key        text not null check (char_length(page_key) between 1 and 40),
  department_key  text not null check (department_key in ('plant_leadership', 'production', 'maintenance', 'quality',
                  'controls', 'process_engineering', 'continuous_improvement', 'npi')),
  level           text not null default '*' check (level in ('*', 'individual', 'lead', 'manager', 'director')),
  access          text not null check (access in ('read-only', 'open')),
  created_by      uuid,
  created_at      timestamptz not null default now(),
  primary key (tenant_id, page_key, department_key, level)
);

alter table access_grant enable row level security;

create policy tenant_read on access_grant for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on access_grant for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
