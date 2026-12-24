-- 0329 Names we know (brief 329). Additive only.
-- A file may call a line or a machine something else ("LINE3" for "Juice line 3"). A person answers once whether it
-- is the same one, and every later import reads the answer. A "no" is kept too, so it is not asked again.

create table known_name (
  id            uuid primary key,                                  -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  kind          text not null check (kind in ('line', 'machine')),
  line_id       uuid not null references line(id) on delete cascade,       -- the line, or the machine's line
  machine_id    uuid references machine(id) on delete cascade,
  raw_name      text not null check (char_length(btrim(raw_name)) between 1 and 200),
  normalised    text not null check (char_length(normalised) between 1 and 200),
  same          boolean not null,
  confirmed_by  uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  constraint known_name_kind_target check ((kind = 'machine') = (machine_id is not null)),
  constraint known_name_uniq unique nulls not distinct (tenant_id, kind, normalised, line_id, machine_id)
);
create index known_name_line_idx on known_name (line_id);
create index known_name_machine_idx on known_name (machine_id);
create index known_name_confirmed_by_idx on known_name (confirmed_by);

alter table known_name enable row level security;
create policy tenant_isolation on known_name for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
