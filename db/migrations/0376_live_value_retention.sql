-- 0376 Live values do not pile up (brief 376). Additive only: two columns, one small table, no row is touched.
--
--  * connection.raw_removed_before: the source time below which the daily job has removed this connection's raw values.
--    Set before the first row goes. A rebuild of the numbers never reaches behind it, so what was worked out from the
--    removed values stays as it is. connection.raw_removed_at: when the job last moved it.
--  * connection_data_hour: the hours (UTC) a removed value fell in. "Shifts with data" and "first data" are counted
--    from the values themselves; this keeps those counts the same after the values are gone. One row an hour.
--
-- No partitions: batched deletes keep up with 60 machines many times over (measurement in the pull request), so
-- connection_signal itself is not changed and nothing here waits on it. Adding nullable columns takes no rewrite.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

alter table connection add column raw_removed_before timestamptz;
alter table connection add column raw_removed_at timestamptz;

create table connection_data_hour (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  connection_id uuid not null,
  hour          timestamptz not null,
  primary key (connection_id, hour),
  constraint connection_data_hour_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create index connection_data_hour_tenant_idx on connection_data_hour (tenant_id, connection_id);

alter table connection_data_hour enable row level security;
create policy tenant_isolation on connection_data_hour for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
