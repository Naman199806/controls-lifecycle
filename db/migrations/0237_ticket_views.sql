-- 0237 Tickets you can run a shift on (brief 237). Additive only; ticket and its children are not altered.
--
--  * ticket_view: a saved view (filters, sort, columns), personal or a team's. Anyone in the tenant who has its link may
--    read it: a view only narrows the tickets the reader may already open (ticket RLS), it grants nothing.
--  * ticket_batch: one bulk change and what each ticket looked like before and after, so one undo can put it back.
--    Only the person who made it reads or undoes it.
--  * ticket_mention: who an @mention in a comment named. One row per comment and person, so it notifies at most once.
-- Tenant RLS on every table. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table ticket_view (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  name        text not null check (char_length(name) between 1 and 60),
  scope       text not null check (scope in ('personal', 'team')),
  team_id     uuid references team(id) on delete cascade,   -- a team view for one team; null: everyone in the plant
  owner_id    uuid not null references auth.users(id) on delete cascade,
  config      jsonb not null default '{}'::jsonb check (char_length(config::text) <= 4000),
  created_at  timestamptz not null default now()
);
create index ticket_view_plant_idx on ticket_view (tenant_id, plant_id);

create table ticket_batch (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  action      text not null check (action in ('assign', 'label', 'due', 'project', 'status')),
  items       jsonb not null,           -- [{ticket_id, before, after}]
  created_at  timestamptz not null default now(),
  undone_at   timestamptz
);
create index ticket_batch_user_idx on ticket_batch (tenant_id, user_id, created_at desc);

create table ticket_mention (
  comment_id  uuid not null references ticket_event(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  ticket_id   uuid not null references ticket(id) on delete cascade,
  by_name     text not null check (char_length(by_name) between 1 and 120),
  created_at  timestamptz not null default now(),
  primary key (comment_id, user_id)
);
create index ticket_mention_user_idx on ticket_mention (tenant_id, user_id, created_at desc);

alter table ticket_view enable row level security;
alter table ticket_batch enable row level security;
alter table ticket_mention enable row level security;

create policy tenant_read on ticket_view for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy own_insert on ticket_view for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid());
create policy own_delete on ticket_view for delete to authenticated
  using (tenant_id in (select my_tenant_ids()) and (owner_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())));

create policy own_row on ticket_batch for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create policy tenant_isolation on ticket_mention for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy restricted_visibility on ticket_mention as restrictive for select to authenticated
  using (ticket_visible(ticket_id));
