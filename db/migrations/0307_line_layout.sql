-- 0307 Line layout (brief 307): every line's footprint, to scale, in millimetres. Additive only.
--
--  * line_layout: one row per saved version of a line's drawing: who saved it and when, draft or published, the
--    drawing bounds (width x depth, mm, from 0,0), where that 0,0 sits in the plant's own coordinates (origin and
--    rotation), and an optional background document with its placement and scale. The current layout of a line is the
--    published row with the latest published_at. Saved versions are never edited; publishing only stamps them.
--  * layout_item: what is drawn in one version: a machine, or a free item (conveyor, zone, label, wall). footprint is
--    the polygon as drawn, [[x, y], ...] in mm; rotation_deg is the facing already applied to it (renderers do not
--    rotate the polygon again); height_mm is for 3D; z is the draw order. The id stays the same across versions.
--  * layout_link: from one item to another (product, scrap or utility), with a buffer capacity and a path polyline.
-- Tenant RLS like every tenant table. Children carry (tenant_id, layout_id) as one foreign key, so a row can never
-- hang under another company's layout. Read-only toward plant systems: nothing here is written to a PLC, MES or CMMS.

create table line_layout (
  id                     uuid primary key,
  tenant_id              uuid not null references tenant(id) on delete cascade,
  line_id                uuid not null references line(id) on delete cascade,
  version                integer not null check (version >= 1),
  status                 text not null default 'draft' check (status in ('draft', 'published')),
  units                  text not null default 'mm' check (units = 'mm'),
  origin_x_mm            double precision not null default 0,
  origin_y_mm            double precision not null default 0,
  rotation_deg           double precision not null default 0 check (rotation_deg >= 0 and rotation_deg < 360),
  width_mm               double precision not null check (width_mm > 0 and width_mm <= 10000000),
  depth_mm               double precision not null check (depth_mm > 0 and depth_mm <= 10000000),
  background_document_id uuid references document(id) on delete set null,
  bg_x_mm                double precision not null default 0,
  bg_y_mm                double precision not null default 0,
  bg_rotation_deg        double precision not null default 0 check (bg_rotation_deg >= 0 and bg_rotation_deg < 360),
  bg_mm_per_unit         double precision not null default 1 check (bg_mm_per_unit > 0),
  note                   text not null default '' check (char_length(note) <= 300),
  restored_from          integer check (restored_from >= 1),
  created_by             uuid references auth.users(id) on delete set null,
  created_at             timestamptz not null default now(),
  published_by           uuid references auth.users(id) on delete set null,
  published_at           timestamptz,
  constraint line_layout_version_once unique (line_id, version),
  constraint line_layout_tenant_id unique (tenant_id, id),
  constraint line_layout_published_stamp check ((status = 'published') = (published_at is not null))
);
create index line_layout_tenant_line_idx on line_layout (tenant_id, line_id, version desc);
create index line_layout_current_idx on line_layout (line_id, published_at desc) where status = 'published';
create index line_layout_document_idx on line_layout (background_document_id);
create index line_layout_created_by_idx on line_layout (created_by);
create index line_layout_published_by_idx on line_layout (published_by);

create table layout_item (
  layout_id     uuid not null,
  id            uuid not null,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  kind          text not null check (kind in ('machine', 'conveyor', 'zone', 'label', 'wall')),
  machine_id    uuid references machine(id) on delete set null,
  label         text not null default '' check (char_length(label) <= 120),
  footprint     jsonb not null check (jsonb_typeof(footprint) = 'array'),
  height_mm     double precision not null default 0 check (height_mm >= 0 and height_mm <= 100000),
  rotation_deg  double precision not null default 0 check (rotation_deg >= 0 and rotation_deg < 360),
  z             integer not null default 0 check (z between -1000 and 1000),
  primary key (layout_id, id),
  foreign key (tenant_id, layout_id) references line_layout (tenant_id, id) on delete cascade
);
create index layout_item_tenant_idx on layout_item (tenant_id, layout_id);
create index layout_item_machine_idx on layout_item (machine_id);

create table layout_link (
  layout_id     uuid not null,
  id            uuid not null,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  from_item     uuid not null,
  to_item       uuid not null,
  kind          text not null check (kind in ('product', 'scrap', 'utility')),
  buffer_units  integer check (buffer_units between 0 and 1000000),
  path          jsonb not null default '[]'::jsonb check (jsonb_typeof(path) = 'array'),
  primary key (layout_id, id),
  check (from_item <> to_item),
  foreign key (tenant_id, layout_id) references line_layout (tenant_id, id) on delete cascade,
  foreign key (layout_id, from_item) references layout_item (layout_id, id) on delete cascade,
  foreign key (layout_id, to_item) references layout_item (layout_id, id) on delete cascade
);
create index layout_link_tenant_idx on layout_link (tenant_id, layout_id);
create index layout_link_from_idx on layout_link (layout_id, from_item);
create index layout_link_to_idx on layout_link (layout_id, to_item);

alter table line_layout enable row level security;
alter table layout_item enable row level security;
alter table layout_link enable row level security;
create policy tenant_isolation on line_layout for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on layout_item for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on layout_link for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
