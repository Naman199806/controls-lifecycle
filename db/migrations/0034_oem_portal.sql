-- 0034 OEM and integrator portal (brief 100). Additive only.
--
-- Two sides, two kinds of user, kept apart by row-level security:
--  * OEM side. oem_org (invite-only: an operator creates the org and its first invite), oem_member
--    (who belongs to which org), oem_invite (one-time codes, only their sha256 is stored), oem_product
--    (model families the OEM builds), oem_publication (manual, fault-code set or service bulletin, per
--    product) with insert-only oem_publication_version rows. OEM members see their own org's rows through
--    my_oem_org_ids(); they are never tenant members, so every tenant table stays empty for them.
--  * Plant side. tenant_oem_share: a plant's opt-in per OEM and what it shares (fault counts, part
--    failures, MTBF, root-cause categories). Revocable: revoked_at set, every flag false. Tenant RLS only:
--    an OEM user can never read it.
--  * oem_field_stat: aggregates only, written by the service role after rules.anonymise (at least 3
--    plants per row, enforced again by a check constraint). No tenant_id, no plant name, no free text.
-- Published publications and product names are readable by tenant members (to match their machines by
-- model); they are not readable by other OEMs. Read-only toward plant systems: nothing here is written to
-- a PLC, MES or CMMS.

create table oem_org (
  id            uuid primary key,                                     -- UUIDv7 from the app
  name          text not null check (char_length(name) between 2 and 200),  -- full name, matches machine.oem
  status        text not null default 'invited' check (status in ('invited', 'active', 'suspended')),
  created_at    timestamptz not null default now(),
  activated_at  timestamptz
);
create unique index oem_org_name_uidx on oem_org (lower(name));

create table oem_member (
  oem_org_id  uuid not null references oem_org(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  role        text not null default 'publisher' check (role in ('owner', 'publisher', 'viewer')),
  created_at  timestamptz not null default now(),
  primary key (oem_org_id, user_id)
);
create index oem_member_user_idx on oem_member (user_id);

-- OEM org ids the signed-in user belongs to; used by every OEM-side RLS policy.
create or replace function my_oem_org_ids() returns setof uuid
language sql stable security definer set search_path = public as $$
  select m.oem_org_id from oem_member m join oem_org o on o.id = m.oem_org_id
   where m.user_id = auth.uid() and o.status = 'active'
$$;
revoke execute on function my_oem_org_ids() from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke execute on function my_oem_org_ids() from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function my_oem_org_ids() to authenticated';
  end if;
end $$;

-- True when the signed-in user belongs to at least one tenant (a plant user).
create or replace function i_am_tenant_member() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from tenant_member where user_id = auth.uid())
$$;
revoke execute on function i_am_tenant_member() from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke execute on function i_am_tenant_member() from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function i_am_tenant_member() to authenticated';
  end if;
end $$;

alter table oem_org enable row level security;
create policy oem_org_member_read on oem_org for select to authenticated
  using (id in (select my_oem_org_ids()));
create policy oem_org_plant_read on oem_org for select to authenticated
  using (status = 'active' and i_am_tenant_member());

alter table oem_member enable row level security;
create policy oem_member_read on oem_member for select to authenticated
  using (oem_org_id in (select my_oem_org_ids()));

create table oem_invite (
  id          uuid primary key,
  oem_org_id  uuid not null references oem_org(id) on delete cascade,
  role        text not null check (role in ('owner', 'publisher', 'viewer')),
  code_hash   text not null check (code_hash ~ '^[0-9a-f]{64}$'),
  label       text check (label is null or char_length(label) <= 200),
  expires_at  timestamptz not null,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  used_by     uuid references auth.users(id) on delete set null,
  used_at     timestamptz
);
create unique index oem_invite_hash_uidx on oem_invite (code_hash);
create index oem_invite_org_idx on oem_invite (oem_org_id, id);
create index oem_invite_created_by_idx on oem_invite (created_by);
create index oem_invite_used_by_idx on oem_invite (used_by);

alter table oem_invite enable row level security;
create policy oem_invite_read on oem_invite for select to authenticated
  using (oem_org_id in (select my_oem_org_ids()));

create table oem_product (
  id          uuid primary key,
  oem_org_id  uuid not null references oem_org(id) on delete cascade,
  model       text not null check (char_length(model) between 1 and 200),   -- matches machine.model
  family      text check (family is null or char_length(family) <= 200),
  category    text check (category is null or char_length(category) <= 60),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now()
);
create unique index oem_product_model_uidx on oem_product (oem_org_id, lower(model));
create index oem_product_created_by_idx on oem_product (created_by);

alter table oem_product enable row level security;
create policy oem_product_member on oem_product for all to authenticated
  using (oem_org_id in (select my_oem_org_ids()))
  with check (oem_org_id in (select my_oem_org_ids()));
