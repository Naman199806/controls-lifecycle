-- 0017 Fault-code library (brief 73). Additive only.
--
--  * fault_code: one confirmed alarm / fault row read from an OEM manual: the code as printed, its
--    meaning, causes and remedy, and the manual page and quoted line(s) it came from. A row links a
--    machine, a model (oem + model, so every machine of that model shares the manual's codes), or both.
--  * Rows reach this table only when a person confirms an ``extraction`` proposal
--    (source_kind 'manual_pdf', target_table 'fault_code'); extraction_id records which one.
--  * Read-only toward plant systems: nothing here is written to a controller.
--  * Tenant table with the usual RLS policy.

create table fault_code (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references tenant(id) on delete cascade,
  machine_id          uuid references machine(id) on delete cascade,
  oem                 text check (oem is null or char_length(oem) between 1 and 200),
  model               text check (model is null or char_length(model) between 1 and 200),
  code                text not null check (char_length(code) between 1 and 40),
  code_key            text not null check (code_key ~ '^[A-Z0-9]{1,40}$'),   -- parser normalize_fault_code
  meaning             text check (meaning is null or char_length(meaning) <= 1000),
  causes              text[] not null default '{}' check (cardinality(causes) <= 20),
  remedy              text check (remedy is null or char_length(remedy) <= 2000),
  source_document_id  uuid references document(id) on delete set null,
  page                integer not null check (page >= 1),
  line                integer check (line is null or line >= 1),
  quote               text not null check (char_length(quote) between 1 and 4000),
  origin              text not null check (origin in ('rule', 'ai')),
  extraction_id       uuid references extraction(id) on delete set null,
  confirmed_by        uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  constraint fault_code_links_machine_or_model check (machine_id is not null or model is not null),
  constraint fault_code_has_text check (meaning is not null or remedy is not null or cardinality(causes) > 0)
);

create index fault_code_machine_idx on fault_code (tenant_id, machine_id, code_key);
create index fault_code_model_idx on fault_code (tenant_id, lower(model), code_key) where model is not null;
create unique index fault_code_extraction_uidx on fault_code (extraction_id) where extraction_id is not null;
create index fault_code_machine_fk_idx on fault_code (machine_id);
create index fault_code_document_idx on fault_code (source_document_id);
create index fault_code_confirmed_by_idx on fault_code (confirmed_by);

alter table fault_code enable row level security;
create policy tenant_isolation on fault_code for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
