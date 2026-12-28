-- 0366 A clock that is wrong (brief 366). Additive only.
--
--  * clock_correction: a correction a person accepted for one source: add `seconds` to the source's times from
--    `from_ts` (up to `until_ts`, once the clock was set right at the plant). Numbers are worked out with it; stored
--    values keep their own time and no plant clock is ever set. Undone rows are kept as history.
-- Read-only toward plant systems. Tenant table, usual RLS.

create table clock_correction (
  id               uuid primary key,                                     -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  seconds          double precision not null check (seconds <> 0 and abs(seconds) <= 93600),
  from_ts          timestamptz not null,
  until_ts         timestamptz check (until_ts > from_ts),
  accepted_by      uuid,
  accepted_at      timestamptz not null default now(),
  undone_by        uuid,
  undone_at        timestamptz,
  constraint clock_correction_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create unique index clock_correction_active_idx on clock_correction (connection_id) where undone_at is null;
create index clock_correction_tenant_idx on clock_correction (tenant_id, connection_id);

alter table clock_correction enable row level security;
create policy tenant_isolation on clock_correction for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
