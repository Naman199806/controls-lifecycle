-- 0069 Input checks (brief 153): what a person decided about a flagged row. Additive only.
--
--  * input_check_decision: one row per checked record (a stop, a production count, a process reading or a
--    work order) that a person kept, fixed or excluded after the fixed input-check rules (rules.input_checks)
--    flagged it. `rules` are the rule ids that flagged it when the person decided, so the decision stays
--    explainable after the history changes. `fix` keeps the old and new value (stop minutes, count, reading
--    value or work-order downtime minutes); the record itself is corrected in our copy. `exclude` leaves the row
--    out of the impact number (brief 140), which counts it in its comparability checks.
--  * record_id is the record's uuid; for a process reading (keyed by parameter and time) it is
--    '<parameter uuid>|<ISO time>'.
-- Nothing is blocked by a flag: the person decides. Read-only toward plant systems: these are decisions about our
-- copies of exports, never written back to a PLC, MES, historian or CMMS.

create table input_check_decision (
  id            uuid primary key,                                   -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  line_id       uuid references line(id) on delete cascade,
  record_kind   text not null check (record_kind in ('stop', 'count', 'reading', 'work_order')),
  record_id     text not null check (char_length(record_id) between 1 and 120),
  import_kind   text check (import_kind in ('mes', 'work_orders', 'process')),
  import_id     uuid,
  rules         text[] not null default '{}' check (cardinality(rules) <= 10),
  decision      text not null check (decision in ('keep', 'fix', 'exclude')),
  old_value     double precision check (old_value not in ('NaN', 'Infinity', '-Infinity')),
  new_value     double precision check (new_value not in ('NaN', 'Infinity', '-Infinity')),
  note          text check (char_length(note) <= 500),
  decided_by    uuid references auth.users(id) on delete set null,
  decided_at    timestamptz not null default now(),
  constraint input_check_decision_record_uniq unique (tenant_id, record_kind, record_id),
  constraint input_check_decision_fix check ((decision = 'fix') = (new_value is not null))
);
create index input_check_decision_line_idx on input_check_decision (line_id, decision);
create index input_check_decision_import_idx on input_check_decision (import_id);
create index input_check_decision_by_idx on input_check_decision (decided_by);

alter table input_check_decision enable row level security;
create policy tenant_isolation on input_check_decision for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
