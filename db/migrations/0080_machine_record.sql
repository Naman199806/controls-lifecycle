-- 0080 A complete record for every machine (brief 197). Additive only.
--
--  * machine_record: one row per machine with the nameplate (vendor, model, catalog number, serial, year,
--    voltage, controller and firmware), contacts (OEM, integrator, internal owner) and free notes.
--  * machine_record_document: manuals, drawings, wiring, PLC program backup REFERENCE, photos. A link or a free-text
--    reference (a server path, a document id). The file itself is never parsed here and never decides anything.
--  * machine_record_fault_code: code, meaning, usual fix and the source it came from (a manual page, a person).
--  * machine_record_change: who changed what and when (field, old value, new value). Firmware and PLC program
--    changes are also listed by the "What changed" module through this table's `kind`.
-- Read-only toward the plant: every value is typed or imported by a person; nothing is pulled from a PLC.
-- Tenant RLS like every tenant table.

create table machine_record (
  machine_id      uuid primary key references machine(id) on delete cascade,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  vendor          text check (char_length(vendor) <= 120),
  model           text check (char_length(model) <= 120),
  catalog_number  text check (char_length(catalog_number) <= 120),
  serial_number   text check (char_length(serial_number) <= 120),
  year_built      integer check (year_built between 1950 and 2100),
  voltage         text check (char_length(voltage) <= 60),
  controller      text check (char_length(controller) <= 120),
  firmware        text check (char_length(firmware) <= 60),
  contacts        jsonb not null default '[]'::jsonb,
  notes           text check (char_length(notes) <= 4000),
  updated_by_name text check (char_length(updated_by_name) <= 120),
  updated_at      timestamptz not null default now()
);
create index machine_record_tenant_idx on machine_record (tenant_id, machine_id);

create table machine_record_document (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  machine_id  uuid not null references machine(id) on delete cascade,
  kind        text not null check (kind in ('manual', 'drawing', 'wiring', 'plc_backup', 'photo', 'other')),
  title       text not null check (char_length(btrim(title)) between 1 and 200),
  link        text check (char_length(link) <= 2000),
  reference   text check (char_length(reference) <= 500),
  added_by_name text check (char_length(added_by_name) <= 120),
  created_at  timestamptz not null default now(),
  constraint machine_record_document_has_target check (link is not null or reference is not null)
);
create index machine_record_document_machine_idx on machine_record_document (machine_id, id);
create index machine_record_document_tenant_idx on machine_record_document (tenant_id);

create table machine_record_fault_code (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  machine_id  uuid not null references machine(id) on delete cascade,
  code        text not null check (char_length(btrim(code)) between 1 and 80),
  meaning     text not null check (char_length(btrim(meaning)) between 1 and 500),
  usual_fix   text check (char_length(usual_fix) <= 1000),
  source      text check (char_length(source) <= 300),
  created_at  timestamptz not null default now(),
  constraint machine_record_fault_code_uniq unique (machine_id, code)
);
create index machine_record_fault_code_tenant_idx on machine_record_fault_code (tenant_id);

create table machine_record_change (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  machine_id  uuid not null references machine(id) on delete cascade,
  kind        text not null check (kind in ('nameplate', 'firmware', 'plc_program', 'document', 'fault_code', 'contact', 'notes', 'copy')),
  field       text not null check (char_length(field) <= 80),
  old_value   text check (char_length(old_value) <= 500),
  new_value   text check (char_length(new_value) <= 500),
  changed_by_name text check (char_length(changed_by_name) <= 120),
  changed_by  uuid references auth.users(id) on delete set null,
  changed_at  timestamptz not null default now()
);
create index machine_record_change_machine_idx on machine_record_change (machine_id, changed_at desc, id);
create index machine_record_change_tenant_idx on machine_record_change (tenant_id);
create index machine_record_change_by_idx on machine_record_change (changed_by);

alter table machine_record enable row level security;
alter table machine_record_document enable row level security;
alter table machine_record_fault_code enable row level security;
alter table machine_record_change enable row level security;
create policy tenant_isolation on machine_record for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on machine_record_document for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on machine_record_fault_code for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on machine_record_change for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
