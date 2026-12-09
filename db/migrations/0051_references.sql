-- 0051 Reference stories and reference calls (brief 119). Additive only.
--
--  * reference_story: a one-page story drafted from a pilot plan's CONFIRMED results (brief 107 pilot_result with
--    confirmed_at) and CONFIRMED success criteria (brief 115 pilot_criteria with confirmed_at). metrics holds those
--    facts as they were when the story was drafted, each with its source and evidence ids; the text may only use
--    numbers that appear in metrics (checked by store.references before review and before approval).
--    Status draft -> plant_review -> approved | withdrawn. The plant chooses named (display_name) or anonymised
--    (anonymised_label, e.g. "Tier 1 automotive supplier, Ohio") and a person approves it with their name.
--    Nothing is public before approval: the public list reads approved rows only. Withdrawal removes it everywhere.
--  * reference_call: the plant agrees to take reference calls: who can be called, their consent (who gave it and
--    when) and availability. Contact details are never shown to prospects; call requests go to the founder (a
--    Netlify form on the landing page), who sets up each call with the plant.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table reference_story (
  id                uuid primary key,                                   -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  plan_id           uuid not null,                                      -- the pilot plan (brief 115)
  status            text not null default 'draft'
                      check (status in ('draft', 'plant_review', 'approved', 'withdrawn')),
  anonymised        boolean not null default true,
  anonymised_label  text check (length(btrim(anonymised_label)) between 3 and 120),
  display_name      text check (length(btrim(display_name)) between 2 and 120),
  title             text not null check (length(btrim(title)) between 1 and 160),
  problem           text not null default '' check (length(problem) <= 1500),
  found             text not null default '' check (length(found) <= 2500),
  quote             text check (length(btrim(quote)) between 1 and 600),
  quote_by          text check (length(btrim(quote_by)) between 1 and 120),
  metrics           jsonb not null default '[]'::jsonb,                 -- [{key, label, value, unit, source, evidence}]
  ai_model          text check (length(ai_model) <= 120),               -- null when worded without AI
  approved_by_name  text check (length(btrim(approved_by_name)) between 1 and 120),
  approved_at       timestamptz,
  withdrawn_at      timestamptz,
  created_by        uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint reference_story_tenant_id_uniq unique (tenant_id, id),
  constraint reference_story_metrics_array check (jsonb_typeof(metrics) = 'array' and jsonb_array_length(metrics) <= 40),
  -- an approved story always says who approved it and when, and shows either a name or an anonymised label
  constraint reference_story_approved check (status <> 'approved' or (approved_by_name is not null and approved_at is not null)),
  constraint reference_story_who check (status <> 'approved' or
                                        (anonymised and anonymised_label is not null) or
                                        (not anonymised and display_name is not null)),
  constraint reference_story_withdrawn check ((status = 'withdrawn') = (withdrawn_at is not null)),
  constraint reference_story_quote_by check (quote is null or quote_by is not null),
  -- FK checks bypass RLS: pairing tenant_id with the plan stops a story pointing at another tenant's plan
  constraint reference_story_plan_fk foreign key (tenant_id, plan_id) references plan (tenant_id, id) on delete cascade
);
create index reference_story_plan_idx on reference_story (tenant_id, plan_id);
create index reference_story_approved_idx on reference_story (approved_at desc) where status = 'approved';
create index reference_story_created_by_idx on reference_story (created_by);

alter table reference_story enable row level security;
create policy tenant_isolation on reference_story for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table reference_call (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  story_id          uuid,                                               -- the story prospects asked about, if any
  contact_name      text not null check (length(btrim(contact_name)) between 1 and 120),
  contact_role      text not null check (length(btrim(contact_role)) between 1 and 120),
  contact_email     text check (contact_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' and length(contact_email) <= 200),
  consent_by_name   text not null check (length(btrim(consent_by_name)) between 1 and 120),
  consented_at      timestamptz not null default now(),
  availability      text not null check (length(btrim(availability)) between 1 and 300),
  max_calls_per_quarter smallint not null default 2 check (max_calls_per_quarter between 1 and 12),
  status            text not null default 'active' check (status in ('active', 'paused', 'withdrawn')),
  created_by        uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint reference_call_one_per_tenant unique (tenant_id),
  foreign key (tenant_id, story_id) references reference_story (tenant_id, id) on delete set null (story_id)
);
create index reference_call_story_idx on reference_call (tenant_id, story_id);
create index reference_call_created_by_idx on reference_call (created_by);

alter table reference_call enable row level security;
create policy tenant_isolation on reference_call for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
