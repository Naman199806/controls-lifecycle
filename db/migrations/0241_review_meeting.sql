-- 0241 The weekly review runs the meeting (brief 241). Additive only.
--
--  * review_meeting: one meeting per scope (line, department or plant) per week. The agenda is built from data by fixed
--    rules (rules.review_meeting); attendance and the summary mail are kept here.
--  * review_agenda_item: one row per agenda item. `facts` is what the rule found (with its source link); the owner may
--    reorder, hide or add items. Notes and the time spent are written during the meeting.
--  * review_action: a decision or an action raised in the meeting. An action becomes a ticket (owner and due date required)
--    in one step; next week it opens the agenda and is closed as done, late or dropped, with the reason kept.
--  * notification_event accepts 'review_summary' so the summary goes out through the 204 pipeline.
-- Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS. No model decides anything.
create table review_meeting (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  scope_kind     text not null check (scope_kind in ('line', 'department', 'plant')),
  scope_ref      text not null check (char_length(scope_ref) between 1 and 80),   -- line id, department key or plant id
  scope_name     text not null check (char_length(scope_name) between 1 and 200),
  week_start     date not null check (extract(isodow from week_start) = 1),
  status         text not null default 'planned' check (status in ('planned', 'live', 'closed')),
  attendees      jsonb not null default '[]' check (jsonb_typeof(attendees) = 'array'),
  started_at     timestamptz,
  closed_at      timestamptz,
  summary_sent_at timestamptz,
  created_by     uuid,
  created_by_name text not null default '',
  created_at     timestamptz not null default now(),
  unique (tenant_id, plant_id, scope_kind, scope_ref, week_start)
);
create index review_meeting_scope_idx on review_meeting (tenant_id, scope_kind, scope_ref, week_start desc);

create table review_agenda_item (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  meeting_id     uuid not null references review_meeting(id) on delete cascade,
  position       integer not null check (position >= 0),
  kind           text not null check (kind in ('last_actions', 'kpis', 'losses', 'projects', 'tickets', 'book', 'custom')),
  title          text not null check (char_length(title) between 1 and 200),
  rule           text not null default '' check (char_length(rule) <= 400),     -- the fixed rule that put it here
  facts          jsonb not null default '[]' check (jsonb_typeof(facts) = 'array'),
  planned_seconds integer not null default 120 check (planned_seconds between 0 and 3600),
  spent_seconds  integer not null default 0 check (spent_seconds between 0 and 86400),
  notes          text not null default '' check (char_length(notes) <= 4000),
  hidden         boolean not null default false,
  added_by_owner boolean not null default false
);
create index review_agenda_item_meeting_idx on review_agenda_item (meeting_id, position);

create table review_action (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  meeting_id     uuid not null references review_meeting(id) on delete cascade,
  item_id        uuid references review_agenda_item(id) on delete set null,
  kind           text not null check (kind in ('decision', 'action')),
  text           text not null check (char_length(text) between 1 and 400),
  owner_id       uuid references auth.users(id),
  owner_name     text not null default '',
  due_on         date,
  ticket_id      uuid references ticket(id) on delete set null,
  outcome        text not null default 'open' check (outcome in ('open', 'done', 'late', 'dropped')),
  outcome_reason text not null default '' check (char_length(outcome_reason) <= 400),
  closed_in_meeting_id uuid references review_meeting(id) on delete set null,
  created_at     timestamptz not null default now(),
  constraint review_action_owner check (kind = 'decision' or (owner_name <> '' and owner_id is not null)),
  constraint review_action_dropped_reason check (outcome <> 'dropped' or outcome_reason <> '')
);
create index review_action_meeting_idx on review_action (meeting_id);
create index review_action_open_idx on review_action (tenant_id, outcome) where kind = 'action';

alter table review_meeting enable row level security;
alter table review_agenda_item enable row level security;
alter table review_action enable row level security;
create policy tenant_isolation on review_meeting for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on review_agenda_item for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on review_action for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));

do $$
declare c text;
begin
  select conname into c from pg_constraint
   where conrelid = 'notification_event'::regclass and contype = 'c' and pg_get_constraintdef(oid) like '%event_type%';
  if c is not null then execute format('alter table notification_event drop constraint %I', c); end if;
end $$;
alter table notification_event add constraint notification_event_event_type_check
  check (event_type in ('ticket_assigned', 'ticket_escalated', 'ticket_comment', 'ticket_status', 'signoff_requested',
                        'line_book_changed', 'safety_alert', 'data_quality', 'review_summary'));
