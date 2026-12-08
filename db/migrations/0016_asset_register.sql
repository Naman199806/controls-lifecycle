-- 0016 Asset register import (brief 64). Additive only.
--
--  * asset_import: one row per imported equipment-master file (Maximo ASSET, SAP PM IE05/IH08, Fiix,
--    generic CSV/XLSX): provenance and counts. Tenant table with the usual RLS policy.
--  * machine gains the export's own id (external_id + source_format, unique per tenant, so a re-import
--    updates instead of duplicating), its location text, its parent machine (asset hierarchy) and the
--    import / row it came from. Read-only toward the CMMS: these are copies of an export.
--  * extraction.source_kind gains 'asset_register': AI proposals for messy rows wait in the review
--    queue until a person accepts them.

create table asset_import (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  filename            text not null,
  format              text not null check (format in ('maximo', 'sap_pm', 'fiix', 'generic')),
  plant_id            uuid references plant(id) on delete set null,
  source_document_id  uuid references document(id) on delete set null,
  total_rows          integer not null default 0 check (total_rows >= 0),
  imported_rows       integer not null default 0 check (imported_rows >= 0),
  rejected_rows       integer not null default 0 check (rejected_rows >= 0),
  machines_created    integer not null default 0 check (machines_created >= 0),
  machines_updated    integer not null default 0 check (machines_updated >= 0),
  lines_created       integer not null default 0 check (lines_created >= 0),
  clean_rows          integer not null default 0 check (clean_rows >= 0),
  needs_review_rows   integer not null default 0 check (needs_review_rows >= 0),
  proposals           integer not null default 0 check (proposals >= 0),
  ai_status           text not null default 'not_needed'
    check (ai_status in ('not_needed', 'done', 'partial', 'skipped', 'not_configured', 'failed')),
  rejected            jsonb not null default '[]'::jsonb,   -- [{row, reason}], capped by the app
  imported_by         uuid references auth.users(id),
  created_at          timestamptz not null default now()
);
create index asset_import_tenant_idx on asset_import (tenant_id, created_at desc);
create index asset_import_plant_idx on asset_import (plant_id);
create index asset_import_document_idx on asset_import (source_document_id);
create index asset_import_imported_by_idx on asset_import (imported_by);

alter table asset_import enable row level security;
create policy tenant_isolation on asset_import for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table machine add column external_id        text;
alter table machine add column source_format      text
  check (source_format is null or source_format in ('maximo', 'sap_pm', 'fiix', 'generic'));
alter table machine add column source_row         integer check (source_row is null or source_row >= 1);
alter table machine add column location           text;
alter table machine add column parent_machine_id  uuid references machine(id) on delete set null;
alter table machine add column asset_import_id    uuid references asset_import(id) on delete set null;
-- The row's describing text as exported (description | manufacturer | model | category): the evidence
-- an AI proposal is based on. Capped by the app.
alter table machine add column source_text        text check (source_text is null or char_length(source_text) <= 2000);

create unique index machine_asset_external_uidx on machine (tenant_id, source_format, external_id)
  where external_id is not null;
create index machine_parent_idx on machine (parent_machine_id);
create index machine_asset_import_idx on machine (asset_import_id);

alter table extraction drop constraint if exists extraction_source_kind_check;
alter table extraction add constraint extraction_source_kind_check
  check (source_kind in ('l5x', 'aml', 'gxworks_csv', 'nameplate_photo', 'manual_pdf',
                         'storeroom_csv', 'chat', 'web_page', 'asset_register'));
