-- 0223 The org chart (brief 223). Additive only.
--
--  * org_department: the eight departments of docs/departments.md. Company rows have fixed ids and are written on the
--    first change; a plant can have its own version of one. They can be renamed or hidden, never added to.
--  * org_person: who is in the chart. id is the user id; for someone added by email who has not signed in yet it is a
--    temporary id that becomes their user id (cascading) when they do.
--  * org_position: a seat (title, department, plant, level) that reports to another seat. A person holds one.
--  * org_dotted_line, org_ownership: work outside the chain, and the places and things a seat owns.
--  * org_position_history: what each person held, and under whom, from when to when.
-- Every member of the tenant may read; only owners and admins write. Who may SEE whom is decided on the server
-- (store.org.OrgSnapshot). Read-only toward PLCs, MES and CMMS.

create table org_department (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  key        text not null check (key in ('plant_leadership', 'production', 'maintenance', 'quality', 'controls',
                                          'process_engineering', 'continuous_improvement', 'npi')),
  name       text not null check (char_length(name) between 1 and 80),
  scope      text not null check (scope in ('company', 'plant')),
  plant_id   uuid references plant(id) on delete cascade,
  hidden     boolean not null default false,
  check ((scope = 'company') = (plant_id is null))
);
create unique index org_department_uidx on org_department (tenant_id, key, coalesce(plant_id, '00000000-0000-0000-0000-000000000000'));
create index org_department_plant_idx on org_department (plant_id) where plant_id is not null;

create table org_person (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  id         uuid not null,
  email      text check (char_length(email) between 3 and 320),
  name       text check (char_length(name) between 1 and 120),
  joined     boolean not null default false,
  primary key (tenant_id, id)
);
create unique index org_person_email_uidx on org_person (tenant_id, lower(email)) where email is not null;

create table org_position (
  id                      uuid primary key,
  tenant_id               uuid not null references tenant(id) on delete cascade,
  person_id               uuid,
  title                   text not null check (char_length(title) between 1 and 120),
  department_id           uuid references org_department(id) on delete set null,
  plant_id                uuid references plant(id) on delete set null,
  level                   text not null check (level in ('director', 'manager', 'lead', 'individual')),
  reports_to_position_id  uuid references org_position(id) on delete set null,
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now(),
  foreign key (tenant_id, person_id) references org_person (tenant_id, id) on update cascade,
  check (reports_to_position_id is distinct from id)
);
create unique index org_position_person_uidx on org_position (tenant_id, person_id) where person_id is not null;
create index org_position_tenant_idx on org_position (tenant_id, created_at);
create index org_position_reports_idx on org_position (reports_to_position_id);
create index org_position_department_idx on org_position (department_id);
create index org_position_plant_idx on org_position (plant_id);

create table org_dotted_line (
  position_id  uuid not null references org_position(id) on delete cascade,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  target_kind  text not null check (target_kind in ('line', 'project', 'area')),
  target_id    text not null check (char_length(target_id) between 1 and 120),
  primary key (position_id, target_kind, target_id)
);
create index org_dotted_line_tenant_idx on org_dotted_line (tenant_id);

create table org_ownership (
  position_id  uuid not null references org_position(id) on delete cascade,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  kind         text not null check (kind in ('line', 'machine', 'area', 'process', 'launch', 'department', 'team')),
  target_id    text not null check (char_length(target_id) between 1 and 120),
  primary key (position_id, kind, target_id)
);
create index org_ownership_tenant_idx on org_ownership (tenant_id, kind, target_id);

create table org_position_history (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  person_id          uuid not null,
  position_id        uuid not null,
  title              text not null,
  department_id      uuid,
  plant_id           uuid,
  level              text not null,
  manager_person_id  uuid,
  started_at         timestamptz not null,
  ended_at           timestamptz,
  foreign key (tenant_id, person_id) references org_person (tenant_id, id) on update cascade
);
create index org_history_person_idx on org_position_history (tenant_id, person_id, started_at desc);

do $$
declare t text;
begin
  foreach t in array array['org_department', 'org_person', 'org_position', 'org_dotted_line', 'org_ownership',
                           'org_position_history']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy tenant_read on %I for select to authenticated '
                   'using (tenant_id in (select my_tenant_ids()))', t);
    execute format('create policy admin_write on %I for all to authenticated '
                   'using (tenant_id in (select my_admin_tenant_ids())) '
                   'with check (tenant_id in (select my_admin_tenant_ids()))', t);
  end loop;
end $$;
