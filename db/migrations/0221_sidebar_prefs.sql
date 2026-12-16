-- 0221 Your sidebar (brief 221). Additive only.
--
--  * sidebar_pref: one row per member per tenant: the pages they pinned, their labels and headings (jsonb, validated by
--    store.sidebar_prefs). No row means "the default for my role".
--  * sidebar_plant: a plant admin's default pins per role and up to 3 pages locked for everyone at the plant.
-- UI shaping only, NOT a security boundary. Read-only toward the plant: nothing here touches a PLC, MES or CMMS.

create table sidebar_pref (
  tenant_id   uuid not null,
  user_id     uuid not null,
  prefs       jsonb not null check (pg_column_size(prefs) <= 16384),
  updated_at  timestamptz not null default now(),
  primary key (tenant_id, user_id),
  constraint sidebar_pref_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade
);
create index sidebar_pref_user_idx on sidebar_pref (user_id);

create table sidebar_plant (
  plant_id    uuid primary key references plant(id) on delete cascade,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  defaults    jsonb not null default '{}'::jsonb check (jsonb_typeof(defaults) = 'object' and pg_column_size(defaults) <= 8192),
  locked      jsonb not null default '[]'::jsonb check (jsonb_typeof(locked) = 'array' and jsonb_array_length(locked) <= 3),
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now()
);
create index sidebar_plant_tenant_idx on sidebar_plant (tenant_id);
create index sidebar_plant_updated_by_idx on sidebar_plant (updated_by);

alter table sidebar_pref enable row level security;
alter table sidebar_plant enable row level security;

-- Your own row only: nobody else reads or changes how you arranged your sidebar.
create policy sidebar_pref_own on sidebar_pref for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create policy sidebar_plant_read on sidebar_plant for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy sidebar_plant_write on sidebar_plant for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
