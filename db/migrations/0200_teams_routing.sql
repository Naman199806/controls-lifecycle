-- 0200 Teams, routing and access (brief 200). Additive only: builds on the tickets of 0074 (one ticket model).
--
--  * team: per plant (Maintenance, Controls, Quality, Rework, Production, Engineering by default; an admin renames,
--    adds or removes). team_member: a person can be on several teams (role decides what you see, team decides what
--    lands on you).
--  * routing_rule: fixed, visible, ordered rules an admin edits: kind and/or fault code patterns -> team. The first
--    match wins. No AI decides routing.
--  * machine_owner: inside a team, who owns a machine on a shift (shift_id '*' = every shift), and the backup.
--  * routing_setting: per plant: the escalation window (default 30 minutes), channel switches (email, SMS, chat:
--    preview only until a channel is configured), the plant's shifts, people who are off today.
--  * ticket gains team_id and routing (why it landed there, who accepted it, escalations). ticket_signoff: a hand-off
--    that must be released before the ticket can close (a quality hold needs Quality to release it).
--  * access_link: a per-plant shift board token (revocable) and guest links (one ticket, read and comment, expires in
--    at most 14 days). Only a SHA-256 of the token is stored; the plaintext is shown once.
-- Tenant RLS on every table like all tenant tables. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table team (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  plant_id   uuid not null references plant(id) on delete cascade,
  name       text not null check (char_length(name) between 1 and 60),
  lead_id    uuid references auth.users(id) on delete set null,
  position   integer not null default 0,
  created_at timestamptz not null default now()
);
create unique index team_name_uidx on team (tenant_id, plant_id, lower(name));
create index team_plant_idx on team (tenant_id, plant_id, position);

create table team_member (
  team_id    uuid not null references team(id) on delete cascade,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  user_name  text not null check (char_length(user_name) between 1 and 120),
  primary key (team_id, user_id)
);
create index team_member_user_idx on team_member (tenant_id, user_id);

create table routing_rule (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  plant_id        uuid not null references plant(id) on delete cascade,
  position        integer not null,
  label           text not null check (char_length(label) between 1 and 80),
  kinds           text[] not null default '{}'
                  check (kinds <@ array['work_order', 'quality_hold', 'rework', 'controls_check', 'follow_up', 'improvement']),
  fault_patterns  text[] not null default '{}' check (cardinality(fault_patterns) <= 20),
  team_id         uuid not null references team(id) on delete restrict,
  source          text not null default 'Added by an admin' check (char_length(source) <= 200),
  constraint routing_rule_has_a_match check (cardinality(kinds) > 0 or cardinality(fault_patterns) > 0)
);
create index routing_rule_plant_idx on routing_rule (tenant_id, plant_id, position);

create table machine_owner (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  plant_id     uuid not null references plant(id) on delete cascade,
  machine_id   uuid not null references machine(id) on delete cascade,
  team_id      uuid not null references team(id) on delete cascade,
  shift_id     text not null default '*' check (char_length(shift_id) between 1 and 40),
  owner_id     uuid references auth.users(id) on delete set null,
  owner_name   text check (char_length(owner_name) <= 120),
  backup_id    uuid references auth.users(id) on delete set null,
  backup_name  text check (char_length(backup_name) <= 120),
  unique (machine_id, team_id, shift_id)
);
create index machine_owner_plant_idx on machine_owner (tenant_id, plant_id);

create table routing_setting (
  tenant_id           uuid not null references tenant(id) on delete cascade,
  plant_id            uuid not null references plant(id) on delete cascade,
  escalation_minutes  integer not null default 30 check (escalation_minutes between 5 and 480),
  channels            jsonb not null default '{"email": false, "sms": false, "chat": false}'::jsonb,
  shifts              jsonb not null default '[{"id": "day", "label": "day shift", "start": "06:00", "end": "14:00"}, {"id": "evening", "label": "evening shift", "start": "14:00", "end": "22:00"}, {"id": "night", "label": "night shift", "start": "22:00", "end": "06:00"}]'::jsonb,
  unavailable         uuid[] not null default '{}',
  updated_at          timestamptz not null default now(),
  primary key (tenant_id, plant_id)
);

alter table ticket add column team_id uuid references team(id) on delete set null;
alter table ticket add column routing jsonb;
create index ticket_team_idx on ticket (tenant_id, team_id) where team_id is not null;

create table ticket_signoff (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  ticket_id         uuid not null references ticket(id) on delete cascade,
  team_id           uuid not null references team(id) on delete cascade,
  label             text not null check (char_length(label) between 1 and 200),
  requested_by      uuid references auth.users(id) on delete set null,
  requested_by_name text not null check (char_length(requested_by_name) between 1 and 120),
  requested_at      timestamptz not null default now(),
  done_by           uuid references auth.users(id) on delete set null,
  done_by_name      text check (char_length(done_by_name) <= 120),
  done_at           timestamptz,
  constraint ticket_signoff_done_has_who check (done_at is null or done_by_name is not null)
);
create index ticket_signoff_ticket_idx on ticket_signoff (tenant_id, ticket_id);
create index ticket_signoff_open_idx on ticket_signoff (tenant_id, team_id) where done_at is null;

create table access_link (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  kind        text not null check (kind in ('board', 'guest')),
  ticket_id   uuid references ticket(id) on delete cascade,
  label       text not null check (char_length(label) between 1 and 60),
  token_hash  text not null unique check (char_length(token_hash) = 64),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz,
  revoked_at  timestamptz,
  constraint access_link_guest_is_one_ticket check (kind <> 'guest' or (ticket_id is not null and expires_at is not null)),
  constraint access_link_board_has_no_ticket check (kind <> 'board' or ticket_id is null),
  constraint access_link_guest_lasts_14_days check (kind <> 'guest' or expires_at <= created_at + interval '14 days')
);
create index access_link_plant_idx on access_link (tenant_id, plant_id, kind);
create index access_link_ticket_idx on access_link (tenant_id, ticket_id) where ticket_id is not null;

alter table team enable row level security;
alter table team_member enable row level security;
alter table routing_rule enable row level security;
alter table machine_owner enable row level security;
alter table routing_setting enable row level security;
alter table ticket_signoff enable row level security;
alter table access_link enable row level security;

create policy tenant_isolation on team for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on team_member for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on routing_rule for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on machine_owner for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on routing_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on ticket_signoff for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
-- Links are managed by admins only; the public board and guest pages read them as the service role.
create policy admin_only on access_link for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));

-- Quality and Controls are roles of their own (brief 200): widen the persona check from 0037.
alter table member_profile drop constraint if exists member_profile_persona_check;
alter table member_profile add constraint member_profile_persona_check
  check (persona in ('engineer', 'manager', 'maintenance', 'quality', 'controls'));
