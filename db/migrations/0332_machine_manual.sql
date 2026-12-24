-- 0332 Manuals that are only pictures (brief 332). Additive only.
--
--  * machine_manual: one manual uploaded for one machine: how many of its pages have text and how many are only
--    pictures (scans), and how far the worker has read the scanned ones. The worker reads them a few at a time;
--    scan_done is the cursor, so a job that stops is continued from where it was. A manual that gave no rows is
--    still listed, so a person can add parts and fault codes from its pages by hand.
--  * fault_code.origin may also be 'hand': typed by a person from a page of the manual.
--  * Tenant table with the usual RLS policy. Read-only toward plant systems.

create table machine_manual (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references tenant(id) on delete cascade,
  machine_id     uuid not null references machine(id) on delete cascade,
  document_id    uuid not null references document(id) on delete cascade,
  page_count     integer not null check (page_count >= 0),      -- pages in the file
  pages_read     integer not null check (pages_read >= 0),      -- pages looked at (the reader stops at its cap)
  text_pages     integer not null check (text_pages >= 0),
  scan_pages     integer[] not null default '{}' check (cardinality(scan_pages) <= 500),
  scan_done      integer not null default 0 check (scan_done >= 0),   -- how many of scan_pages were tried
  scan_failed    integer not null default 0 check (scan_failed >= 0), -- of those, how many could not be read
  scan_state     text not null default 'none' check (scan_state in ('none', 'reading', 'done', 'unavailable')),
  parts_found    integer not null default 0 check (parts_found >= 0),
  codes_found    integer not null default 0 check (codes_found >= 0),
  carry_parts    text check (carry_parts is null or char_length(carry_parts) <= 1000),  -- open table header
  carry_faults   text check (carry_faults is null or char_length(carry_faults) <= 1000),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint machine_manual_uniq unique (machine_id, document_id)
);

create index machine_manual_tenant_idx on machine_manual (tenant_id, machine_id);
create index machine_manual_document_idx on machine_manual (document_id);

alter table machine_manual enable row level security;
create policy tenant_isolation on machine_manual for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table fault_code drop constraint fault_code_origin_check;
alter table fault_code add constraint fault_code_origin_check check (origin in ('rule', 'ai', 'hand'));
