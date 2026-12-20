-- 0289 Shift handover that writes itself (brief 289). Additive only; shift_report (0028) is not altered.
--
--  * shift_handover: one handover per line and shift. A draft is built from the shift's own records (stops, HMI alarms,
--    open work orders, fixes captured) by fixed rules (store.handover); every item keeps the id and link of its source.
--    The outgoing lead edits the note and signs; the incoming lead (someone else) acknowledges. Once signed the content
--    is frozen for every role. The summary line is a fixed template over the items; no model writes anything stored here.
-- Tenant RLS like every tenant table. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.

create table shift_handover (
  id                uuid primary key,                             -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  line_id           uuid not null references line(id) on delete cascade,
  shift_name        text not null check (char_length(shift_name) between 1 and 40),
  start_at          timestamptz not null,
  end_at            timestamptz not null,
  status            text not null default 'draft' check (status in ('draft', 'signed', 'acknowledged')),
  items             jsonb not null default '[]'::jsonb,          -- [{kind, rank, text, minutes, safety, source_kind, source_id, href}]
  numbers           jsonb not null default '{}'::jsonb,          -- {stop_count, stop_minutes, open_count, ...} from the records
  lead_note         text check (lead_note is null or char_length(lead_note) <= 4000),
  voice_note        text check (voice_note is null or char_length(voice_note) <= 4000),   -- transcript of a spoken note
  summary           text not null default '' check (char_length(summary) <= 2000),   -- fixed template over `items`; no model
  built_by          uuid references auth.users(id) on delete set null,
  signed_by         uuid references auth.users(id) on delete set null,
  signed_name       text check (signed_name is null or char_length(signed_name) between 1 and 120),
  signed_at         timestamptz,
  acknowledged_by   uuid references auth.users(id) on delete set null,
  acknowledged_name text check (acknowledged_name is null or char_length(acknowledged_name) between 1 and 120),
  acknowledged_at   timestamptz,
  search_text       text not null default '' check (char_length(search_text) <= 20000),
  search_tsv        tsvector generated always as (to_tsvector('english', search_text)) stored,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint shift_handover_window check (end_at > start_at),
  constraint shift_handover_one_per_shift unique (tenant_id, line_id, start_at),
  constraint shift_handover_items_array check (jsonb_typeof(items) = 'array'),
  constraint shift_handover_numbers_object check (jsonb_typeof(numbers) = 'object'),
  constraint shift_handover_signed_has_time check (status = 'draft' or signed_at is not null),
  constraint shift_handover_ack_has_time check (status <> 'acknowledged' or acknowledged_at is not null)
);
create index shift_handover_line_idx on shift_handover (tenant_id, line_id, start_at desc, id);
create index shift_handover_line_fk_idx on shift_handover (line_id);
create index shift_handover_search_idx on shift_handover using gin (search_tsv);
create index shift_handover_built_by_idx on shift_handover (built_by);
create index shift_handover_signed_by_idx on shift_handover (signed_by);
create index shift_handover_ack_by_idx on shift_handover (acknowledged_by);
create index shift_handover_waiting_idx on shift_handover (tenant_id, line_id, signed_at) where status = 'signed';

alter table shift_handover enable row level security;
create policy tenant_isolation on shift_handover for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- A signed handover is a record of the shift: what it says cannot change afterwards, for every role.
create or replace function shift_handover_frozen_after_sign() returns trigger
language plpgsql as $$
begin
  if old.signed_at is not null and (
       new.items is distinct from old.items or new.numbers is distinct from old.numbers or
       new.lead_note is distinct from old.lead_note or new.voice_note is distinct from old.voice_note or
       new.summary is distinct from old.summary or new.start_at is distinct from old.start_at or
       new.end_at is distinct from old.end_at or new.signed_at is distinct from old.signed_at or
       new.signed_by is distinct from old.signed_by) then
    raise exception 'shift_handover is signed: its content cannot change' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger shift_handover_frozen before update on shift_handover
  for each row execute function shift_handover_frozen_after_sign();
