-- 0352 Machines with their real size (brief 352). Additive only.
--
--  * layout_item.part: what a wall or zone item is on the floor (column, door, aisle, guarding, work place, cabinet,
--    storage). null is a plain wall or zone. The 3D view and the map draw it.
--  * layout_item.size_source: where a machine's size came from: its 3D model, its data sheet, the same model on another
--    line, a guess (the usual size of its kind), or a person who set or confirmed it. null: not recorded (older
--    drawings, imported floor plans). size_note says it in words.
--  * layout_item.clear_mm: a clear space round a machine for service; 0 is off. An overlap is advice, never a stop.
--  * machine_datasheet: what the fixed rules read from one manual of one machine: size and clearance, with the page and
--    the line. A row with no numbers means "read, nothing stated", so it is not read again.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

alter table layout_item add column part text
  check (part in ('column', 'door', 'aisle', 'guard', 'workplace', 'cabinet', 'storage'));
alter table layout_item add column size_source text
  check (size_source in ('model', 'data_sheet', 'same_model', 'guess', 'set', 'confirmed'));
alter table layout_item add column size_note text not null default '' check (char_length(size_note) <= 200);
alter table layout_item add column clear_mm double precision not null default 0
  check (clear_mm >= 0 and clear_mm <= 20000);

create table machine_datasheet (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  machine_id   uuid not null references machine(id) on delete cascade,
  document_id  uuid not null references document(id) on delete cascade,
  width_mm     integer check (width_mm > 0),
  depth_mm     integer check (depth_mm > 0),
  height_mm    integer check (height_mm > 0),
  clear_mm     integer check (clear_mm > 0),
  page         integer not null default 0 check (page >= 0),
  quote        text not null default '' check (char_length(quote) <= 300),
  read_at      timestamptz not null default now(),
  primary key (tenant_id, machine_id, document_id)
);
create index machine_datasheet_machine_idx on machine_datasheet (machine_id);
create index machine_datasheet_document_idx on machine_datasheet (document_id);

alter table machine_datasheet enable row level security;
create policy tenant_isolation on machine_datasheet for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
