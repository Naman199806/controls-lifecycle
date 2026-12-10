-- 0062 Case study builder (brief 136). Additive only.
--
--  * case_study: a one-page case study built from an ended pilot plan's MEASURED results (rules.case_study decides
--    which: measured only, each with its data window and source; never an estimate). metrics holds the shown results
--    as they were when the study was built, each with its source; excluded holds what was left out and why.
--  * Anonymized by default ("a packaging plant in the Southeast"); the plant's name is shown only when the plant's
--    approver explicitly allowed it (approval.plant_name_approved).
--  * A quote is only ever the approver's own words, typed on the approval page, saved with who approved it and when.
--  * Status draft -> sent_for_approval (a signed link to the plant contact; only the SHA-256 of its token is kept)
--    -> approved | back to draft (changes requested) -> published -> withdrawn (from any state, at any time).
--    Only published rows are public; a withdrawn study disappears from the site at once.
--  * demo_data is set by the database from the tenant (a sandbox, or the seeded demo tenant) and a demo study can
--    never be published (CHECK).
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

-- A tenant whose data is demo data: a Try-it sandbox (brief 127) or the seeded demo tenant (scripts/seed_demo.py).
create or replace function case_study_tenant_is_demo(tid uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select tid = '1f511451-7f9f-5c24-8644-8174134282ac'::uuid
      or exists (select 1 from sandbox_session where tenant_id = tid)
$$;

create table case_study (
  id                    uuid primary key,                                 -- UUIDv7 from the app
  tenant_id             uuid not null references tenant(id) on delete cascade,
  plan_id               uuid not null,                                    -- the pilot plan (brief 115)
  status                text not null default 'draft'
                          check (status in ('draft', 'sent_for_approval', 'approved', 'published', 'withdrawn')),
  title                 text not null check (length(btrim(title)) between 1 and 160),
  summary               text not null default '' check (length(summary) <= 1200),
  anonymized            boolean not null default true,
  anonymized_label      text not null default 'A manufacturing plant'
                          check (length(btrim(anonymized_label)) between 3 and 120),
  plant_display_name    text check (length(btrim(plant_display_name)) between 2 and 120),
  metrics               jsonb not null default '[]'::jsonb,              -- [{key,label,value,unit,before,after,window,source,...}]
  excluded              jsonb not null default '[]'::jsonb,              -- [{key,label,reason}]
  rule_version          text not null check (length(rule_version) between 1 and 40),
  quote_text            text check (length(btrim(quote_text)) between 1 and 600),
  quote_approver_name   text check (length(btrim(quote_approver_name)) between 1 and 120),
  quote_approver_role   text check (length(btrim(quote_approver_role)) between 1 and 120),
  quote_approved_at     timestamptz,
  contact_name          text check (length(btrim(contact_name)) between 1 and 120),
  contact_email         text check (contact_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' and length(contact_email) <= 200),
  token_hash            text unique check (char_length(token_hash) = 64),
  token_expires_at      timestamptz,
  sent_at               timestamptz,
  change_request        text check (length(change_request) <= 1000),
  approval              jsonb,                                            -- {approver_name, approver_role, approved_at, plant_name_approved, ...}
  approved_at           timestamptz,
  published_at          timestamptz,
  withdrawn_at          timestamptz,
  demo_data             boolean not null default false,
  created_by            uuid references auth.users(id) on delete set null,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  constraint case_study_tenant_id_uniq unique (tenant_id, id),
  constraint case_study_metrics_array check (jsonb_typeof(metrics) = 'array' and jsonb_array_length(metrics) <= 12),
  constraint case_study_excluded_array check (jsonb_typeof(excluded) = 'array' and jsonb_array_length(excluded) <= 60),
  -- a quote is saved with who approved it and when
  constraint case_study_quote_approved check (quote_text is null or
                                              (quote_approver_name is not null and quote_approved_at is not null)),
  constraint case_study_sent check (status <> 'sent_for_approval' or
                                    (token_hash is not null and token_expires_at is not null and contact_name is not null)),
  constraint case_study_approval check (status not in ('approved', 'published') or
                                        (approval is not null and approved_at is not null)),
  -- the plant's name only with its explicit approval
  constraint case_study_named check (anonymized or status not in ('approved', 'published') or
                                     (plant_display_name is not null and coalesce(approval->>'plant_name_approved', '') = 'true')),
  constraint case_study_published check (status <> 'published' or (published_at is not null and not demo_data)),
  constraint case_study_withdrawn check ((status = 'withdrawn') = (withdrawn_at is not null)),
  -- FK checks bypass RLS: pairing tenant_id with the plan stops a study pointing at another tenant's plan
  constraint case_study_plan_fk foreign key (tenant_id, plan_id) references plan (tenant_id, id) on delete cascade
);
create index case_study_plan_idx on case_study (tenant_id, plan_id);
create index case_study_published_idx on case_study (published_at desc) where status = 'published';
create index case_study_created_by_idx on case_study (created_by);

alter table case_study enable row level security;
create policy tenant_isolation on case_study for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- demo_data comes from the tenant, never from the caller, and once set it stays set.
create or replace function case_study_mark_demo() returns trigger
language plpgsql as $$
begin
  new.demo_data := coalesce(new.demo_data, false) or case_study_tenant_is_demo(new.tenant_id);
  if tg_op = 'UPDATE' then
    new.demo_data := new.demo_data or old.demo_data;
  end if;
  return new;
end
$$;
create trigger case_study_mark_demo before insert or update on case_study
  for each row execute function case_study_mark_demo();
