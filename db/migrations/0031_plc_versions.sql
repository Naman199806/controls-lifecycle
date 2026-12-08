-- 0031 PLC change tracking (brief 97). Additive only.
--
--  * plc_version: every PLC program export imported for a machine (an L5X upload, a collector folder-watcher
--    re-upload, or a sync from the machine's earlier imports). One row per tenant, machine and file hash
--    (the same file imported twice is one version). It points at the stored file (document) and keeps who
--    imported it, when, from where, and a note ("changed jam timer after Tuesday's stops").
--  * plc_change: the diff between two versions of one machine, kept as a summary JSON (counts, changed
--    rungs with before/after text, tags, modules, alarm bits) so the timeline does not re-read both files.
--  * plc_change_link: a diff attached as evidence to an incident (brief 88) or a 3D/8D report (brief 89).
-- Read-only toward plant systems: versions come from exported files only; nothing here talks to a PLC.

create table plc_version (
  id               uuid primary key,                                   -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  document_id      uuid references document(id) on delete set null,
  sha256           text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  filename         text check (filename is null or char_length(filename) <= 255),
  controller_name  text check (controller_name is null or char_length(controller_name) <= 200),
  source           text not null default 'upload' check (source in ('upload', 'collector', 'sync')),
  note             text check (note is null or char_length(note) <= 1000),
  counts           jsonb not null default '{}'::jsonb,                 -- rungs, tags, modules in this version
  imported_by      uuid references auth.users(id) on delete set null,
  imported_at      timestamptz not null default now(),
  created_at       timestamptz not null default now(),
  constraint plc_version_hash_uniq unique (tenant_id, machine_id, sha256)
);
create index plc_version_machine_idx on plc_version (machine_id, imported_at desc, id desc);
create index plc_version_document_idx on plc_version (document_id);
create index plc_version_imported_by_idx on plc_version (imported_by);

alter table plc_version enable row level security;
create policy tenant_isolation on plc_version for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table plc_change (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  from_version_id  uuid not null references plc_version(id) on delete cascade,
  to_version_id    uuid not null references plc_version(id) on delete cascade,
  summary          jsonb not null default '{}'::jsonb,
  created_at       timestamptz not null default now(),
  constraint plc_change_pair_uniq unique (tenant_id, from_version_id, to_version_id),
  check (from_version_id <> to_version_id),
  check (octet_length(summary::text) <= 2000000)
);
create index plc_change_machine_idx on plc_change (machine_id, created_at desc);
create index plc_change_from_idx on plc_change (from_version_id);
create index plc_change_to_idx on plc_change (to_version_id);

alter table plc_change enable row level security;
create policy tenant_isolation on plc_change for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table plc_change_link (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  change_id          uuid not null references plc_change(id) on delete cascade,
  incident_id        uuid references incident(id) on delete cascade,
  problem_report_id  uuid references problem_report(id) on delete cascade,
  note               text check (note is null or char_length(note) <= 1000),
  created_by         uuid references auth.users(id) on delete set null,
  created_at         timestamptz not null default now(),
  check ((incident_id is null) <> (problem_report_id is null))
);
create unique index plc_change_link_incident_uidx on plc_change_link (change_id, incident_id)
  where incident_id is not null;
create unique index plc_change_link_report_uidx on plc_change_link (change_id, problem_report_id)
  where problem_report_id is not null;
create index plc_change_link_incident_idx on plc_change_link (incident_id);
create index plc_change_link_report_idx on plc_change_link (problem_report_id);
create index plc_change_link_created_by_idx on plc_change_link (created_by);

alter table plc_change_link enable row level security;
create policy tenant_isolation on plc_change_link for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
