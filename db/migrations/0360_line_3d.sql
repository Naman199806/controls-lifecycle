-- 0360 The line in 3D (brief 342): saved views and where a person put a part on a machine. Additive only.
--
--  * line_view: a camera over a line, saved by a person for themselves ('mine') or named for the line ('line').
--  * machine_part_place: a part shown at a point of a machine because a person tapped it there, with who and when.
--    x, y, z are shares of the machine's own box, so the place stays on the machine when the drawing moves it.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

create table line_view (
  id               uuid primary key default gen_random_uuid(),
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  user_id          uuid references auth.users(id) on delete cascade,
  scope            text not null check (scope in ('mine', 'line')),
  name             text not null check (char_length(name) between 1 and 60),
  view             text not null check (view in ('orbit', 'top', 'walk')),
  position         double precision[] not null check (array_length(position, 1) = 3),
  target           double precision[] not null check (array_length(target, 1) = 3),
  created_by_name  text not null default '' check (char_length(created_by_name) <= 120),
  created_at       timestamptz not null default now()
);
create index line_view_line_idx on line_view (line_id, scope, user_id);
create index line_view_tenant_idx on line_view (tenant_id);
create index line_view_user_idx on line_view (user_id);

create table machine_part_place (
  tenant_id       uuid not null references tenant(id) on delete cascade,
  machine_id      uuid not null references machine(id) on delete cascade,
  catalog_number  text not null check (char_length(catalog_number) between 1 and 80),
  x               double precision not null check (x >= -0.5 and x <= 0.5),
  y               double precision not null check (y >= 0 and y <= 1),
  z               double precision not null check (z >= -0.5 and z <= 0.5),
  placed_by       uuid references auth.users(id) on delete set null,
  placed_by_name  text not null check (char_length(placed_by_name) between 1 and 120),
  placed_at       timestamptz not null default now(),
  primary key (tenant_id, machine_id, catalog_number)
);
create index machine_part_place_machine_idx on machine_part_place (machine_id);
create index machine_part_place_by_idx on machine_part_place (placed_by);

alter table line_view enable row level security;
create policy tenant_isolation on line_view for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table machine_part_place enable row level security;
create policy tenant_isolation on machine_part_place for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
