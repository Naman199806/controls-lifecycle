-- 0074 Tickets (brief 195): one shared record per problem that everyone on the plant can open. Work orders become
-- tickets of kind 'work_order'. Additive only; the CMMS-imported work_order table is untouched (read-only to us).
--
--  * ticket: number per plant (#1042), kind, status, priority, an OWNER (accountable, always present) and any number of
--    assignees (ticket_assignee). Visible to every member of the tenant unless `restricted`: then only the owner,
--    the assignees and tenant admins (a restrictive RLS policy below, so it holds even for a direct query).
--  * ticket_event: the timeline. Comments and events in one append-style table. A comment can be edited (edited_at) and
--    removed by its author: deleted inside 15 minutes, struck through after that (struck_at, text kept). That 15-minute
--    rule is enforced in the store; the table check only keeps struck rows from being un-struck.
--  * ticket_attachment: metadata only. The bytes live in object storage under `storage_key` (per tenant, never a public
--    link); images also keep a phone-size copy (`preview_key`). 25 MB a file (check constraint).
--  * ticket_link, ticket_follower, ticket_notice (in-app; nothing is sent by email or Teams from here).
--  * ticket_counter: the next number per plant, allocated with an upsert so two people never get the same number.
-- Waiting needs a reason, a closed ticket has a closed reason, a duplicate names its original: also as check
-- constraints. Tenant RLS like every tenant table. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table ticket_counter (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  plant_id   uuid not null references plant(id) on delete cascade,
  last_number integer not null default 1000 check (last_number >= 1000),
  primary key (tenant_id, plant_id)
);

create table ticket (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  plant_id         uuid not null references plant(id) on delete cascade,
  number           integer not null check (number >= 1001),
  title            text not null check (char_length(title) between 1 and 200),
  description      text not null default '' check (char_length(description) <= 4000),
  kind             text not null default 'work_order'
                   check (kind in ('work_order', 'quality_hold', 'rework', 'controls_check', 'follow_up', 'improvement')),
  status           text not null default 'new'
                   check (status in ('new', 'todo', 'in_progress', 'waiting', 'done', 'verified')),
  priority         text not null default 'normal' check (priority in ('urgent', 'high', 'normal', 'low')),
  owner_id         uuid not null references auth.users(id),
  owner_name       text not null check (char_length(owner_name) between 1 and 120),
  team             text not null default '' check (char_length(team) <= 80),
  labels           text[] not null default '{}' check (cardinality(labels) <= 12),
  line_id          uuid references line(id) on delete set null,
  machine_id       uuid references machine(id) on delete set null,
  due_on           date,
  restricted       boolean not null default false,
  wait_reason      text check (wait_reason in ('parts', 'vendor', 'approval')),
  close_reason     text check (close_reason in ('fixed', 'not_a_problem', 'duplicate', 'wont_fix')),
  duplicate_of     uuid references ticket(id) on delete set null,
  source           jsonb not null default '{"kind": "manual"}'::jsonb,
  fault_code       text check (char_length(fault_code) <= 80),
  stop_minutes     integer check (stop_minutes >= 0),
  cause            text check (char_length(cause) <= 300),
  cause_source     text check (char_length(cause_source) <= 200),
  parts_note       text not null default '' check (char_length(parts_note) <= 1000),
  project_id       uuid,                      -- brief 201 fills this in and adds the foreign key
  created_by       uuid references auth.users(id) on delete set null,
  created_by_name  text not null check (char_length(created_by_name) between 1 and 120),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  unique (tenant_id, plant_id, number),
  constraint ticket_waiting_has_reason check (status <> 'waiting' or wait_reason is not null),
  constraint ticket_closed_has_reason check (status not in ('done', 'verified') or close_reason is not null),
  constraint ticket_open_has_no_close_reason check (status in ('done', 'verified') or close_reason is null),
  constraint ticket_duplicate_names_original check (close_reason is distinct from 'duplicate' or duplicate_of is not null),
  constraint ticket_not_its_own_duplicate check (duplicate_of is null or duplicate_of <> id)
);
create index ticket_plant_idx on ticket (tenant_id, plant_id, number desc);
create index ticket_machine_idx on ticket (tenant_id, machine_id) where machine_id is not null;
create index ticket_line_idx on ticket (tenant_id, line_id) where line_id is not null;
create index ticket_open_idx on ticket (tenant_id, plant_id, status) where status not in ('done', 'verified');
create index ticket_owner_idx on ticket (tenant_id, owner_id);

create table ticket_assignee (
  ticket_id  uuid not null references ticket(id) on delete cascade,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  user_name  text not null check (char_length(user_name) between 1 and 120),
  primary key (ticket_id, user_id)
);
create index ticket_assignee_user_idx on ticket_assignee (tenant_id, user_id);

create table ticket_event (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  ticket_id       uuid not null references ticket(id) on delete cascade,
  kind            text not null check (kind in ('created', 'comment', 'status', 'assign', 'owner', 'field', 'link', 'attachment', 'system')),
  text            text not null check (char_length(text) between 1 and 300),   -- the line shown: "Status: To do → Done"
  body            text check (char_length(body) <= 4000),                      -- a comment's words, or an event's note
  by_user         uuid references auth.users(id) on delete set null,
  by_name         text not null check (char_length(by_name) between 1 and 120),
  at              timestamptz not null default now(),
  edited_at       timestamptz,
  struck_at       timestamptz,
  attachment_ids  uuid[] not null default '{}',
  constraint ticket_event_comment_has_body check (kind <> 'comment' or body is not null or cardinality(attachment_ids) > 0)
);
create index ticket_event_ticket_idx on ticket_event (tenant_id, ticket_id, at, id);

create table ticket_attachment (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  ticket_id    uuid not null references ticket(id) on delete cascade,
  event_id     uuid references ticket_event(id) on delete set null,
  name         text not null check (char_length(name) between 1 and 200),
  mime         text not null check (char_length(mime) <= 120),
  size_bytes   bigint not null check (size_bytes > 0 and size_bytes <= 26214400),   -- 25 MB
  storage_key  text not null check (char_length(storage_key) <= 400),               -- object storage, per tenant; never a public link
  preview_key  text check (char_length(preview_key) <= 400),                        -- phone-size copy of a picture; the original is kept
  sample       boolean not null default false,
  created_by   uuid references auth.users(id) on delete set null,
  created_by_name text not null check (char_length(created_by_name) between 1 and 120),
  created_at   timestamptz not null default now()
);
create index ticket_attachment_ticket_idx on ticket_attachment (tenant_id, ticket_id, created_at);

create table ticket_link (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  ticket_id  uuid not null references ticket(id) on delete cascade,
  kind       text not null check (kind in ('blocks', 'caused_by', 'duplicate_of', 'related')),
  target     text not null check (target in ('ticket', 'stop', 'alarm', 'work_order', 'plc_change')),
  ref        text not null check (char_length(ref) between 1 and 120),
  label      text not null check (char_length(label) between 1 and 200),
  href       text check (char_length(href) <= 300),
  created_at timestamptz not null default now(),
  unique (ticket_id, kind, ref)
);

create table ticket_follower (
  ticket_id  uuid not null references ticket(id) on delete cascade,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  user_name  text not null check (char_length(user_name) between 1 and 120),
  primary key (ticket_id, user_id)
);
create index ticket_follower_user_idx on ticket_follower (tenant_id, user_id);

create table ticket_notice (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  ticket_id  uuid not null references ticket(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  text       text not null check (char_length(text) between 1 and 300),
  created_at timestamptz not null default now(),
  read_at    timestamptz
);
create index ticket_notice_user_idx on ticket_notice (tenant_id, user_id, created_at desc);

-- ---------------------------------------------------------------------------
-- RLS: every tenant table. A Restricted ticket narrows who can read it: its owner, its assignees, tenant admins.
-- ---------------------------------------------------------------------------
alter table ticket_counter enable row level security;
alter table ticket enable row level security;
alter table ticket_assignee enable row level security;
alter table ticket_event enable row level security;
alter table ticket_attachment enable row level security;
alter table ticket_link enable row level security;
alter table ticket_follower enable row level security;
alter table ticket_notice enable row level security;

create policy tenant_isolation on ticket_counter for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_assignee for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_event for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_attachment for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_link for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_follower for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_notice for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));

-- Can the signed-in user open this ticket? Security definer so the check reads ticket_assignee without recursing into
-- its own policy. Used by every child table, so a Restricted ticket's comments and files are as hidden as the ticket.
create or replace function ticket_visible(p_ticket uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from ticket t
    where t.id = p_ticket
      and t.tenant_id in (select my_tenant_ids())
      and (
        not t.restricted
        or t.owner_id = auth.uid()
        or t.tenant_id in (select my_admin_tenant_ids())
        or exists (select 1 from ticket_assignee a where a.ticket_id = t.id and a.user_id = auth.uid())
      )
  )
$$;

create policy restricted_visibility on ticket as restrictive for select to authenticated using (ticket_visible(id));
create policy restricted_visibility on ticket_assignee as restrictive for select to authenticated using (ticket_visible(ticket_id));
create policy restricted_visibility on ticket_event as restrictive for select to authenticated using (ticket_visible(ticket_id));
create policy restricted_visibility on ticket_attachment as restrictive for select to authenticated using (ticket_visible(ticket_id));
create policy restricted_visibility on ticket_link as restrictive for select to authenticated using (ticket_visible(ticket_id));
create policy restricted_visibility on ticket_follower as restrictive for select to authenticated using (ticket_visible(ticket_id));
