-- Store support: columns the store package (brief 21) needs that 0001/0002 lack.
--  * device had no machine link, so "upsert devices for a machine, idempotent by name"
--    had nothing to key on. Adds machine_id + unique (machine_id, name).
--  * device could not round-trip parser.core.Device (vendor, parent, keying,
--    inhibited, is_controller were dropped on ingest).
--  * storeroom_item had no storeroom to belong to, so replace_items(storeroom_id, ...)
--    could not be scoped. Adds a storeroom table and storeroom_item.storeroom_id.
--  * storeroom_item lacked manufacturer and min_qty from parser.StoreroomItem.

-- ---------------------------------------------------------------------------
-- device
-- ---------------------------------------------------------------------------
alter table device add column machine_id    uuid references machine(id) on delete cascade;
alter table device add column vendor        text;
alter table device add column parent_name   text;
alter table device add column keying        text;
alter table device add column inhibited     boolean not null default false;
alter table device add column is_controller boolean not null default false;

create unique index device_machine_name_uidx on device (machine_id, name);

-- ---------------------------------------------------------------------------
-- storeroom
-- ---------------------------------------------------------------------------
create table storeroom (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid references plant(id) on delete set null,
  name        text not null,
  created_at  timestamptz not null default now()
);
create index storeroom_tenant_idx on storeroom (tenant_id);

alter table storeroom enable row level security;
create policy tenant_isolation on storeroom for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table storeroom_item add column storeroom_id uuid references storeroom(id) on delete cascade;
alter table storeroom_item add column manufacturer text;
alter table storeroom_item add column min_qty      integer;

create index storeroom_item_storeroom_idx on storeroom_item (storeroom_id);
