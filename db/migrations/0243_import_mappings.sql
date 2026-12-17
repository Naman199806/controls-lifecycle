-- 0243 A pilot plant connected in a week (brief 243). Additive only.
--
--  * pilot_baseline_lock: the before-pilot baseline of one line, locked once so the case study (215) always compares
--    against the same numbers. One row per line. It holds the window and the counts at the moment of locking
--    (stops and unplanned minutes in the window); nothing moves afterwards. Unlock = delete the row (a person's
--    decision, audited by the app).
-- Saved import mappings already exist (0066 table_mapping, one per line per source, reused when the headers match,
-- asks again when a header changes). The starter templates live in rules.pilot_ready as code, not rows.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table pilot_baseline_lock (
  line_id           uuid primary key references line(id) on delete cascade,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  window_start      date not null,
  window_end        date not null,
  stops             integer not null check (stops >= 0),
  downtime_minutes  numeric(12, 1) not null check (downtime_minutes >= 0),
  locked_by         uuid references auth.users(id) on delete set null,
  locked_at         timestamptz not null default now(),
  check (window_end >= window_start)
);
create index pilot_baseline_lock_tenant_idx on pilot_baseline_lock (tenant_id);
create index pilot_baseline_lock_locked_by_idx on pilot_baseline_lock (locked_by);

alter table pilot_baseline_lock enable row level security;
create policy tenant_isolation on pilot_baseline_lock for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
