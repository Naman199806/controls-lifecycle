-- 0026 Problem-solving reports: 3D / 8D with root cause work, review, approval and versions (brief 89). Additive only.
--
--  * problem_report: one 3D or 8D for one incident (brief 88's incident table). The disciplines (D0-D8 text,
--    team, actions tagged short / long term) and the root cause work (5-Why, fishbone 6M, is / is-not, root
--    causes with evidence) are JSON shaped by rules.problem_solving. Status draft -> in_review -> approved;
--    rules.problem_solving.check_report decides whether a draft may go to review (the API enforces it).
--    machine_id, line_id, fault_code and started_at are copied from the incident when the report is opened,
--    so recurrence and "confirmed knowledge" lookups need no join across briefs. On approval the evidenced
--    root cause, its 6M category and the permanent fixes are copied out for ranking in troubleshooting.
--    draft_meta keeps what the AI drafted (model, label, cited event ids per field, what was dropped).
--  * problem_report_revision: every status change (who, when, from, to, why) with a snapshot of the content;
--    an approval keeps the approved version. Insert-only from the app.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table problem_report (
  id                   uuid primary key,                       -- UUIDv7 from the app
  tenant_id            uuid not null references tenant(id) on delete cascade,
  incident_id          uuid not null,                          -- FK to incident(id) below, once 0025 exists
  machine_id           uuid references machine(id) on delete set null,
  line_id              uuid references line(id) on delete set null,
  fault_code           text check (length(fault_code) <= 100),
  started_at           timestamptz,                            -- the incident's start, for recurrence windows
  kind                 text not null check (kind in ('3d', '8d')),
  status               text not null default 'draft' check (status in ('draft', 'in_review', 'approved')),
  title                text not null check (length(title) between 1 and 300),
  disciplines          jsonb not null default '{}'::jsonb,     -- {D1: rules.problem_solving.Discipline, ...}
  rca                  jsonb not null default '{}'::jsonb,     -- rules.problem_solving.Rca
  draft_meta           jsonb not null default '{}'::jsonb,     -- {model, label, fields: {D1.what: [ids]}, dropped}
  recurrence           jsonb,                                  -- rules.problem_solving.Recurrence at last check
  root_cause           text check (length(root_cause) <= 1000),
  root_cause_category  text check (root_cause_category in
                         ('man', 'machine', 'method', 'material', 'measurement', 'environment')),
  permanent_fixes      jsonb not null default '[]'::jsonb,     -- [str], copied on approval
  version              integer not null default 1 check (version >= 1),
  approved_by          uuid references auth.users(id) on delete set null,
  approved_at          timestamptz,
  created_by           uuid references auth.users(id) on delete set null,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  constraint problem_report_tenant_id_uniq unique (tenant_id, id),
  constraint problem_report_incident_kind_uniq unique (tenant_id, incident_id, kind),
  constraint problem_report_disciplines_object check (jsonb_typeof(disciplines) = 'object'),
  constraint problem_report_rca_object check (jsonb_typeof(rca) = 'object'),
  constraint problem_report_fixes_array check (jsonb_typeof(permanent_fixes) = 'array'),
  constraint problem_report_approved_has_time check (status <> 'approved' or approved_at is not null)
);
create index problem_report_incident_idx on problem_report (tenant_id, incident_id);
create index problem_report_line_idx on problem_report (tenant_id, line_id, id);
create index problem_report_machine_idx on problem_report (machine_id);
create index problem_report_line_fk_idx on problem_report (line_id);
create index problem_report_approved_by_idx on problem_report (approved_by);
create index problem_report_created_by_idx on problem_report (created_by);
create index problem_report_knowledge_idx on problem_report (tenant_id, machine_id, lower(fault_code))
  where status = 'approved';

alter table problem_report enable row level security;
create policy tenant_isolation on problem_report for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- The incident table belongs to brief 88 (0025). Add the FK when it is there; at merge 0025 runs first.
do $$
begin
  if to_regclass('public.incident') is not null then
    alter table problem_report add constraint problem_report_incident_fk
      foreign key (incident_id) references incident (id) on delete cascade;
  end if;
end $$;

create table problem_report_revision (
  id            uuid primary key,                            -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  report_id     uuid not null,
  version       integer not null check (version >= 1),
  from_status   text check (from_status in ('draft', 'in_review', 'approved')),
  to_status     text not null check (to_status in ('draft', 'in_review', 'approved')),
  reason        text check (length(reason) <= 1000),
  snapshot      jsonb,                                       -- {kind, title, disciplines, rca} at this change
  changed_by    uuid references auth.users(id) on delete set null,
  changed_at    timestamptz not null default now(),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's report
  foreign key (tenant_id, report_id) references problem_report (tenant_id, id) on delete cascade
);
create index problem_report_revision_report_idx on problem_report_revision (tenant_id, report_id, id);
create index problem_report_revision_changed_by_idx on problem_report_revision (changed_by);
create unique index problem_report_revision_approved_uniq on problem_report_revision (report_id, version)
  where to_status = 'approved';

alter table problem_report_revision enable row level security;
create policy tenant_isolation on problem_report_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
