-- 0211 Stop reasons entered at the machine (brief 211). Additive only.
--
--  * stop_reason: append-only. One row = "a person gave this reason for this stop (or this part of it)". The newest
--    row per (stop_id, segment) is the reason in force; older rows stay as history. downtime_event is never
--    updated: the original stop (times, PLC fault code, MES text) stays exactly as it arrived.
--    segment 0 = the whole stop, or the part before a split; segment 1 = the part after a split.
--    merge_group ties together the stops one reason was given for in a single "merge" action.
--    client_id is made on the phone: a repeat of the same queued entry (retry after no signal) stores once.
--  * stop_split: a stop with two causes is split at a time; newest row per stop wins, older rows stay.
--  * reason_id / reason_label are copied from the plant's loss tree (213) at the time, so history survives a rename.
-- Tenant RLS like every tenant table. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.

create table stop_reason (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  stop_id       uuid not null references downtime_event(id) on delete cascade,
  segment       smallint not null default 0 check (segment in (0, 1)),
  reason_id     text not null check (char_length(reason_id) between 1 and 80),
  reason_label  text not null check (char_length(reason_label) between 1 and 200),
  source        text not null default 'operator' check (source in ('operator', 'suggestion_confirmed')),
  fault_code    text check (fault_code is null or char_length(fault_code) <= 100),
  note          text check (note is null or char_length(note) <= 500),
  photo_ref     text check (photo_ref is null or char_length(photo_ref) <= 200),
  merge_group   uuid,
  client_id     text check (client_id is null or char_length(client_id) <= 80),
  assigned_by   uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now()
);
create index stop_reason_stop_idx on stop_reason (tenant_id, stop_id, segment, created_at desc);
create unique index stop_reason_client_uidx on stop_reason (tenant_id, client_id) where client_id is not null;

create table stop_split (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  stop_id     uuid not null references downtime_event(id) on delete cascade,
  split_at    timestamptz not null,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now()
);
create index stop_split_stop_idx on stop_split (tenant_id, stop_id, created_at desc);

alter table stop_reason enable row level security;
create policy tenant_isolation on stop_reason for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table stop_split enable row level security;
create policy tenant_isolation on stop_split for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
