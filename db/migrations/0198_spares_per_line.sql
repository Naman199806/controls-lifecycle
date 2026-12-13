-- 0198 Spares per line (brief 198). Additive only.
--
--  * machine_part: the parts list (BOM) of a machine: vendor, catalog number (normalised base + series),
--    quantity installed, critical yes/no. Added by hand, by CSV, or by accepting a recommendation.
--  * spare_stock: what a plant holds of one part: on hand, min, max, bin, optional unit cost and lead time.
--    One row per plant + catalog number + series (exact match; a different series is a different part).
--  * spare_reservation: parts held for a work order (reference text: the order may live in Racklore or in
--    the CMMS export). 'reserved' counts against availability; closing the order consumes it (on hand drops),
--    releasing returns it. Rows are kept: that is the history.
--  * spare_movement: append-only ledger of every change to on-hand and reservations.
-- Tenant RLS like every tenant table. Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table machine_part (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  machine_id         uuid not null references machine(id) on delete cascade,
  vendor             text not null default '' check (char_length(vendor) <= 120),
  raw_catalog_number text not null check (char_length(raw_catalog_number) between 1 and 100),
  catalog_number     text not null check (char_length(catalog_number) between 1 and 100),
  series             text check (char_length(series) <= 20),
  description        text check (char_length(description) <= 300),
  qty_installed      integer not null default 1 check (qty_installed between 1 and 10000),
  critical           boolean not null default false,
  source             text not null default 'manual' check (source in ('manual', 'csv', 'recommendation')),
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
create unique index machine_part_one_per_part on machine_part (machine_id, catalog_number, coalesce(series, ''));
create index machine_part_part_idx on machine_part (tenant_id, catalog_number);
create index machine_part_machine_idx on machine_part (machine_id);

create table spare_stock (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  plant_id           uuid not null references plant(id) on delete cascade,
  vendor             text not null default '' check (char_length(vendor) <= 120),
  raw_catalog_number text not null check (char_length(raw_catalog_number) between 1 and 100),
  catalog_number     text not null check (char_length(catalog_number) between 1 and 100),
  series             text check (char_length(series) <= 20),
  description        text check (char_length(description) <= 300),
  on_hand            integer not null default 0 check (on_hand >= 0),
  min_qty            integer not null default 0 check (min_qty >= 0),
  max_qty            integer check (max_qty >= 0),
  bin                text check (char_length(bin) <= 80),
  unit_cost          numeric(12, 2) check (unit_cost >= 0),
  lead_time_days     integer check (lead_time_days between 0 and 3650),
  updated_at         timestamptz not null default now(),
  constraint spare_stock_max_ge_min check (max_qty is null or max_qty >= min_qty)
);
create unique index spare_stock_one_per_part on spare_stock (plant_id, catalog_number, coalesce(series, ''));
create index spare_stock_plant_idx on spare_stock (tenant_id, plant_id);

create table spare_reservation (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  stock_id       uuid not null references spare_stock(id) on delete cascade,
  work_order_ref text not null check (char_length(work_order_ref) between 1 and 80),
  qty            integer not null check (qty between 1 and 10000),
  status         text not null default 'reserved' check (status in ('reserved', 'released', 'consumed')),
  reserved_by    uuid references auth.users(id) on delete set null,
  created_at     timestamptz not null default now(),
  closed_at      timestamptz,
  constraint spare_reservation_closed_has_time check ((status = 'reserved') = (closed_at is null))
);
create index spare_reservation_order_idx on spare_reservation (tenant_id, work_order_ref);
create index spare_reservation_stock_idx on spare_reservation (stock_id, status);

create table spare_movement (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  stock_id       uuid not null references spare_stock(id) on delete cascade,
  kind           text not null check (kind in ('count', 'import', 'reserve', 'release', 'consume')),
  delta          integer not null default 0,
  on_hand_after  integer not null check (on_hand_after >= 0),
  work_order_ref text check (char_length(work_order_ref) <= 80),
  note           text check (char_length(note) <= 300),
  created_by     uuid references auth.users(id) on delete set null,
  created_at     timestamptz not null default now()
);
create index spare_movement_stock_idx on spare_movement (stock_id, created_at desc);

alter table machine_part enable row level security;
create policy tenant_isolation on machine_part for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table spare_stock enable row level security;
create policy tenant_isolation on spare_stock for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table spare_reservation enable row level security;
create policy tenant_isolation on spare_reservation for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table spare_movement enable row level security;
create policy tenant_isolation on spare_movement for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
