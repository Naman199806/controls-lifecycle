-- 0039 Engineering library and machine knowledge (brief 106). Additive only.
--
--  * library_item: one controlled document of a line or a machine (maintenance, design, fixture, drawing, FMEA, DOE,
--    procedure, other) with tags. scope 'line' | 'machine' and scope_id say whose it is; line_id is always set (the
--    line library lists everything on the line) and machine_id links it to a machine. A brief 83 CAD part is linked
--    by cad_part_id, never copied. current_revision_id is the released revision (null until one is released).
--  * library_revision: one revision of an item (label A, B, C or 1.0, 1.1 ...), either a file (bytes in object
--    storage under file_ref, with name, type, size, hash) or a structured body (JSON). Status draft -> released ->
--    superseded: releasing a revision needs a named approver and supersedes the previously released one; a new
--    draft supersedes an older unreleased draft. At most one released revision per item.
--  * fmea + fmea_row: PFMEA / DFMEA / equipment FMEA documents with their rows (rules.fmea.FmeaRow JSON plus the
--    ratings, RPN and AP computed by rules.fmea). Revisions like documents: family_id groups the revisions of one
--    FMEA, a new revision copies the rows, releasing one supersedes the previously released revision.
--  * doe_study: a designed experiment: factors, responses, the design (rules.doe.Design), results per run and the
--    analysis (rules.doe.Analysis) as JSON; linked to the machine whose process parameters it varies.
--  * machine_note: the editable knowledge page of a machine, one row per saved version of a section (overview,
--    known issues, settings, tips, contacts). The highest version is current; restoring writes a new version.
--    Insert-only from the app, so history is never lost.
--  * knowledge_suggestion: an AI-proposed addition to a section, citing incidents, 8D reports or work orders. A
--    person accepts (as is or edited) or rejects it; nothing is written to the page without that decision.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table library_item (
  id                   uuid primary key,                       -- UUIDv7 from the app
  tenant_id            uuid not null references tenant(id) on delete cascade,
  scope                text not null check (scope in ('line', 'machine')),
  scope_id             uuid not null,
  line_id              uuid not null references line(id) on delete cascade,
  machine_id           uuid references machine(id) on delete set null,
  kind                 text not null check (kind in ('maintenance', 'design', 'fixture', 'drawing', 'fmea', 'doe',
                                                     'procedure', 'other')),
  title                text not null check (length(title) between 1 and 300),
  description          text check (length(description) <= 2000),
  tags                 text[] not null default '{}' check (cardinality(tags) <= 20),
  rev_scheme           text not null default 'letter' check (rev_scheme in ('letter', 'number')),
  cad_part_id          uuid,                                   -- brief 83 CAD part, linked (no FK: history stays)
  current_revision_id  uuid,
  created_by           uuid references auth.users(id) on delete set null,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  constraint library_item_tenant_id_uniq unique (tenant_id, id),
  constraint library_item_scope_matches check (
    (scope = 'line' and scope_id = line_id) or (scope = 'machine' and machine_id is not null and scope_id = machine_id))
);
create index library_item_line_idx on library_item (tenant_id, line_id, id);
create index library_item_line_fk_idx on library_item (line_id);
create index library_item_machine_idx on library_item (machine_id);
create index library_item_kind_idx on library_item (tenant_id, line_id, kind);
create index library_item_cad_idx on library_item (tenant_id, cad_part_id) where cad_part_id is not null;
create index library_item_created_by_idx on library_item (created_by);

alter table library_item enable row level security;
create policy tenant_isolation on library_item for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table library_revision (
  id              uuid primary key,                            -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  item_id         uuid not null,
  label           text not null check (length(label) between 1 and 20),
  file_ref        text check (length(file_ref) <= 200),         -- object storage ref (jobqueue DocumentStore)
  filename        text check (length(filename) <= 255),
  media_type      text check (length(media_type) <= 120),
  size_bytes      bigint check (size_bytes >= 0),
  sha256          text check (sha256 ~ '^[0-9a-f]{64}$'),
  body            jsonb,                                       -- structured content instead of a file
  change_note     text check (length(change_note) <= 2000),
  status          text not null default 'draft' check (status in ('draft', 'released', 'superseded')),
  approver_name   text check (length(approver_name) between 1 and 120),
  released_by     uuid references auth.users(id) on delete set null,
  released_at     timestamptz,
  superseded_at   timestamptz,
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  constraint library_revision_tenant_id_uniq unique (tenant_id, id),
  constraint library_revision_label_uniq unique (tenant_id, item_id, label),
  constraint library_revision_has_content check (file_ref is not null or body is not null),
  constraint library_revision_released_named check (
    status = 'draft' or (approver_name is not null and released_at is not null) or superseded_at is not null),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's item
  foreign key (tenant_id, item_id) references library_item (tenant_id, id) on delete cascade
);
create index library_revision_item_idx on library_revision (tenant_id, item_id, id);
create unique index library_revision_one_released on library_revision (item_id) where status = 'released';
create index library_revision_released_by_idx on library_revision (released_by);
create index library_revision_created_by_idx on library_revision (created_by);

