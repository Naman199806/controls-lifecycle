-- 0011 Work-order import from CMMS CSV exports (brief 53). Additive only.
--
--  * work_order_import: one row per imported file (provenance: file name, detected format,
--    row counts, optional stored document). Tenant table with the usual RLS policy.
--  * work_order (from 0001, unused until now) gains the normalised fields, the source file and
--    row it came from, and its match to a machine and/or device. Read-only toward the CMMS:
--    these rows are copies of an export, never written back.

create table work_order_import (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  filename            text not null,
  format              text not null check (format in ('maximo', 'sap_pm', 'fiix', 'generic')),
  source_document_id  uuid references document(id) on delete set null,
  total_rows          integer not null default 0 check (total_rows >= 0),
  imported_rows       integer not null default 0 check (imported_rows >= 0),
  rejected_rows       integer not null default 0 check (rejected_rows >= 0),
  matched_rows        integer not null default 0 check (matched_rows >= 0),
  rejected            jsonb not null default '[]'::jsonb,   -- [{row, reason}], capped by the app
  imported_by         uuid references auth.users(id),
  created_at          timestamptz not null default now()
);
create index work_order_import_tenant_idx on work_order_import (tenant_id, created_at desc);

alter table work_order_import enable row level security;
create policy tenant_isolation on work_order_import for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table work_order add column import_id         uuid references work_order_import(id) on delete set null;
alter table work_order add column source_format     text;
alter table work_order add column source_row        integer check (source_row >= 1);
alter table work_order add column external_id       text;
alter table work_order add column opened_at         timestamptz;
alter table work_order add column closed_at         timestamptz;
alter table work_order add column asset_ref         text;
alter table work_order add column raw_part_ref      text;
alter table work_order add column failure_code      text;
alter table work_order add column downtime_minutes  integer check (downtime_minutes >= 0);
alter table work_order add column wo_type           text not null default 'other'
  check (wo_type in ('corrective', 'preventive', 'inspection', 'other'));
alter table work_order add column device_id         uuid references device(id) on delete set null;
alter table work_order add column match_status      text not null default 'unmatched'
  check (match_status in ('matched', 'unmatched', 'manual'));
alter table work_order add column match_method      text;
alter table work_order add column match_reason      text;
alter table work_order add column created_at        timestamptz not null default now();

-- Re-importing the same export updates rows instead of duplicating them.
create unique index work_order_external_uidx on work_order (tenant_id, source_format, external_id);
create index work_order_device_idx    on work_order (device_id);
create index work_order_import_idx    on work_order (import_id);
create index work_order_unmatched_idx on work_order (tenant_id, id) where match_status = 'unmatched';
