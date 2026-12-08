-- 0029 PM optimiser and PFMEA (brief 94). Additive only.
--
--  * pm_task: one preventive maintenance task of one machine (its line copied for line-scoped lists): title,
--    kind (rules.reliability.TASK_KINDS), interval in calendar days and/or operating hours, the failure mode
--    and fault codes it guards against (none = the whole machine). source says where it came from: the CMMS
--    sync (derived from preventive work orders), a CSV, the AI reading a manual (status 'suggested' until a
--    person accepts it; citation keeps the document, page, line and exact quote) or a person.
--  * pm_recommendation: keep | extend | shorten | add | remove for a task (or a new task, pm_task_id null),
--    with the evidence, assumptions and the rule (rules.reliability) that produced it. Never applied
--    automatically: a person accepts or rejects; accepted ones are exported as a CSV for the CMMS
--    (exported_at). A new analysis supersedes the open ones of the same machine.
--  * pfmea_item: one PFMEA row of a line (AIAG-VDA: severity, occurrence, detection, action priority, RPN)
--    with its basis (occurrence from real failures, detection from controls), linked to the incidents and the
--    approved problem report (brief 89) it came from. Status proposed -> draft -> approved; an edit of an
--    approved row reopens it as the next version.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table pm_task (
  id               uuid primary key,                          -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  line_id          uuid references line(id) on delete set null,
  title            text not null check (char_length(title) between 1 and 300),
  kind             text not null default 'other' check (kind in ('inspection', 'lubrication', 'cleaning',
                     'adjustment', 'calibration', 'condition_check', 'replacement', 'overhaul', 'other')),
  interval_days    integer check (interval_days between 1 and 3650),
  interval_hours   integer check (interval_hours between 1 and 200000),   -- operating hours, from a manual
  failure_mode     text check (char_length(failure_mode) <= 300),
  fault_codes      jsonb not null default '[]'::jsonb,                  -- ["E-101"]; [] = whole machine
  source           text not null check (source = any (array['cmms', 'csv', 'manual_ai', 'person'])),
  external_id      text check (char_length(external_id) <= 200),       -- CMMS PM / job plan id
  status           text not null default 'active' check (status in ('active', 'suggested', 'rejected', 'retired')),
  citation         jsonb,                                               -- {document_id, page, line, quote}
  last_done_at     timestamptz,
  review_reason    text check (char_length(review_reason) <= 1000),
  reviewed_by      uuid references auth.users(id) on delete set null,
  reviewed_at      timestamptz,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint pm_task_tenant_id_uniq unique (tenant_id, id),
  constraint pm_task_codes_array check (jsonb_typeof(fault_codes) = 'array'),
  constraint pm_task_ai_cited check (source <> 'manual_ai' or citation is not null)
);
create unique index pm_task_external_uidx on pm_task (tenant_id, machine_id, source, external_id)
  where external_id is not null;
create index pm_task_line_idx on pm_task (tenant_id, line_id, id);
create index pm_task_machine_idx on pm_task (tenant_id, machine_id, id);
create index pm_task_machine_fk_idx on pm_task (machine_id);
create index pm_task_line_fk_idx on pm_task (line_id);
create index pm_task_reviewed_by_idx on pm_task (reviewed_by);
create index pm_task_created_by_idx on pm_task (created_by);

