-- Core schema: shared parts catalog + tenant installed-base graph.
-- Target: Supabase Postgres. Tenant tables are locked by row-level security (RLS).

create extension if not exists "pgcrypto";
create extension if not exists "vector";

-- ---------------------------------------------------------------------------
-- Tenancy
-- ---------------------------------------------------------------------------
create table tenant (
  id          uuid primary key default gen_random_uuid(),
  name        text not null,
  created_at  timestamptz not null default now()
);

create table tenant_member (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  role        text not null default 'member' check (role in ('owner', 'admin', 'member', 'viewer')),
  primary key (tenant_id, user_id)
);

-- Tenant ids the signed-in user belongs to; used by every RLS policy.
create or replace function my_tenant_ids() returns setof uuid
language sql stable security definer set search_path = public as $$
  select tenant_id from tenant_member where user_id = auth.uid()
$$;

-- ---------------------------------------------------------------------------
-- Shared catalog (owned by us, readable by every signed-in user, written by the service role)
-- ---------------------------------------------------------------------------
create table manufacturer (
  id       uuid primary key default gen_random_uuid(),
  name     text not null unique,
  aliases  text[] not null default '{}'
);

create table catalog_part (
  id               uuid primary key default gen_random_uuid(),
  manufacturer_id  uuid not null references manufacturer(id),
  catalog_number   text not null,              -- normalized base, e.g. 1756-L61
  series           text,                        -- e.g. B
  description      text,
  category         text check (category in ('cpu', 'io', 'comms', 'drive', 'hmi', 'power', 'safety', 'other')),
  embedding        vector(1536),
  created_at       timestamptz not null default now(),
  unique (manufacturer_id, catalog_number, series)
);

create table firmware_version (
  id               uuid primary key default gen_random_uuid(),
  catalog_part_id  uuid not null references catalog_part(id) on delete cascade,
  version          text not null,
  released_on      date,
  notes            text,
  unique (catalog_part_id, version)
);

create table lifecycle_record (
  id                uuid primary key default gen_random_uuid(),
  catalog_part_id   uuid not null references catalog_part(id) on delete cascade,
  status            text not null check (status in ('active', 'active_mature', 'end_of_life', 'discontinued', 'unknown')),
  last_time_buy     date,
  end_of_service    date,
  source_url        text not null,               -- every status cites its source
  checked_on        date not null default current_date
);
create index on lifecycle_record (catalog_part_id, checked_on desc);

create table successor_link (
  id              uuid primary key default gen_random_uuid(),
  from_part_id    uuid not null references catalog_part(id),
  to_part_id      uuid not null references catalog_part(id),
  kind            text not null check (kind in ('drop_in', 'needs_program_change', 'needs_rewire', 'needs_migration')),
  source_url      text,
  unique (from_part_id, to_part_id)
);

-- Anonymized outcomes of real swaps: the compatibility moat. No tenant id stored.
create table swap_record (
  id                 uuid primary key default gen_random_uuid(),
  from_part_id       uuid not null references catalog_part(id),
  from_firmware      text,
  to_part_id         uuid not null references catalog_part(id),
  to_firmware        text,
  outcome            text not null check (outcome in ('worked', 'worked_with_changes', 'failed')),
  changes_needed     text,
  reported_at        timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Tenant installed base
-- ---------------------------------------------------------------------------
create table plant (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  name        text not null
);

create table line (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  name        text not null
);

create table machine (
  id                     uuid primary key default gen_random_uuid(),
  tenant_id              uuid not null references tenant(id) on delete cascade,
  line_id                uuid not null references line(id) on delete cascade,
  name                   text not null,
  criticality            smallint check (criticality between 1 and 5),
  downtime_cost_per_hour numeric(12, 2)
);

create table panel (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references tenant(id) on delete cascade,
  machine_id  uuid not null references machine(id) on delete cascade,
  name        text not null
);

create table document (
  id            uuid primary key default gen_random_uuid(),
  tenant_id     uuid not null references tenant(id) on delete cascade,
  kind          text not null check (kind in ('l5x', 'aml', 'storeroom', 'cmms', 'mes', 'photo', 'manual', 'other')),
  storage_path  text not null,
  status        text not null default 'uploaded' check (status in ('uploaded', 'parsing', 'parsed', 'failed')),
  error         text,
  uploaded_by   uuid references auth.users(id),
  created_at    timestamptz not null default now()
);

create table device (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  panel_id            uuid references panel(id) on delete set null,   -- null until placed on a machine
  catalog_part_id     uuid references catalog_part(id),               -- null until matched
  raw_catalog_number  text not null,
  name                text,
  firmware            text,
  slot                smallint,
  address             text,
  source              text not null check (source in ('l5x', 'aml', 'photo', 'scan', 'manual')),
  source_document_id  uuid references document(id) on delete set null,
  confidence          real not null default 1.0,
  created_at          timestamptz not null default now()
);

create table storeroom_item (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  raw_description     text,
  raw_part_number     text,
  catalog_part_id     uuid references catalog_part(id),
  match_confidence    real,
  match_status        text not null default 'unmatched' check (match_status in ('unmatched', 'suggested', 'confirmed', 'rejected')),
  quantity            integer not null default 0,
  bin                 text,
  unit_cost           numeric(12, 2),
  source_document_id  uuid references document(id) on delete set null
);

create table work_order (
  id           uuid primary key default gen_random_uuid(),
  tenant_id    uuid not null references tenant(id) on delete cascade,
  machine_id   uuid references machine(id) on delete set null,
  opened_on    date,
  description  text,
  parts_used   text
);

create table risk_score (
  id              uuid primary key default gen_random_uuid(),
  tenant_id       uuid not null references tenant(id) on delete cascade,
  machine_id      uuid not null references machine(id) on delete cascade,
  score           real not null,
  components      jsonb not null,     -- lifecycle, spares coverage, downtime cost, failure history
  computed_at     timestamptz not null default now()
);

create table audit_log (
  id          bigserial primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid references auth.users(id),
  action      text not null,
  detail      jsonb,
  at          timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array['plant', 'line', 'machine', 'panel', 'document', 'device',
                           'storeroom_item', 'work_order', 'risk_score', 'audit_log']
  loop
    execute format('alter table %I enable row level security', t);
    execute format(
      'create policy tenant_isolation on %I for all to authenticated
         using (tenant_id in (select my_tenant_ids()))
         with check (tenant_id in (select my_tenant_ids()))', t);
  end loop;
end $$;

alter table tenant enable row level security;
create policy tenant_read on tenant for select to authenticated
  using (id in (select my_tenant_ids()));

alter table tenant_member enable row level security;
create policy member_read on tenant_member for select to authenticated
  using (tenant_id in (select my_tenant_ids()));

-- Shared catalog: read-only for signed-in users; writes only through the service role.
do $$
declare t text;
begin
  foreach t in array array['manufacturer', 'catalog_part', 'firmware_version',
                           'lifecycle_record', 'successor_link']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy catalog_read on %I for select to authenticated using (true)', t);
  end loop;
end $$;

-- swap_record is never exposed directly; it is read through server-side functions only.
alter table swap_record enable row level security;
