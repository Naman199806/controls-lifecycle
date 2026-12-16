-- 0229 Contribution record and one-pagers (brief 229). Additive only.
--
--  * contribution_setting: the company switch. No row means off: a buyer's HR and legal review it first.
--  * contribution_note: the person's own note and their manager's note, per period. Nothing else is stored about a
--    person: the record is read from the tickets, projects, goals and skills it links to. No score column exists.
-- Who may read whose record is decided by the API (the org's can_see). Views and exports go to audit_log.
-- Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table contribution_setting (
  tenant_id   uuid primary key references tenant(id) on delete cascade,
  mode        text not null default 'off' check (mode in ('off', 'direct_reports', 'chain')),
  updated_by  uuid,
  updated_at  timestamptz not null default now()
);

create table contribution_note (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  person_id    uuid not null,
  period       text not null check (period ~ '^20[0-9]{2}(-Q[1-4])?$'),
  side         text not null check (side in ('person', 'manager')),
  note         text not null check (char_length(note) <= 2000),
  author_id    uuid not null,
  author_name  text not null check (char_length(author_name) between 1 and 120),
  updated_at   timestamptz not null default now(),
  primary key (tenant_id, person_id, period, side)
);

create index audit_log_contribution_idx on audit_log (tenant_id, target_id, at desc)
  where target_table = 'contribution_person';

alter table contribution_setting enable row level security;
alter table contribution_note enable row level security;

create policy contribution_setting_read on contribution_setting for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy contribution_setting_write on contribution_setting for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
create policy tenant_isolation on contribution_note for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
