-- 0046 Partner integrations: Copia (PLC code) and SPARETECH (spare-part master data) (brief 114). Additive only.
--
--  * partner_connection: one row per tenant and partner. Account label, scope (non-secret settings: Copia
--    address + organization; SPARETECH environment, field mapping, plant codes, our plant), status, last sync,
--    cursor and counts. Secrets are NOT stored here: `secret_ref` names where the token lives, as for the
--    CMMS integrations (0022): env:PARTNER_... (a host secret an operator set) or vault:<uuid> (Supabase Vault).
--  * partner_object_link: a partner object <-> our machine (Copia repository or DeviceLink device) or our
--    storeroom part (SPARETECH material). A fixed rule proposes ('proposed' / 'linked'), a person confirms;
--    conflicts wait as 'needs_review', never applied silently. `attributes` keeps the partner's values as a
--    cited source beside our record; our rows are never overwritten. `last_revision` is the last Copia
--    revision seen.
--  * partner_revision: each Copia revision brought in for a machine (commit message, author, link back to
--    Copia) and the PLC version / change it became (brief 97 tables).
-- Read-only toward Copia and SPARETECH: these rows describe what we read, never something we write back.

create table partner_connection (
  id                    uuid primary key,                                   -- UUIDv7 from the app
  tenant_id             uuid not null references tenant(id) on delete cascade,
  partner               text not null check (partner in ('copia', 'sparetech')),
  account_label         text not null check (char_length(account_label) between 1 and 200),
  scope                 jsonb not null default '{}'::jsonb,
  status                text not null default 'connected'
    check (status in ('connected', 'syncing', 'ok', 'error', 'disconnected')),
  secret_ref            text
    check (secret_ref is null or secret_ref ~ '^(env:PARTNER_[A-Z0-9_]{1,100}|vault:[0-9a-f-]{36})$'),
  sync_cursor           jsonb not null default '{}'::jsonb,
  counts                jsonb not null default '{}'::jsonb,
  last_sync_at          timestamptz,
  last_sync_started_at  timestamptz,
  last_error_code       text check (last_error_code is null or char_length(last_error_code) <= 64),
  last_error            text check (last_error is null or char_length(last_error) <= 500),
  connected_by          uuid references auth.users(id) on delete set null,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  check (status = 'disconnected' or secret_ref is not null),
  check (octet_length(scope::text) <= 20000)
);
create unique index partner_connection_tenant_partner_uidx on partner_connection (tenant_id, partner);
create index partner_connection_due_idx on partner_connection (status) where status <> 'disconnected';
create index partner_connection_connected_by_idx on partner_connection (connected_by);

alter table partner_connection enable row level security;
create policy tenant_isolation on partner_connection for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table partner_object_link (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  connection_id      uuid not null references partner_connection(id) on delete cascade,
  partner            text not null check (partner in ('copia', 'sparetech')),
  object_kind        text not null check (object_kind in ('device', 'repo', 'material')),
  partner_ref        text not null check (char_length(partner_ref) between 1 and 300),
  partner_name       text check (partner_name is null or char_length(partner_name) <= 300),
  machine_id         uuid references machine(id) on delete cascade,
  storeroom_item_id  uuid references storeroom_item(id) on delete cascade,
  status             text not null
    check (status in ('unmatched', 'proposed', 'linked', 'needs_review', 'confirmed', 'rejected')),
  match_score        real check (match_score is null or (match_score >= 0 and match_score <= 1)),
  match_reason       text check (match_reason is null or char_length(match_reason) <= 1000),
  attributes         jsonb not null default '{}'::jsonb,
  last_revision      text check (last_revision is null or char_length(last_revision) <= 100),
  last_revision_at   timestamptz,
  decided_by         uuid references auth.users(id) on delete set null,
  decided_at         timestamptz,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  check (machine_id is null or storeroom_item_id is null),
  check (object_kind = 'material' or storeroom_item_id is null),
  check (object_kind <> 'material' or (machine_id is null and storeroom_item_id is not null)),
  check (status not in ('proposed', 'confirmed') or machine_id is not null or storeroom_item_id is not null),
  check (octet_length(attributes::text) <= 20000)
);
-- Copia: one row per object. SPARETECH: one row per (material, storeroom part).
create unique index partner_object_link_object_uidx on partner_object_link (connection_id, partner_ref)
  where object_kind <> 'material';
create unique index partner_object_link_material_uidx on partner_object_link (connection_id, partner_ref, storeroom_item_id)
  where object_kind = 'material';
create index partner_object_link_status_idx on partner_object_link (connection_id, status, id);
create index partner_object_link_machine_idx on partner_object_link (machine_id);
create index partner_object_link_item_idx on partner_object_link (storeroom_item_id);
create index partner_object_link_decided_by_idx on partner_object_link (decided_by);

alter table partner_object_link enable row level security;
create policy tenant_isolation on partner_object_link for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table partner_revision (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  link_id          uuid not null references partner_object_link(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  revision         text not null check (char_length(revision) between 1 and 100),
  message          text check (message is null or char_length(message) <= 2000),
  author           text check (author is null or char_length(author) <= 200),
  committed_at     timestamptz,
  url              text check (url is null or (char_length(url) <= 1000 and url ~ '^https://')),
  job_run_id       text check (job_run_id is null or char_length(job_run_id) <= 64),
  status           text not null check (status in ('imported', 'no_program', 'parse_failed')),
  detail           text check (detail is null or char_length(detail) <= 500),
  plc_version_id   uuid references plc_version(id) on delete set null,
  plc_change_id    uuid references plc_change(id) on delete set null,
  created_at       timestamptz not null default now(),
  constraint partner_revision_link_rev_uniq unique (link_id, revision)
);
create index partner_revision_machine_idx on partner_revision (machine_id, id desc);
create index partner_revision_version_idx on partner_revision (plc_version_id);
create index partner_revision_change_idx on partner_revision (plc_change_id);

alter table partner_revision enable row level security;
create policy tenant_isolation on partner_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
