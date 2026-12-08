-- 0022 Read-only CMMS integrations: MaintainX and Fiix (brief 81). Additive only.
--
--  * integration: one row per tenant and CMMS kind. Status, last sync, the updated-since cursor and
--    the last sync's counts. Tenant table with the usual RLS policy.
--  * Secrets are NOT stored here. `secret_ref` only names where the key lives:
--      env:CMMS_...   a host secret (environment variable) set by an operator, or
--      vault:<uuid>   a Supabase Vault secret (encrypted, readable by the service role only).
--    The API never returns a key and nothing logs one.
--  * Synced records reuse the file-import tables. Their format checks gain 'maintainx' ('fiix' was
--    already there: a Fiix sync and a Fiix CSV import dedupe on the same record codes).
-- Read-only toward the CMMS: these rows describe a connection we read from, never write to.

create table integration (
  id                         uuid primary key default gen_random_uuid(),
  tenant_id                  uuid not null references tenant(id) on delete cascade,
  kind                       text not null check (kind in ('maintainx', 'fiix')),
  status                     text not null default 'connected'
    check (status in ('connected', 'syncing', 'ok', 'error', 'disconnected')),
  config                     jsonb not null default '{}'::jsonb,     -- non-secret: base_url, plant_id
  secret_ref                 text
    check (secret_ref is null or secret_ref ~ '^(env:CMMS_[A-Z0-9_]{1,100}|vault:[0-9a-f-]{36})$'),
  sync_cursor                jsonb not null default '{}'::jsonb,     -- resource -> updated-since (ISO 8601)
  counts                     jsonb not null default '{}'::jsonb,     -- last successful sync
  last_sync_at               timestamptz,
  last_sync_started_at       timestamptz,
  last_error_code            text check (last_error_code is null or char_length(last_error_code) <= 64),
  last_error                 text check (last_error is null or char_length(last_error) <= 500),
  last_asset_import_id       uuid references asset_import(id) on delete set null,
  last_work_order_import_id  uuid references work_order_import(id) on delete set null,
  connected_by               uuid references auth.users(id),
  created_at                 timestamptz not null default now(),
  updated_at                 timestamptz not null default now(),
  check (status = 'disconnected' or secret_ref is not null)
);
create unique index integration_tenant_kind_uidx on integration (tenant_id, kind);
create index integration_due_idx on integration (status) where status <> 'disconnected';
create index integration_asset_import_idx on integration (last_asset_import_id);
create index integration_wo_import_idx on integration (last_work_order_import_id);
create index integration_connected_by_idx on integration (connected_by);

alter table integration enable row level security;
create policy tenant_isolation on integration for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Synced assets and work orders go through the file-import tables.
alter table asset_import drop constraint if exists asset_import_format_check;
alter table asset_import add constraint asset_import_format_check
  check (format in ('maximo', 'sap_pm', 'fiix', 'generic', 'maintainx'));
alter table work_order_import drop constraint if exists work_order_import_format_check;
alter table work_order_import add constraint work_order_import_format_check
  check (format in ('maximo', 'sap_pm', 'fiix', 'generic', 'maintainx'));
alter table machine drop constraint if exists machine_source_format_check;
alter table machine add constraint machine_source_format_check
  check (source_format is null or source_format in ('maximo', 'sap_pm', 'fiix', 'generic', 'maintainx'));
