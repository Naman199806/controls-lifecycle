-- 0050 Failure-code map and machine aliases (brief 118: no cleanup needed). Additive only.
--
--  * failure_code_map: the plant's own failure codes, learned from free-text work orders. A pattern (the
--    normalised words a description must contain, as rules.repeat_faults writes them) maps to a code.
--    source suggested -> confirmed: rules.repeat_faults suggests an entry from repeat description groups,
--    with the work orders it rests on (evidence_ids); only a person's confirmation (confirmed_by,
--    confirmed_at) makes the rules apply it. One entry per pattern per tenant.
--  * machine_alias: a raw machine name as the CMMS writes it ("Rbt 4 cell") confirmed by a person as one
--    machine of a line. Saved under its normalised form (parser.messy.normalise_machine_name) and reused on
--    every later upload, so nobody answers the same question twice. One machine per spelling per line.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table failure_code_map (
  id            uuid primary key,                                  -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  pattern       text not null check (pattern ~ '^[a-z0-9]+( [a-z0-9]+){0,11}$'),
  code          text not null check (code ~ '^[A-Z0-9][A-Z0-9._/-]{0,39}$'),
  label         text check (label is null or char_length(label) between 1 and 200),
  source        text not null default 'suggested' check (source in ('suggested', 'confirmed')),
  occurrences   integer not null default 0 check (occurrences >= 0),
  evidence_ids  text[] not null default '{}' check (cardinality(evidence_ids) <= 200),
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  confirmed_by  uuid references auth.users(id) on delete set null,
  confirmed_at  timestamptz,
  constraint failure_code_map_confirmed check ((source = 'confirmed') = (confirmed_at is not null)),
  constraint failure_code_map_pattern_uniq unique (tenant_id, pattern)
);
create index failure_code_map_source_idx on failure_code_map (tenant_id, source, id);
create index failure_code_map_created_by_idx on failure_code_map (created_by);
create index failure_code_map_confirmed_by_idx on failure_code_map (confirmed_by);

alter table failure_code_map enable row level security;
create policy tenant_isolation on failure_code_map for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table machine_alias (
  id            uuid primary key,                                  -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  line_id       uuid not null references line(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  raw_name      text not null check (char_length(btrim(raw_name)) between 1 and 200),
  normalised    text not null check (char_length(normalised) between 1 and 200),
  confirmed_by  uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  constraint machine_alias_line_uniq unique (tenant_id, line_id, normalised)
);
create index machine_alias_machine_idx on machine_alias (machine_id);
create index machine_alias_line_idx on machine_alias (line_id, id);
create index machine_alias_confirmed_by_idx on machine_alias (confirmed_by);

alter table machine_alias enable row level security;
create policy tenant_isolation on machine_alias for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
