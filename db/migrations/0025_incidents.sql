-- 0025 Incident timeline: one shared troubleshooting record per breakdown (brief 88). Additive only.
--
--  * incident: one breakdown of one machine (its line copied for cheap filtering): title, status
--    open | monitoring | resolved | closed, severity 1 (line down) .. 4 (minor), the fault code, when it
--    started / was resolved / closed, an optional link to the MES downtime_event it came from (brief 75),
--    who opened it and who owns it now, the current summary text and "what fixed it" (required to resolve).
--    search_text (title, fault code, fix, summary and the event texts) is filled in by the app when the
--    incident is resolved; search_tsv (generated) makes resolved incidents searchable with Postgres
--    full-text ("Seen before"). No embeddings.
--  * incident_event: the timeline. Append-only: a trigger refuses every UPDATE and every direct DELETE
--    (cascades from a deleted incident or tenant still work). A correction is a new event whose
--    `corrects` names the old one. ts is server time unless a person backdates it, which needs a reason
--    (backdate_reason) and shows as backdated.
--  * incident_action: containment | corrective | preventive items with owner, due date and status
--    open | done | cancelled. An open containment item can be explicitly deferred at close (reason kept).
--    An item can become a work order in this app's own work_order table (source_format 'incident').
--  * incident_summary: every summary version, AI or a person's edit, with the event ids each line cites.
--    Kept forever; incident.summary is the text of the latest one.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS. Tenant tables with RLS;
-- child rows carry (tenant_id, incident_id) FKs so a row can never point at another tenant's incident.

create table incident (
  id                 uuid primary key,                          -- UUIDv7 from the app
  tenant_id          uuid not null references tenant(id) on delete cascade,
  machine_id         uuid references machine(id) on delete set null,
  line_id            uuid references line(id) on delete set null,
  title              text not null check (char_length(title) between 1 and 200),
  status             text not null default 'open' check (status in ('open', 'monitoring', 'resolved', 'closed')),
  severity           smallint not null default 2 check (severity between 1 and 4),
  fault_code         text check (fault_code is null or char_length(fault_code) between 1 and 40),
  started_at         timestamptz not null,
  resolved_at        timestamptz,
  closed_at          timestamptz,
  downtime_event_id  uuid references downtime_event(id) on delete set null,
  opened_by          uuid references auth.users(id) on delete set null,
  owner_id           uuid references auth.users(id) on delete set null,
  summary            text check (summary is null or char_length(summary) <= 8000),
  fix_text           text check (fix_text is null or char_length(fix_text) <= 2000),
  search_text        text check (search_text is null or char_length(search_text) <= 20000),
  search_tsv         tsvector generated always as (to_tsvector('english', coalesce(search_text, ''))) stored,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  constraint incident_tenant_id_uniq unique (tenant_id, id),   -- target of tenant-scoped FKs
  constraint incident_resolved_has_fix check (status not in ('resolved', 'closed') or
                                              (resolved_at is not null and fix_text is not null)),
  constraint incident_closed_has_time check (status <> 'closed' or closed_at is not null)
);
create index incident_tenant_idx on incident (tenant_id, id);
create index incident_open_idx on incident (tenant_id, status, id) where status in ('open', 'monitoring');
create index incident_machine_idx on incident (machine_id, id);
create index incident_line_idx on incident (line_id);
create index incident_downtime_idx on incident (downtime_event_id);
create index incident_opened_by_idx on incident (opened_by);
create index incident_owner_idx on incident (owner_id);
create index incident_fault_idx on incident (tenant_id, upper(fault_code)) where fault_code is not null;
create index incident_search_idx on incident using gin (search_tsv);

