-- 0071 Job notes (brief 155): the summary drafted when a stop is closed, and the person who confirmed it.
-- Additive only.
--
--  * job_summary: one row per draft. A draft is AI-written (origin 'ai') or written from the fix log by a fixed
--    template ('rules'); it cites the incident events it rests on (body.sentences[].cites).
--  * A person confirms a draft as it is or edited (edited = true); only then is it filed to line main (brief 121)
--    as a released revision of the machine + fault code's "Fixes" library item. The row keeps who confirmed, when,
--    and the library item / revision it was filed as.
--  * The check constraints make "unconfirmed never reaches line main" hold in the database too: a draft cannot carry
--    a library item or revision, and a confirmed row must name who confirmed it.
--  * At most one confirmed summary per stop (partial unique index); later drafts of a confirmed stop are refused by
--    the store.
-- Tenant RLS like every tenant table. Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table job_summary (
  id                   uuid primary key,
  tenant_id            uuid not null references tenant(id) on delete cascade,
  incident_id          uuid not null references incident(id) on delete cascade,
  line_id              uuid references line(id) on delete set null,
  machine_id           uuid references machine(id) on delete set null,
  fault_code           text check (char_length(fault_code) <= 80),
  status               text not null default 'draft' check (status in ('draft', 'confirmed', 'superseded')),
  origin               text not null check (origin in ('ai', 'rules')),
  language             text not null default 'en' check (language in ('en', 'es')),
  draft_text           text not null check (char_length(draft_text) between 1 and 4000),
  body                 jsonb not null default '{}'::jsonb,
  model                text check (char_length(model) <= 200),
  text                 text check (char_length(text) between 1 and 4000),
  edited               boolean not null default false,
  drafted_by           uuid references auth.users(id) on delete set null,
  confirmed_by         uuid references auth.users(id) on delete set null,
  confirmed_by_name    text check (char_length(confirmed_by_name) between 1 and 120),
  confirmed_at         timestamptz,
  library_item_id      uuid references library_item(id) on delete set null,
  library_revision_id  uuid references library_revision(id) on delete set null,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  constraint job_summary_confirmed_has_person check (
    status <> 'confirmed' or (confirmed_by_name is not null and confirmed_at is not null and text is not null)),
  constraint job_summary_only_confirmed_is_filed check (
    status = 'confirmed' or (library_item_id is null and library_revision_id is null))
);
create unique index job_summary_one_confirmed on job_summary (incident_id) where status = 'confirmed';
create index job_summary_incident_idx on job_summary (tenant_id, incident_id, id);
create index job_summary_machine_fault_idx on job_summary (tenant_id, machine_id, fault_code) where status = 'confirmed';

alter table job_summary enable row level security;
create policy tenant_isolation on job_summary for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