create policy oem_product_plant_read on oem_product for select to authenticated
  using (i_am_tenant_member());

create table oem_publication (
  id               uuid primary key,
  oem_org_id       uuid not null references oem_org(id) on delete cascade,
  product_id       uuid not null references oem_product(id) on delete cascade,
  kind             text not null check (kind in ('manual', 'fault_code_set', 'service_bulletin')),
  title            text not null check (char_length(title) between 1 and 300),
  status           text not null default 'draft' check (status in ('draft', 'published', 'withdrawn')),
  severity         text check (severity is null or severity in ('info', 'advisory', 'urgent')),
  current_version  integer not null default 1 check (current_version >= 1),
  published_at     timestamptz,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint oem_publication_org_id_uniq unique (oem_org_id, id),
  constraint oem_publication_published_has_time check (status = 'draft' or published_at is not null),
  constraint oem_publication_bulletin_severity check ((kind = 'service_bulletin') = (severity is not null))
);
create index oem_publication_org_idx on oem_publication (oem_org_id, id);
create index oem_publication_product_idx on oem_publication (product_id, kind, status);
create index oem_publication_created_by_idx on oem_publication (created_by);

alter table oem_publication enable row level security;
create policy oem_publication_member on oem_publication for all to authenticated
  using (oem_org_id in (select my_oem_org_ids()))
  with check (oem_org_id in (select my_oem_org_ids()));
create policy oem_publication_plant_read on oem_publication for select to authenticated
  using (status = 'published' and i_am_tenant_member());

create table oem_publication_version (
  id              uuid primary key,
  oem_org_id      uuid not null,
  publication_id  uuid not null,
  version         integer not null check (version >= 1),
  body            jsonb not null,
  notes           text check (notes is null or char_length(notes) <= 2000),
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  constraint oem_publication_version_uniq unique (publication_id, version),
  constraint oem_publication_version_body_object check (jsonb_typeof(body) = 'object'),
  foreign key (oem_org_id, publication_id) references oem_publication (oem_org_id, id) on delete cascade
);
create index oem_publication_version_created_by_idx on oem_publication_version (created_by);

alter table oem_publication_version enable row level security;
create policy oem_publication_version_read on oem_publication_version for select to authenticated
  using (oem_org_id in (select my_oem_org_ids()));
create policy oem_publication_version_append on oem_publication_version for insert to authenticated
  with check (oem_org_id in (select my_oem_org_ids()));
create policy oem_publication_version_plant_read on oem_publication_version for select to authenticated
  using (i_am_tenant_member() and exists (
    select 1 from oem_publication p
     where p.id = publication_id and p.status = 'published' and p.current_version = version));

create table tenant_oem_share (
  tenant_id            uuid not null references tenant(id) on delete cascade,
  oem_org_id           uuid not null references oem_org(id) on delete cascade,
  share_fault_counts   boolean not null default false,
  share_part_failures  boolean not null default false,
  share_mtbf           boolean not null default false,
  share_fixes          boolean not null default false,
  opted_in_at          timestamptz not null default now(),
  revoked_at           timestamptz,
  updated_by           uuid references auth.users(id) on delete set null,
  updated_at           timestamptz not null default now(),
  primary key (tenant_id, oem_org_id),
  constraint tenant_oem_share_revoked_shares_nothing check (
    revoked_at is null or not (share_fault_counts or share_part_failures or share_mtbf or share_fixes))
);
create index tenant_oem_share_org_idx on tenant_oem_share (oem_org_id) where revoked_at is null;
create index tenant_oem_share_updated_by_idx on tenant_oem_share (updated_by);

alter table tenant_oem_share enable row level security;
create policy tenant_isolation on tenant_oem_share for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table oem_field_stat (
  id           uuid primary key,
  oem_org_id   uuid not null references oem_org(id) on delete cascade,
  product_id   uuid not null references oem_product(id) on delete cascade,
  kind         text not null check (kind in ('fault_code', 'part_interval', 'mtbf', 'common_fix')),
  key          text not null check (key ~ '^[A-Z0-9./-]{0,60}$'),            -- a code, never prose
  category     text check (category is null or category in
                 ('man', 'machine', 'method', 'material', 'measurement', 'environment')),
  plant_count  integer not null check (plant_count >= 3),                   -- k-anonymity, k = 3
  event_count  integer not null check (event_count >= 0),
  value        numeric(12, 1),
  window_days  integer not null check (window_days between 1 and 3660),
  computed_at  timestamptz not null default now()
);
create index oem_field_stat_org_idx on oem_field_stat (oem_org_id, product_id, kind);
create index oem_field_stat_product_idx on oem_field_stat (product_id);

alter table oem_field_stat enable row level security;
create policy oem_field_stat_read on oem_field_stat for select to authenticated
  using (oem_org_id in (select my_oem_org_ids()));
