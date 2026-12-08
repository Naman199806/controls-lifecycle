-- 0041 Service bulletins matched to the installed base (brief 108). Additive only.
--
--  * service_bulletin: one OEM service bulletin a company knows about: copied from a published OEM portal
--    bulletin (source 'oem', oem_publication_id set, one copy per company) or added by import / by hand.
--    Names the OEM and model it is for, the part numbers it affects (base catalog numbers, normalized by
--    parser.normalize_catalog_number), the fault codes it fixes (code keys: upper case, letters and digits) and
--    the firmware revision that fixes them. title, summary, https link, severity, published date.
--  * bulletin_match: a bulletin that applies to one machine, found by the nightly job (worker.tasks.bulletins):
--    same OEM and model ('model'), or a device on the machine with an affected part number ('part'). It is the
--    alert shown on the machine ("Bulletin: firmware 2.1 fixes fault F214") until a person acknowledges or
--    dismisses it. One row per bulletin, machine and reason, so a nightly rerun never raises the same alert twice.
-- Read-only toward the plant: a bulletin is something to read; nothing here writes to a PLC, MES or CMMS.

create table service_bulletin (
  id                  uuid primary key,                         -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  source              text not null check (source in ('oem', 'import', 'manual')),
  oem_publication_id  uuid,                                     -- brief 100 publication (no FK: withdrawal keeps history)
  oem                 text not null check (length(oem) between 1 and 200),
  model               text check (length(model) between 1 and 200),
  title               text not null check (length(title) between 1 and 300),
  summary             text check (length(summary) <= 4000),
  action              text check (length(action) <= 2000),
  url                 text check (url ~* '^https://[^\s]+$' and length(url) <= 2000),
  severity            text not null default 'advisory' check (severity in ('info', 'advisory', 'urgent')),
  published_on        date,
  firmware_fix        text check (length(firmware_fix) between 1 and 60),
  part_numbers        text[] not null default '{}' check (cardinality(part_numbers) <= 200),
  fault_codes         text[] not null default '{}' check (cardinality(fault_codes) <= 200),
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint service_bulletin_tenant_id_uniq unique (tenant_id, id),
  constraint service_bulletin_oem_has_publication check (source <> 'oem' or oem_publication_id is not null),
  constraint service_bulletin_targets check (model is not null or cardinality(part_numbers) > 0)
);
create unique index service_bulletin_publication_uniq on service_bulletin (tenant_id, oem_publication_id)
  where oem_publication_id is not null;
create index service_bulletin_list_idx on service_bulletin (tenant_id, id desc);
create index service_bulletin_model_idx on service_bulletin (tenant_id, lower(oem), lower(model));
create index service_bulletin_parts_idx on service_bulletin using gin (part_numbers);
create index service_bulletin_codes_idx on service_bulletin using gin (fault_codes);
create index service_bulletin_created_by_idx on service_bulletin (created_by);

alter table service_bulletin enable row level security;
create policy tenant_isolation on service_bulletin for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table bulletin_match (
  id               uuid primary key,                            -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  bulletin_id      uuid not null,
  machine_id       uuid not null references machine(id) on delete cascade,
  matched_on       text not null check (matched_on in ('model', 'part')),
  catalog_number   text check (length(catalog_number) <= 100),  -- the affected part found on the machine
  device_id        uuid references device(id) on delete set null,
  alert_text       text not null check (length(alert_text) between 1 and 300),
  status           text not null default 'open' check (status in ('open', 'acknowledged', 'dismissed')),
  decided_by       uuid references auth.users(id) on delete set null,
  decided_at       timestamptz,
  created_at       timestamptz not null default now(),
  constraint bulletin_match_bulletin_fk foreign key (tenant_id, bulletin_id)
    references service_bulletin (tenant_id, id) on delete cascade,
  constraint bulletin_match_decided check ((status = 'open') = (decided_at is null)),
  constraint bulletin_match_part_named check (matched_on <> 'part' or catalog_number is not null)
);
create unique index bulletin_match_uniq on bulletin_match (tenant_id, bulletin_id, machine_id, matched_on);
create index bulletin_match_machine_idx on bulletin_match (tenant_id, machine_id, status, id desc);
create index bulletin_match_open_idx on bulletin_match (tenant_id, status, id desc);
create index bulletin_match_bulletin_idx on bulletin_match (bulletin_id);
create index bulletin_match_machine_fk_idx on bulletin_match (machine_id);
create index bulletin_match_device_idx on bulletin_match (device_id);
create index bulletin_match_decided_by_idx on bulletin_match (decided_by);

alter table bulletin_match enable row level security;
create policy tenant_isolation on bulletin_match for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
