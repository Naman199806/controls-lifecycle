-- 0242 Fault knowledge that compounds (brief 242). Additive only; ticket and its children are not altered.
--
--  * fault_fix: what the people who closed a maintenance ticket wrote down about the fix (cause, what fixed it, parts,
--    time to fix), one row per ticket. The same row records a skipped question (skipped = true), so skipping is counted.
--    Machine, model, fault code and alarm text are copied from the ticket when it is written, so a later machine rename
--    or ticket edit does not move the history. "Last time" matching reads this table with fixed rules (rules.fault_match).
-- Tenant RLS, plus the ticket's own restricted-visibility rule, so a fix on a restricted ticket is not shown to someone
-- who cannot open that ticket. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table fault_fix (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  ticket_id      uuid not null unique references ticket(id) on delete cascade,
  line_id        uuid references line(id) on delete set null,
  machine_id     uuid references machine(id) on delete set null,
  model          text check (char_length(model) <= 120),
  fault_code     text check (char_length(fault_code) <= 80),
  alarm_text     text check (char_length(alarm_text) <= 200),
  occurred_at    timestamptz not null,
  skipped        boolean not null default false,
  cause          text not null default '' check (char_length(cause) <= 300),
  fix_text       text not null default '' check (char_length(fix_text) <= 1000),
  parts          text[] not null default '{}' check (cardinality(parts) <= 12),
  minutes        integer check (minutes is null or minutes between 0 and 100000),
  fixed_by       uuid references auth.users(id) on delete set null,
  fixed_by_name  text not null check (char_length(fixed_by_name) between 1 and 120),
  fixed_at       timestamptz not null default now(),
  constraint fault_fix_skipped_is_empty check (not skipped or (cause = '' and fix_text = '' and cardinality(parts) = 0)),
  constraint fault_fix_has_words check (skipped or cause <> '' or fix_text <> '')
);
create index fault_fix_code_idx on fault_fix (tenant_id, upper(regexp_replace(fault_code, '[^A-Za-z0-9]', '', 'g')), fixed_at desc)
  where not skipped and fault_code is not null;
create index fault_fix_machine_idx on fault_fix (tenant_id, machine_id, fixed_at desc) where machine_id is not null;
create index fault_fix_plant_idx on fault_fix (tenant_id, plant_id, fixed_at desc);

alter table fault_fix enable row level security;
create policy tenant_isolation on fault_fix for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy restricted_visibility on fault_fix as restrictive for select to authenticated
  using (ticket_visible(ticket_id));
