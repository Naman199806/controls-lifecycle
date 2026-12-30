-- 0381 A value in a third of the space (brief 381). Additive only: new tables, one view, no row is touched, no lock on
-- connection_signal beyond reading whether it holds anything.
--
--  * connection_series: one row per signal (connection, address), so a value carries a 4-byte number instead of the
--    connection's uuid and the address text.
--  * connection_value: the values. No id column, one index (series_id, ts): it answers every read and refuses a value
--    sent twice. tenant_id stays on the row: row-level security, the company export and the company deletion use it.
--  * connection_signal (old) stays and is read beside the new table (view connection_signal_all, and the store's
--    helpers) for one release. `python -m worker.move_values` moves it across in small batches; a later migration drops it.
--  * connection_value_store.writes_new: where an upload writes. False where values already exist, so the previous
--    release still sees everything until the move is started; true on an empty database.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table connection_series (
  id            integer generated always as identity primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  connection_id uuid not null,
  address       text not null check (char_length(address) between 1 and 500),
  constraint connection_series_address_uniq unique (connection_id, address),
  constraint connection_series_tenant_uniq unique (tenant_id, id),
  constraint connection_series_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
alter table connection_series enable row level security;
create policy tenant_isolation on connection_series for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- column order is the padding: three 8-byte columns, then 4, 16 and the text
create table connection_value (
  ts          timestamptz not null,
  received_at timestamptz not null default now(),
  value_num   double precision,
  series_id   integer not null,
  tenant_id   uuid not null,
  value_text  text check (value_text is null or char_length(value_text) <= 200),
  primary key (series_id, ts),
  constraint connection_value_series_fk foreign key (tenant_id, series_id)
    references connection_series (tenant_id, id) on delete cascade
);
alter table connection_value enable row level security;
create policy tenant_isolation on connection_value for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create view connection_signal_all with (security_invoker = true) as
  select s.tenant_id, s.connection_id, s.address, v.ts, v.value_num, v.value_text, v.received_at
    from connection_value v join connection_series s on s.id = v.series_id
  union all
  select tenant_id, connection_id, address, ts, value_num, value_text, received_at from connection_signal;

create table connection_value_store (
  one        boolean primary key default true check (one),
  writes_new boolean not null
);
insert into connection_value_store (writes_new) select not exists (select 1 from connection_signal);
alter table connection_value_store enable row level security;
create policy anyone_reads on connection_value_store for select to authenticated using (true);