alter table pm_task enable row level security;
create policy tenant_isolation on pm_task for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table pm_recommendation (
  id                      uuid primary key,                   -- UUIDv7 from the app
  tenant_id               uuid not null references tenant(id) on delete cascade,
  machine_id              uuid not null references machine(id) on delete cascade,
  line_id                 uuid references line(id) on delete set null,
  pm_task_id              uuid,                               -- null for "add"
  title                   text not null check (char_length(title) between 1 and 300),
  fault_code              text check (char_length(fault_code) <= 100),
  action                  text not null check (action in ('keep', 'extend', 'shorten', 'add', 'remove')),
  current_interval_days   integer check (current_interval_days between 1 and 3650),
  proposed_interval_days  integer check (proposed_interval_days between 1 and 3650),
  data_status             text not null check (data_status in ('ok', 'not_enough_data')),
  rule_id                 text not null check (rule_id ~ '^PM-R[0-9]+$'),
  policy_version          text not null,
  detail                  jsonb not null default '{}'::jsonb,   -- rules.reliability.Recommendation (evidence, ...)
  window_start            timestamptz not null,
  window_end              timestamptz not null,
  status                  text not null default 'proposed'
                            check (status in ('proposed', 'accepted', 'rejected', 'superseded')),
  decision_reason         text check (char_length(decision_reason) <= 1000),
  decided_by              uuid references auth.users(id) on delete set null,
  decided_at              timestamptz,
  exported_at             timestamptz,
  created_by              uuid references auth.users(id) on delete set null,
  created_at              timestamptz not null default now(),
  constraint pm_recommendation_detail_object check (jsonb_typeof(detail) = 'object'),
  constraint pm_recommendation_window check (window_start < window_end),
  constraint pm_recommendation_decided check (status not in ('accepted', 'rejected') or decided_at is not null),
  constraint pm_recommendation_add_has_no_task check (action <> 'add' or pm_task_id is null),
  -- FK checks bypass RLS: pairing tenant_id with the task stops a row pointing at another tenant's task
  foreign key (tenant_id, pm_task_id) references pm_task (tenant_id, id) on delete cascade
);
create index pm_recommendation_line_idx on pm_recommendation (tenant_id, line_id, id);
create index pm_recommendation_machine_idx on pm_recommendation (tenant_id, machine_id, status, id);
create index pm_recommendation_machine_fk_idx on pm_recommendation (machine_id);
create index pm_recommendation_line_fk_idx on pm_recommendation (line_id);
create index pm_recommendation_task_idx on pm_recommendation (tenant_id, pm_task_id);
create index pm_recommendation_decided_by_idx on pm_recommendation (decided_by);
create index pm_recommendation_created_by_idx on pm_recommendation (created_by);
create index pm_recommendation_export_idx on pm_recommendation (tenant_id, line_id)
  where status = 'accepted' and exported_at is null;

alter table pm_recommendation enable row level security;
create policy tenant_isolation on pm_recommendation for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table pfmea_item (
  id                  uuid primary key,                       -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  machine_id          uuid references machine(id) on delete set null,
  fault_code          text check (char_length(fault_code) <= 100),
  content             jsonb not null,                         -- rules.pfmea.PfmeaRow
  basis               jsonb,                                  -- rules.pfmea.RowBasis when proposed from data
  severity            smallint check (severity between 1 and 10),
  occurrence          smallint check (occurrence between 1 and 10),
  detection           smallint check (detection between 1 and 10),
  rpn                 smallint check (rpn between 1 and 1000),
  action_priority     text check (action_priority in ('H', 'M', 'L')),
  incident_id         uuid,                                   -- the newest incident of this failure mode
  problem_report_id   uuid,                                   -- the approved 3D / 8D its cause came from
  incident_ids        jsonb not null default '[]'::jsonb,     -- every incident behind the row
  origin              text not null check (origin in ('data', 'person')),
  status              text not null default 'proposed' check (status in ('proposed', 'draft', 'approved')),
  version             integer not null default 1 check (version >= 1),
  approved_by         uuid references auth.users(id) on delete set null,
  approved_at         timestamptz,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint pfmea_item_tenant_id_uniq unique (tenant_id, id),
  constraint pfmea_item_content_object check (jsonb_typeof(content) = 'object'),
  constraint pfmea_item_incidents_array check (jsonb_typeof(incident_ids) = 'array'),
  constraint pfmea_item_approved_has_time check (status <> 'approved' or approved_at is not null),
  constraint pfmea_item_incident_fk foreign key (tenant_id, incident_id)
    references incident (tenant_id, id) on delete set null (incident_id),
  constraint pfmea_item_report_fk foreign key (tenant_id, problem_report_id)
    references problem_report (tenant_id, id) on delete set null (problem_report_id)
);
create index pfmea_item_line_idx on pfmea_item (tenant_id, line_id, id);
create index pfmea_item_line_fk_idx on pfmea_item (line_id);
create index pfmea_item_machine_idx on pfmea_item (machine_id);
create index pfmea_item_incident_idx on pfmea_item (tenant_id, incident_id);
create index pfmea_item_report_idx on pfmea_item (tenant_id, problem_report_id);
create index pfmea_item_approved_by_idx on pfmea_item (approved_by);
create index pfmea_item_created_by_idx on pfmea_item (created_by);
create unique index pfmea_item_open_mode_uidx on pfmea_item (tenant_id, line_id, machine_id, lower(fault_code))
  where origin = 'data' and fault_code is not null and status <> 'approved';

alter table pfmea_item enable row level security;
create policy tenant_isolation on pfmea_item for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
