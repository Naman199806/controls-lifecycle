-- 0338 Machines look like machines (brief 338): the shape a person chose for a machine in the 3D view. Additive only.
--
--  * No row, or shape null: a fixed rule in the web suggests one from the machine's type and name.
--    shape null with a row: someone gave the choice back to the rule. 'block' is a plain block, chosen.
--  * Who and when are kept on the row. A drawing only; nothing here touches a plant system.

create table machine_shape (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  machine_id   uuid not null references machine(id) on delete cascade,
  shape        text check (shape in ('filler', 'press', 'labeller', 'robot', 'cnc', 'oven', 'tank', 'conveyor', 'table',
                                     'gate', 'case_packer', 'palletizer', 'wrapper', 'cabinet', 'generic', 'block')),
  set_by       uuid references auth.users(id) on delete set null,
  set_by_name  text check (char_length(set_by_name) <= 200),
  set_at       timestamptz not null default now(),
  primary key (tenant_id, machine_id)
);
create index machine_shape_machine_idx on machine_shape (machine_id);
create index machine_shape_set_by_idx on machine_shape (set_by);

alter table machine_shape enable row level security;
create policy tenant_isolation on machine_shape for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
