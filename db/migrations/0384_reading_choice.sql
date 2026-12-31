-- 0384 How a company's files write numbers and dates (brief 394). Additive only: one new table.
--
--  * import_reading_choice: what a person picked for one kind of file (a reader and its header row) when a column
--    could be read both ways: the decimal mark, and whether a/b/year is day first. Read the next time that file
--    format is imported. Nothing stored by an earlier import changes.
-- Read-only toward the plant: this is our own setting.

create table import_reading_choice (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  format_key  text not null check (length(format_key) between 1 and 100),
  decimal_mark text check (decimal_mark in ('.', ',')),
  date_order  text check (date_order in ('month_first', 'day_first')),
  updated_at  timestamptz not null default now(),
  primary key (tenant_id, format_key)
);

alter table import_reading_choice enable row level security;
create policy tenant_isolation on import_reading_choice for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
