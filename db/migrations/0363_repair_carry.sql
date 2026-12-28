-- 0363 Nothing forgotten at shift change (brief 359). Additive only.
--
--  * repair_answer: one tap when a fix is saved, "lasting or temporary". No row = "not said". A temporary repair stays
--    open until a person says what lasting fix replaced it, or that it is accepted as it is, with a name and a reason.
--    A temporary answer can never be turned into "lasting", and a closed one never changes.
--  * handover_carry: what a handover carries beside its own content: the safety answer, the (at most three) things for
--    the first hour, and, once signed, the whole view as it was signed. A frozen row never changes.
-- Tenant tables with RLS. Read-only toward plant systems.

create table repair_answer (
  id             uuid primary key,                               -- UUIDv7 from the app
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid references line(id) on delete cascade,
  machine_id     uuid references machine(id) on delete set null,
  source_kind    text not null check (source_kind = any (array['ticket', 'incident'])),
  source_id      uuid not null,
  answer         text not null check (answer in ('lasting', 'temporary')),
  what           text not null check (char_length(what) between 1 and 400),     -- copied when answered
  machine_name   text check (machine_name is null or char_length(machine_name) <= 200),
  answered_by    uuid references auth.users(id) on delete set null,
  answered_name  text not null default '' check (char_length(answered_name) <= 120),
  answered_at    timestamptz not null default now(),
  closed_how     text check (closed_how in ('replaced', 'accepted')),
  closed_reason  text check (closed_reason is null or char_length(closed_reason) between 1 and 500),
  closed_name    text check (closed_name is null or char_length(closed_name) between 1 and 120),
  closed_by      uuid references auth.users(id) on delete set null,
  closed_at      timestamptz,
  unique (tenant_id, source_kind, source_id),
  constraint repair_answer_closed_whole check (
    (closed_at is null and closed_how is null and closed_reason is null and closed_name is null) or
    (closed_at is not null and closed_how is not null and closed_reason is not null and closed_name is not null)),
  constraint repair_answer_only_temporary_closes check (closed_at is null or answer = 'temporary')
);
create index repair_answer_open_idx on repair_answer (tenant_id, line_id, answered_at) where answer = 'temporary' and closed_at is null;
create index repair_answer_machine_idx on repair_answer (machine_id);
create index repair_answer_line_idx on repair_answer (line_id);
create index repair_answer_answered_by_idx on repair_answer (answered_by);
create index repair_answer_closed_by_idx on repair_answer (closed_by);

alter table repair_answer enable row level security;
create policy tenant_isolation on repair_answer for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- The row copies the repair's words, so a restricted ticket's repair is hidden like the ticket (0074, 0220).
create policy restricted_visibility on repair_answer as restrictive for select to authenticated
  using (source_kind <> 'ticket' or source_id not in (select my_hidden_ticket_ids()));

create or replace function repair_answer_keeps_temporary() returns trigger
language plpgsql set search_path = '' as $$
begin
  if old.closed_at is not null and (
       new.answer is distinct from old.answer or new.closed_how is distinct from old.closed_how or
       new.closed_reason is distinct from old.closed_reason or new.closed_name is distinct from old.closed_name or
       new.closed_at is distinct from old.closed_at) then
    raise exception 'repair_answer is closed: it cannot change' using errcode = 'P0001';
  end if;
  if old.answer = 'temporary' and new.answer <> 'temporary' then
    raise exception 'a temporary repair is closed by a person, never turned into lasting' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger repair_answer_keeps before update on repair_answer
  for each row execute function repair_answer_keeps_temporary();

create table handover_carry (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  handover_kind  text not null check (handover_kind in ('report', 'handover')),   -- shift_report | shift_handover
  handover_id    uuid not null,
  line_id        uuid not null references line(id) on delete cascade,
  safety_none    boolean,                                        -- true = "none reported", chosen by a person
  safety_note    text check (safety_note is null or char_length(safety_note) between 1 and 1000),
  safety_name    text check (safety_name is null or char_length(safety_name) <= 120),
  picks          jsonb not null default '[]'::jsonb,             -- [{ref, text, who}] for the first hour
  snapshot       jsonb,                                          -- the view as it was signed
  frozen_at      timestamptz,
  updated_at     timestamptz not null default now(),
  primary key (tenant_id, handover_kind, handover_id),
  constraint handover_carry_picks_three check (jsonb_typeof(picks) = 'array' and jsonb_array_length(picks) <= 3),
  constraint handover_carry_frozen_has_view check (frozen_at is null or snapshot is not null)
);
create index handover_carry_line_idx on handover_carry (line_id);

alter table handover_carry enable row level security;
create policy tenant_isolation on handover_carry for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create or replace function handover_carry_frozen() returns trigger
language plpgsql set search_path = '' as $$
begin
  if old.frozen_at is not null then
    raise exception 'handover_carry is signed: it cannot change' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger handover_carry_frozen_trg before update on handover_carry
  for each row execute function handover_carry_frozen();
