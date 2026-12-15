-- 0212 The weekly line review (brief 212): one frozen snapshot per line per week. Additive.
-- The worker freezes the week that just ended on Monday 06:00 plant time, so the meeting sees fixed numbers; the page
-- compares a fresh calculation with it and shows "changed since snapshot". `report` is built by rules.weekly_review
-- (fixed rules, no model). Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
create table weekly_review_snapshot (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  week_start  date not null check (extract(isodow from week_start) = 1),   -- the local Monday
  tz          text not null check (char_length(tz) between 1 and 64),
  window_from timestamptz not null,
  window_to   timestamptz not null,
  report      jsonb not null,
  sample      boolean not null default false,
  frozen_at   timestamptz not null default now(),
  constraint weekly_review_snapshot_window check (window_to > window_from),
  constraint weekly_review_snapshot_report_object check (jsonb_typeof(report) = 'object'),
  unique (line_id, week_start)
);
create index weekly_review_snapshot_tenant_idx on weekly_review_snapshot (tenant_id, line_id, week_start desc);

alter table weekly_review_snapshot enable row level security;
create policy tenant_isolation on weekly_review_snapshot for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
