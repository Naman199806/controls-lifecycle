-- 0227 Department front doors (brief 227). Additive only: builds on the tickets of 0074; ticket is not altered.
--
--  * department_work: one row per department request. The ticket is the record (number, owner, status, timeline); this
--    row says which department kind it is, what its form said and when its SLA runs out.
--  * department_decision: answers on an engineering change request (the 202 line book rules decide what they add up to).
--  * stop_cause: append-only. "This stop (or part of it) was caused by quality, controls or process engineering."
--    The newest row per (stop, segment) is in force; a null department clears it. downtime_event is never updated.
-- Tenant RLS like every tenant table. A Restricted ticket's row is as hidden as the ticket.
-- Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.

create table department_work (
  ticket_id         uuid primary key references ticket(id) on delete cascade,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  plant_id          uuid not null references plant(id) on delete cascade,
  kind_key          text not null check (kind_key in ('eng_change', 'standard_work', 'cycle_time_study', 'ci_idea', 'kaizen',
                      'a3', 'npi_issue', 'ppap_item', 'gate_review', 'escalation')),
  department_key    text not null check (department_key in ('process_engineering', 'continuous_improvement', 'npi',
                      'plant_leadership')),
  details           jsonb not null default '{}'::jsonb,
  sla_due_at        timestamptz not null,
  source_ticket_id  uuid references ticket(id) on delete set null,   -- an escalation's original
  project_id        uuid references project(id) on delete set null,  -- an idea turned into a project
  author_id         uuid references auth.users(id) on delete set null,
  author_name       text not null check (char_length(author_name) between 1 and 120),
  created_at        timestamptz not null default now()
);
create index department_work_queue_idx on department_work (tenant_id, plant_id, department_key);
create unique index department_work_one_escalation_uidx on department_work (source_ticket_id)
  where kind_key = 'escalation' and source_ticket_id is not null;
create index department_work_project_idx on department_work (project_id) where project_id is not null;

create table department_decision (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  ticket_id   uuid not null references department_work(ticket_id) on delete cascade,
  team_id     uuid not null references team(id) on delete cascade,
  team_name   text not null check (char_length(team_name) between 1 and 60),
  decision    text not null check (decision in ('approve', 'reject', 'changes')),
  comment     text check (char_length(comment) <= 1000),
  by_id       uuid references auth.users(id) on delete set null,
  by_name     text not null check (char_length(by_name) between 1 and 120),
  created_at  timestamptz not null default clock_timestamp()
);
create index department_decision_ticket_idx on department_decision (tenant_id, ticket_id, created_at);

create table stop_cause (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  stop_id         uuid not null references downtime_event(id) on delete cascade,
  segment         smallint not null default 0 check (segment in (0, 1)),
  department_key  text check (department_key in ('quality', 'controls', 'process_engineering')),
  tagged_by       uuid references auth.users(id) on delete set null,
  tagged_by_name  text not null check (char_length(tagged_by_name) between 1 and 120),
  created_at      timestamptz not null default clock_timestamp()
);
create index stop_cause_stop_idx on stop_cause (tenant_id, stop_id, segment, created_at desc);

alter table department_work enable row level security;
alter table department_decision enable row level security;
alter table stop_cause enable row level security;

create policy tenant_isolation on department_work for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on department_decision for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on stop_cause for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));

create policy restricted_visibility on department_work as restrictive for select to authenticated
  using (ticket_id not in (select my_hidden_ticket_ids()));
create policy restricted_visibility on department_decision as restrictive for select to authenticated
  using (ticket_id not in (select my_hidden_ticket_ids()));
