-- 0043 Floor app: QR labels on machines and work logged at the machine (brief 110). Additive only.
--
--  * machine_tag: one printed QR label of a machine. The label carries a random token (never an id), so the URL
--    on the sticker says nothing about the plant. At most one live (not revoked) tag per machine; revoking a
--    lost or damaged label makes its token resolve to nothing, and the next print issues a new token.
--    printed_at is the last time the label went onto a sheet.
--  * floor_log: work logged at the machine from the floor app (note, voice note as text, photo, parts used, time
--    on job). Logs are made on the phone and may be queued offline for hours: client_id is the phone's id for the
--    entry and content_hash the hash of what it says. The same (client_id, content) sent again is a duplicate;
--    the same client_id with different content is a conflict and is kept as a second row pointing at the first
--    (conflict_of), never overwriting it.
--  * Parts used decrement nothing: they are a proposed stock change (stock_status 'proposed') that a person
--    accepts or rejects in review. Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table machine_tag (
  id           uuid primary key,                               -- UUIDv7 from the app
  tenant_id    uuid not null references tenant(id) on delete cascade,
  machine_id   uuid not null references machine(id) on delete cascade,
  token        text not null check (token ~ '^[A-Za-z0-9_-]{22,64}$'),
  printed_at   timestamptz,
  revoked      boolean not null default false,
  revoked_at   timestamptz,
  revoked_by   uuid references auth.users(id) on delete set null,
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  constraint machine_tag_token_uniq unique (token),
  constraint machine_tag_tenant_id_uniq unique (tenant_id, id),
  constraint machine_tag_revoked_time check (not revoked or revoked_at is not null)
);
create unique index machine_tag_one_live on machine_tag (machine_id) where not revoked;
create index machine_tag_machine_idx on machine_tag (tenant_id, machine_id, id);
create index machine_tag_revoked_by_idx on machine_tag (revoked_by);
create index machine_tag_created_by_idx on machine_tag (created_by);

alter table machine_tag enable row level security;
create policy tenant_isolation on machine_tag for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table floor_log (
  id                uuid primary key,                          -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  machine_id        uuid not null references machine(id) on delete cascade,
  client_id         uuid not null,                             -- made on the phone (idempotency key)
  content_hash      text not null check (content_hash ~ '^[0-9a-f]{64}$'),
  conflict_of       uuid,                                      -- first row with this client_id, when content differs
  tag_id            uuid,                                      -- the label scanned, if any (no FK: history stays)
  note              text check (length(note) <= 4000),
  voice_text        text check (length(voice_text) <= 4000),   -- speech turned into text on the phone
  photo_ref         text check (length(photo_ref) <= 200),     -- object storage ref (jobqueue DocumentStore)
  photo_media_type  text check (photo_media_type in ('image/png', 'image/jpeg', 'image/webp')),
  photo_caption     text check (length(photo_caption) <= 500),
  parts_used        jsonb not null default '[]'::jsonb,        -- [{catalog_number, series, quantity}]
  minutes           integer check (minutes between 0 and 1440),
  started_at        timestamptz,
  logged_at         timestamptz not null,                      -- when the person logged it (phone clock)
  stock_status      text not null default 'none' check (stock_status in ('none', 'proposed', 'accepted', 'rejected')),
  stock_note        text check (length(stock_note) <= 500),
  stock_decided_by  uuid references auth.users(id) on delete set null,
  stock_decided_at  timestamptz,
  logged_by         uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now(),
  constraint floor_log_tenant_id_uniq unique (tenant_id, id),
  constraint floor_log_client_content_uniq unique (tenant_id, client_id, content_hash),
  constraint floor_log_parts_array check (jsonb_typeof(parts_used) = 'array'),
  constraint floor_log_has_content check (
    note is not null or voice_text is not null or photo_ref is not null or minutes is not null
    or jsonb_array_length(parts_used) > 0),
  constraint floor_log_photo_typed check (photo_ref is null or photo_media_type is not null),
  constraint floor_log_stock_decided check (stock_status in ('none', 'proposed') or stock_decided_at is not null),
  foreign key (tenant_id, conflict_of) references floor_log (tenant_id, id) on delete set null (conflict_of)
);
create index floor_log_machine_idx on floor_log (tenant_id, machine_id, logged_at desc);
create index floor_log_machine_fk_idx on floor_log (machine_id);
create index floor_log_client_idx on floor_log (tenant_id, client_id);
create index floor_log_conflict_idx on floor_log (tenant_id, conflict_of) where conflict_of is not null;
create index floor_log_stock_idx on floor_log (tenant_id, stock_status, id) where stock_status = 'proposed';
create index floor_log_logged_by_idx on floor_log (logged_by);
create index floor_log_stock_decided_by_idx on floor_log (stock_decided_by);

alter table floor_log enable row level security;
create policy tenant_isolation on floor_log for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
