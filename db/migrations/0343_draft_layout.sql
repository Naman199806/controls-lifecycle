-- 0343 A map without a floor plan (brief 343): which lines' drawing was made by the draft rule. Additive only.
--
--  * One row per line. order_entries is the machine order a person approved, sizes is where every size came from.
--  * The drawing is "not to scale" from from_version until a person confirms sizes and places (confirmed_at), or for
--    versions older than replaced_version (a real floor plan was imported). Drawings themselves stay in line_layout.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

create table line_draft_layout (
  line_id           uuid primary key references line(id) on delete cascade,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  order_entries     jsonb not null check (jsonb_typeof(order_entries) = 'array'),
  sizes             jsonb not null check (jsonb_typeof(sizes) = 'array'),
  from_version      integer not null check (from_version >= 1),
  made_by           uuid references auth.users(id) on delete set null,
  made_by_name      text check (char_length(made_by_name) <= 200),
  made_at           timestamptz not null default now(),
  confirmed_by      uuid references auth.users(id) on delete set null,
  confirmed_by_name text check (char_length(confirmed_by_name) <= 200),
  confirmed_at      timestamptz,
  replaced_version  integer check (replaced_version >= 1)
);
create index line_draft_layout_tenant_idx on line_draft_layout (tenant_id);
create index line_draft_layout_made_by_idx on line_draft_layout (made_by);
create index line_draft_layout_confirmed_by_idx on line_draft_layout (confirmed_by);

alter table line_draft_layout enable row level security;
create policy tenant_isolation on line_draft_layout for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