alter table library_revision enable row level security;
create policy tenant_isolation on library_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table fmea (
  id              uuid primary key,                            -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  family_id       uuid not null,                               -- the first revision's id; groups the revisions
  line_id         uuid not null references line(id) on delete cascade,
  machine_id      uuid references machine(id) on delete set null,
  type            text not null check (type in ('pfmea', 'dfmea', 'efmea')),
  title           text not null check (length(title) between 1 and 300),
  revision        text not null check (length(revision) between 1 and 20),
  status          text not null default 'draft' check (status in ('draft', 'released', 'superseded')),
  change_note     text check (length(change_note) <= 2000),
  approver_name   text check (length(approver_name) between 1 and 120),
  released_by     uuid references auth.users(id) on delete set null,
  released_at     timestamptz,
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint fmea_tenant_id_uniq unique (tenant_id, id),
  constraint fmea_family_revision_uniq unique (tenant_id, family_id, revision),
  constraint fmea_released_named check (status <> 'released' or (approver_name is not null and released_at is not null))
);
create index fmea_line_idx on fmea (tenant_id, line_id, id);
create index fmea_line_fk_idx on fmea (line_id);
create index fmea_machine_idx on fmea (machine_id);
create index fmea_family_idx on fmea (tenant_id, family_id);
create unique index fmea_one_released on fmea (tenant_id, family_id) where status = 'released';
create index fmea_released_by_idx on fmea (released_by);
create index fmea_created_by_idx on fmea (created_by);

alter table fmea enable row level security;
create policy tenant_isolation on fmea for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table fmea_row (
  id                    uuid primary key,                      -- UUIDv7 from the app
  tenant_id             uuid not null references tenant(id) on delete cascade,
  fmea_id               uuid not null,
  position              integer not null check (position >= 0),
  data                  jsonb not null,                        -- rules.fmea.FmeaRow
  severity              smallint check (severity between 1 and 10),
  occurrence            smallint check (occurrence between 1 and 10),
  detection             smallint check (detection between 1 and 10),
  rpn                   smallint check (rpn between 1 and 1000),
  ap                    text check (ap in ('H', 'M', 'L')),
  source_pfmea_item_id  uuid,                                  -- a brief 94 data-driven proposal it was accepted from
  constraint fmea_row_position_uniq unique (tenant_id, fmea_id, position),
  constraint fmea_row_data_object check (jsonb_typeof(data) = 'object'),
  foreign key (tenant_id, fmea_id) references fmea (tenant_id, id) on delete cascade
);
create index fmea_row_fmea_idx on fmea_row (tenant_id, fmea_id, position);

alter table fmea_row enable row level security;
create policy tenant_isolation on fmea_row for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table doe_study (
  id                uuid primary key,                          -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  line_id           uuid not null references line(id) on delete cascade,
  machine_id        uuid references machine(id) on delete set null,
  title             text not null check (length(title) between 1 and 300),
  objective         text check (length(objective) <= 2000),
  factors           jsonb not null,                            -- [rules.doe.Factor]
  responses         jsonb not null,                            -- [{name, unit, goal, target}]
  design            jsonb not null,                            -- rules.doe.Design (levels, runs, run order, seed)
  results           jsonb not null default '{}'::jsonb,        -- {response: {std_order: [values]}}
  analysis          jsonb,                                     -- {response: rules.doe.Analysis}
  status            text not null default 'designed' check (status in ('designed', 'running', 'analysed')),
  created_by        uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint doe_study_tenant_id_uniq unique (tenant_id, id),
  constraint doe_study_factors_array check (jsonb_typeof(factors) = 'array'),
  constraint doe_study_responses_array check (jsonb_typeof(responses) = 'array'),
  constraint doe_study_results_object check (jsonb_typeof(results) = 'object')
);
create index doe_study_line_idx on doe_study (tenant_id, line_id, id);
create index doe_study_line_fk_idx on doe_study (line_id);
create index doe_study_machine_idx on doe_study (machine_id);
create index doe_study_created_by_idx on doe_study (created_by);

alter table doe_study enable row level security;
create policy tenant_isolation on doe_study for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table machine_note (
  id               uuid primary key,                           -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  section          text not null check (section in ('overview', 'known_issues', 'settings', 'tips', 'contacts')),
  body             text not null default '' check (length(body) <= 50000),   -- markdown
  version          integer not null check (version >= 1),
  note             text check (length(note) <= 500),           -- what changed
  restored_from    integer check (restored_from >= 1),
  suggestion_id    uuid,                                       -- the accepted AI suggestion, when it came from one
  edited_by        uuid references auth.users(id) on delete set null,
  edited_at        timestamptz not null default now(),
  constraint machine_note_version_uniq unique (tenant_id, machine_id, section, version)
);
create index machine_note_machine_idx on machine_note (machine_id);
create index machine_note_edited_by_idx on machine_note (edited_by);

alter table machine_note enable row level security;
create policy tenant_isolation on machine_note for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table knowledge_suggestion (
  id            uuid primary key,                              -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  section       text not null check (section in ('overview', 'known_issues', 'settings', 'tips', 'contacts')),
  text          text not null check (length(text) between 1 and 2000),
  cites         jsonb not null default '[]'::jsonb,            -- [{kind: incident|report|work_order, id, label}]
  status        text not null default 'proposed' check (status in ('proposed', 'accepted', 'rejected')),
  accepted_text text check (length(accepted_text) <= 2000),    -- what the person kept (edited or as is)
  model         text check (length(model) <= 200),
  source_key    text not null check (length(source_key) <= 200), -- dedupe: the same source is not proposed twice
  decided_by    uuid references auth.users(id) on delete set null,
  decided_at    timestamptz,
  created_at    timestamptz not null default now(),
  constraint knowledge_suggestion_cites_array check (jsonb_typeof(cites) = 'array'),
  constraint knowledge_suggestion_source_uniq unique (tenant_id, machine_id, source_key),
  constraint knowledge_suggestion_decided check (status = 'proposed' or decided_at is not null)
);
create index knowledge_suggestion_machine_idx on knowledge_suggestion (tenant_id, machine_id, status);
create index knowledge_suggestion_machine_fk_idx on knowledge_suggestion (machine_id);
create index knowledge_suggestion_decided_by_idx on knowledge_suggestion (decided_by);

alter table knowledge_suggestion enable row level security;
create policy tenant_isolation on knowledge_suggestion for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
