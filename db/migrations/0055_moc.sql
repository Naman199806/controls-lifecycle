-- 0055 Management of change (brief 125). Additive only.
--
--  * moc_request: one change to a line (PLC edit, parameter change, mechanical change, part substitution,
--    procedure change): why, which machines, risk notes with the PFMEA rows it touches, a rollback plan, and
--    where it stands: draft -> review -> approved | rejected -> implemented -> verified. The routing (who must
--    approve) is the result of rules.moc_routing at submission, kept as JSON so an auditor sees what applied.
--  * moc_approval: every approve / reject / comment with the approver's name and who they covered for.
--    Append-only (no update or delete policy): it is the audit trail (ISO 9001 8.5.6, IATF 16949 8.5.6.1).
--  * moc_link: evidence that the change happened: a detected PLC change (brief 97), a process parameter
--    (brief 77), an engineering project (brief 124, no FK: that table is owned by its own migration) or a
--    released line-main revision (brief 121 / 106). `retroactive` marks evidence dated before the approval.
--  * moc_controls_engineer: the people a PLC change may be routed to (designated by an owner or admin).
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS; a PLC change without an approved
-- MOC is only flagged.

create table moc_request (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  line_id         uuid not null references line(id) on delete cascade,
  ref             text not null check (ref ~ '^MOC-[0-9]{4,}$'),
  machine_ids     uuid[] not null default '{}' check (cardinality(machine_ids) <= 50),
  kind            text not null check (kind in ('plc', 'parameter', 'mechanical', 'part_substitution', 'procedure')),
  title           text not null check (char_length(title) between 1 and 300),
  reason          text not null check (char_length(reason) between 1 and 2000),
  risk_notes      text check (char_length(risk_notes) <= 4000),
  fmea_row_ids    uuid[] not null default '{}' check (cardinality(fmea_row_ids) <= 50),
  rollback_plan   text check (char_length(rollback_plan) <= 4000),
  status          text not null default 'draft'
    check (status in ('draft', 'review', 'approved', 'rejected', 'implemented', 'verified')),
  safety          boolean not null default false,
  safety_matched  text[] not null default '{}',
  routing         jsonb not null default '{}'::jsonb,
  requested_by    uuid references auth.users(id) on delete set null,
  requester_name  text not null check (char_length(requester_name) between 1 and 120),
  submitted_at    timestamptz,
  approved_at     timestamptz,
  rejected_reason text check (char_length(rejected_reason) <= 2000),
  implemented_at  timestamptz,
  verified_at     timestamptz,
  verified_by     uuid references auth.users(id) on delete set null,
  verify_note     text check (char_length(verify_note) <= 2000),
  kpi_check       jsonb,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint moc_request_ref_uniq unique (tenant_id, ref),
  constraint moc_request_routing_object check (jsonb_typeof(routing) = 'object'),
  constraint moc_request_submitted_complete check (
    status = 'draft' or (submitted_at is not null and rollback_plan is not null and cardinality(machine_ids) >= 1)),
  constraint moc_request_approved_dated check (status not in ('approved', 'implemented', 'verified')
                                               or approved_at is not null),
  constraint moc_request_verified_dated check (status <> 'verified' or verified_at is not null)
);
create index moc_request_line_idx on moc_request (tenant_id, line_id, id);
create index moc_request_line_fk_idx on moc_request (line_id);
create index moc_request_status_idx on moc_request (tenant_id, status);
create index moc_request_requested_by_idx on moc_request (requested_by);
create index moc_request_verified_by_idx on moc_request (verified_by);
create index moc_request_machines_idx on moc_request using gin (machine_ids);

alter table moc_request enable row level security;
create policy tenant_isolation on moc_request for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table moc_approval (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  moc_id        uuid not null references moc_request(id) on delete cascade,
  approver_id   uuid references auth.users(id) on delete set null,
  approver_name text not null check (char_length(approver_name) between 1 and 120),
  decision      text not null check (decision in ('approve', 'reject', 'comment')),
  comment       text check (char_length(comment) <= 2000),
  covering_for  text check (char_length(covering_for) <= 120),
  created_at    timestamptz not null default now(),
  constraint moc_approval_reject_says_why check (decision <> 'reject' or comment is not null)
);
create index moc_approval_moc_idx on moc_approval (tenant_id, moc_id, created_at);
create index moc_approval_moc_fk_idx on moc_approval (moc_id);
create index moc_approval_approver_idx on moc_approval (approver_id);

alter table moc_approval enable row level security;
create policy tenant_read on moc_approval for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_insert on moc_approval for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and approver_id = auth.uid());

create table moc_link (
  id                  uuid primary key,
  tenant_id           uuid not null references tenant(id) on delete cascade,
  moc_id              uuid not null references moc_request(id) on delete cascade,
  plc_change_id       uuid references plc_change(id) on delete cascade,
  parameter_id        uuid references process_parameter(id) on delete cascade,
  project_id          uuid,
  library_revision_id uuid references library_revision(id) on delete cascade,
  retroactive         boolean not null default false,
  note                text check (char_length(note) <= 1000),
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  constraint moc_link_one_target check (
    (plc_change_id is not null)::int + (parameter_id is not null)::int + (project_id is not null)::int
    + (library_revision_id is not null)::int = 1)
);
create unique index moc_link_plc_uidx on moc_link (moc_id, plc_change_id) where plc_change_id is not null;
create unique index moc_link_param_uidx on moc_link (moc_id, parameter_id) where parameter_id is not null;
create unique index moc_link_project_uidx on moc_link (moc_id, project_id) where project_id is not null;
create unique index moc_link_revision_uidx on moc_link (moc_id, library_revision_id)
  where library_revision_id is not null;
create index moc_link_moc_idx on moc_link (tenant_id, moc_id);
create index moc_link_plc_idx on moc_link (plc_change_id);
create index moc_link_param_idx on moc_link (parameter_id);
create index moc_link_revision_idx on moc_link (library_revision_id);
create index moc_link_created_by_idx on moc_link (created_by);

alter table moc_link enable row level security;
create policy tenant_isolation on moc_link for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table moc_controls_engineer (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  user_id       uuid not null references auth.users(id) on delete cascade,
  display_name  text not null check (char_length(display_name) between 1 and 120),
  away_from     date,
  away_until    date,
  created_at    timestamptz not null default now(),
  primary key (tenant_id, user_id),
  constraint moc_engineer_away_order check (away_from is null or away_until is null or away_until >= away_from)
);
create index moc_controls_engineer_user_idx on moc_controls_engineer (user_id);

alter table moc_controls_engineer enable row level security;
create policy tenant_read on moc_controls_engineer for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on moc_controls_engineer for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
