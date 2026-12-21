-- 0302 Collector fleet (brief 302): update, configure and diagnose a collector without visiting the plant. Additive only.
--
--  * fleet_collector: one row per installed collector (tenant + site name), filled by its own outbound check-ins:
--    version, update ring, applied config version, what the last update did.
--  * fleet_config: every version of the cloud config (tag map, read settings, blocked windows). Never edited; a revert
--    is a new version copying an old one.
--  * fleet_diagnostics: a bundle someone asked for. Redacted on the plant PC and again by the API; kept 30 days.
--  * collector_release: signed release manifests, the same for every tenant. Stage canary -> all, or halted.
--    Members may read them (they are signed, not secret); only the service role (Racklore staff) writes.
-- Read-only toward plant systems: nothing here is written to a PLC, MES or CMMS, and no setting enables a write.

create table fleet_collector (
  id                     uuid primary key,
  tenant_id              uuid not null references tenant(id) on delete cascade,
  site                   text not null check (char_length(site) between 1 and 80),
  version                text not null default '' check (char_length(version) <= 40),
  ring                   text not null default 'stable' check (ring in ('canary', 'stable')),
  applied_config_version integer not null default 0 check (applied_config_version >= 0),
  config_error           text check (char_length(config_error) <= 300),
  update_status          text check (update_status in ('updated', 'rolled_back', 'failed')),
  update_version         text check (char_length(update_version) <= 40),
  update_detail          text check (char_length(update_detail) <= 300),
  failed_versions        jsonb not null default '[]'::jsonb check (jsonb_typeof(failed_versions) = 'array'),
  last_checkin_at        timestamptz not null default now(),
  created_at             timestamptz not null default now(),
  constraint fleet_collector_site_once unique (tenant_id, site),
  constraint fleet_collector_tenant_id unique (tenant_id, id)
);

create table fleet_config (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  collector_id  uuid not null,
  version       integer not null check (version >= 1),
  document      jsonb not null check (jsonb_typeof(document) = 'object'),
  note          text not null default '' check (char_length(note) <= 300),
  reverted_from integer check (reverted_from >= 1),
  created_by    uuid,
  created_at    timestamptz not null default now(),
  constraint fleet_config_version_once unique (collector_id, version),
  foreign key (tenant_id, collector_id) references fleet_collector (tenant_id, id) on delete cascade
);
create index fleet_config_tenant_idx on fleet_config (tenant_id, collector_id);

create table fleet_diagnostics (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  collector_id  uuid not null,
  requested_by  uuid,
  requested_at  timestamptz not null default now(),
  received_at   timestamptz,
  expires_at    timestamptz not null,
  bundle        jsonb,
  foreign key (tenant_id, collector_id) references fleet_collector (tenant_id, id) on delete cascade
);
create index fleet_diagnostics_tenant_idx on fleet_diagnostics (tenant_id, collector_id, requested_at desc);
create index fleet_diagnostics_expiry_idx on fleet_diagnostics (expires_at);

create table collector_release (
  version      text primary key check (char_length(version) <= 40),
  manifest     text not null check (char_length(manifest) <= 16384),
  signature    text not null check (char_length(signature) <= 200),
  stage        text not null default 'canary' check (stage in ('canary', 'all', 'halted')),
  published_at timestamptz not null default now()
);

alter table fleet_collector enable row level security;
alter table fleet_config enable row level security;
alter table fleet_diagnostics enable row level security;
alter table collector_release enable row level security;
create policy tenant_isolation on fleet_collector for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on fleet_config for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on fleet_diagnostics for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy release_read on collector_release for select to authenticated using (true);