alter table incident enable row level security;
create policy tenant_isolation on incident for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table incident_event (
  id               uuid primary key,                            -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  incident_id      uuid not null,
  ts               timestamptz not null default now(),
  author_id        uuid references auth.users(id) on delete set null,
  kind             text not null check (kind in ('note', 'observation', 'action', 'check', 'part_used', 'handover',
                                                 'status_change', 'measurement', 'photo', 'ai_suggestion')),
  text             text not null default '' check (char_length(text) <= 4000),
  result           text check (result is null or result in ('worked', 'did_not_work', 'partial')),
  data             jsonb not null default '{}'::jsonb,
  corrects         uuid references incident_event(id),          -- no "set null": that would be an UPDATE
  backdate_reason  text check (backdate_reason is null or char_length(backdate_reason) between 1 and 500),
  created_at       timestamptz not null default now(),
  constraint incident_event_data_object check (jsonb_typeof(data) = 'object'),
  constraint incident_event_backdated_has_reason check (ts >= created_at - interval '2 minutes' or backdate_reason is not null),
  foreign key (tenant_id, incident_id) references incident (tenant_id, id) on delete cascade
);
create index incident_event_incident_idx on incident_event (tenant_id, incident_id, ts, id);
create index incident_event_author_idx on incident_event (author_id);
create index incident_event_corrects_idx on incident_event (corrects);

alter table incident_event enable row level security;
create policy tenant_read on incident_event for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_append on incident_event for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()));

-- Append-only, for every role. A delete that comes from a cascade (incident or tenant removed) runs one
-- trigger level down and is allowed; a direct DELETE or any UPDATE is refused.
create or replace function incident_event_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' and pg_trigger_depth() > 1 then
    return old;
  end if;
  raise exception 'incident_event is append-only: add a correcting event instead'
    using errcode = 'P0001';
end $$;
create trigger incident_event_no_update before update on incident_event
  for each row execute function incident_event_append_only();
create trigger incident_event_no_delete before delete on incident_event
  for each row execute function incident_event_append_only();

create table incident_action (
  id               uuid primary key,                            -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  incident_id      uuid not null,
  kind             text not null check (kind in ('containment', 'corrective', 'preventive')),
  title            text not null check (char_length(title) between 1 and 300),
  owner_id         uuid references auth.users(id) on delete set null,
  due_on           date,
  status           text not null default 'open' check (status in ('open', 'done', 'cancelled')),
  source_event_id  uuid references incident_event(id) on delete set null,
  deferred_reason  text check (deferred_reason is null or char_length(deferred_reason) between 1 and 500),
  work_order_id    uuid references work_order(id) on delete set null,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  done_at          timestamptz,
  constraint incident_action_done_has_time check (status <> 'done' or done_at is not null),
  foreign key (tenant_id, incident_id) references incident (tenant_id, id) on delete cascade
);
create index incident_action_incident_idx on incident_action (tenant_id, incident_id, id);
create index incident_action_open_idx on incident_action (tenant_id, due_on nulls last, id) where status = 'open';
create index incident_action_owner_idx on incident_action (owner_id);
create index incident_action_source_idx on incident_action (source_event_id);
create index incident_action_work_order_idx on incident_action (work_order_id);
create index incident_action_created_by_idx on incident_action (created_by);

alter table incident_action enable row level security;
create policy tenant_isolation on incident_action for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table incident_summary (
  id           uuid primary key,                                -- UUIDv7 from the app
  tenant_id    uuid not null references tenant(id) on delete cascade,
  incident_id  uuid not null,
  origin       text not null check (origin in ('ai', 'person')),
  text         text not null check (char_length(text) between 1 and 8000),
  body         jsonb not null default '{}'::jsonb,              -- {sections: [{key, title, lines: [{text, cites}]}]}
  model        text check (model is null or char_length(model) <= 200),
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  constraint incident_summary_body_object check (jsonb_typeof(body) = 'object'),
  foreign key (tenant_id, incident_id) references incident (tenant_id, id) on delete cascade
);
create index incident_summary_incident_idx on incident_summary (tenant_id, incident_id, id);
create index incident_summary_created_by_idx on incident_summary (created_by);

alter table incident_summary enable row level security;
create policy tenant_isolation on incident_summary for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
