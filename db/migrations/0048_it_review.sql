-- 0048 IT / OT review of a pilot (brief 116). Additive only.
--
--  * it_review: one per pilot plan. The plant admin sends the security pack to their IT reviewer as one signed,
--    expiring link (/it-review/<token>, no login). The link names this row and carries an HMAC over its id, expiry
--    and link_nonce; a new link rotates the nonce, so older links stop working. The reviewer asks questions and
--    approves (or declines) with their name. Status not_started -> pack_sent -> questions -> approved | declined
--    (declined -> pack_sent again when the plant re-sends). "No review needed" is recorded as approved with
--    not_needed = true and the admin who said so. The pilot's 30-day clock starts on clock_start, the day it was
--    approved (rules.pricing.pilot_clock); until then the pilot has no clock.
--  * it_review_question: every question the reviewer asks and the plant's answer, with links to the documents
--    that answer it. Kept for good and visible to the plant admin; nothing here is deleted by the app.
-- Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table it_review (
  id                uuid primary key,                               -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  plan_id           uuid not null,
  status            text not null default 'not_started'
                      check (status in ('not_started', 'pack_sent', 'questions', 'approved', 'declined')),
  reviewer_name     text check (length(btrim(reviewer_name)) between 1 and 120),
  reviewer_email    text check (reviewer_email ~ '^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{1,63}$'),
  approved_on       date,
  clock_start       date,                                           -- the pilot's day 1
  not_needed        boolean not null default false,                 -- the plant said no IT review is needed
  notes             text check (length(notes) <= 2000),
  link_nonce        text check (link_nonce ~ '^[A-Za-z0-9_-]{16,64}$'),
  link_expires_at   timestamptz,
  pack_sent_at      timestamptz,
  decided_at        timestamptz,
  created_by        uuid references auth.users(id) on delete set null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint it_review_tenant_id_uniq unique (tenant_id, id),
  constraint it_review_plan_uniq unique (tenant_id, plan_id),       -- one review per pilot
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's plan
  foreign key (tenant_id, plan_id) references plan (tenant_id, id) on delete cascade,
  constraint it_review_approved check (
    (status = 'approved') = (approved_on is not null and clock_start is not null and reviewer_name is not null)),
  constraint it_review_declined check (status <> 'declined' or reviewer_name is not null),
  constraint it_review_not_needed check (not not_needed or status = 'approved'),
  constraint it_review_link check ((link_nonce is null) = (link_expires_at is null))
);
create index it_review_plan_idx on it_review (tenant_id, plan_id);
create index it_review_created_by_idx on it_review (created_by);

alter table it_review enable row level security;
create policy tenant_isolation on it_review for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table it_review_question (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  review_id         uuid not null,
  question          text not null check (length(btrim(question)) between 1 and 2000),
  asked_by_name     text not null check (length(btrim(asked_by_name)) between 1 and 120),
  asked_by_email    text check (asked_by_email ~ '^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{1,63}$'),
  asked_at          timestamptz not null default now(),
  answer            text check (length(btrim(answer)) between 1 and 4000),
  answered_by       text check (length(btrim(answered_by)) between 1 and 120),   -- the person's name, as shown
  answered_by_user  uuid references auth.users(id) on delete set null,
  answered_at       timestamptz,
  doc_links         jsonb not null default '[]'::jsonb,             -- ["docs/security/read-only.md", ...]
  foreign key (tenant_id, review_id) references it_review (tenant_id, id) on delete cascade,
  constraint it_review_question_answered check (
    (answer is null) = (answered_at is null) and (answer is null) = (answered_by is null)),
  constraint it_review_question_links check (jsonb_typeof(doc_links) = 'array' and jsonb_array_length(doc_links) <= 10)
);
create index it_review_question_review_idx on it_review_question (tenant_id, review_id, id);
create index it_review_question_user_idx on it_review_question (answered_by_user);

alter table it_review_question enable row level security;
create policy tenant_isolation on it_review_question for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
