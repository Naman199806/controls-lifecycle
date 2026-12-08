-- 0047 Plans, pilot success criteria, quotes and integrator referrals (brief 115). Additive only.
--
--  * plan: what a plant is on. kind pilot (one line, 30 days, free) | line (per line per year) | plant (all lines,
--    capped). Prices are computed by rules.pricing; the yearly amount and price book version are stored with the
--    plan so a later price change never rewrites an agreed plan. Status proposed -> active -> ended | cancelled.
--  * pilot_criteria: 2 to 3 success criteria agreed at pilot start (fixed keys from rules.pricing.CRITERIA), the
--    target, the observed value and evidence (brief 107's tracker or a person), and a person's confirmation
--    (met yes/no, who, when). Only confirmed criteria count in the pilot results.
--  * plan_quote: a one-year quote made from a plan (usually the pilot's results): plan kind, lines, amount, start /
--    end, valid until, and pdf_ref (sha256 of the rendered PDF; the PDF is re-rendered on demand with the same
--    bytes). Status issued -> signed | declined | withdrawn. The signature is recorded by a person; no payment
--    is ever taken or stored (no card or bank fields, by design).
--  * referral: the system integrator who referred the plant (name, optional referral code from the integrator
--    link), shown on the plan and used to co-brand the line report the integrator receives.
-- Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table referral (
  id            uuid primary key,                                 -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  plant_id      uuid not null references plant(id) on delete cascade,
  integrator    text not null check (length(btrim(integrator)) between 1 and 120),
  code          text check (code ~ '^[A-Za-z0-9-]{3,40}$'),
  status        text not null default 'referred' check (status in ('referred', 'pilot', 'customer', 'closed')),
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint referral_tenant_id_uniq unique (tenant_id, id),
  constraint referral_plant_uniq unique (tenant_id, plant_id)        -- one integrator of record per plant
);
create index referral_plant_idx on referral (plant_id);
create index referral_created_by_idx on referral (created_by);

alter table referral enable row level security;
create policy tenant_isolation on referral for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table plan (
  id                  uuid primary key,
  tenant_id           uuid not null references tenant(id) on delete cascade,
  plant_id            uuid not null references plant(id) on delete cascade,
  line_id             uuid references line(id) on delete set null,   -- the pilot line
  kind                text not null check (kind in ('pilot', 'line', 'plant')),
  lines               integer not null check (lines between 1 and 200),
  start_date          date not null,
  end_date            date not null,
  status              text not null default 'proposed'
                        check (status in ('proposed', 'active', 'ended', 'cancelled')),
  amount              integer not null check (amount >= 0),             -- a year, whole currency units
  currency            text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  calculator_version  text not null check (length(calculator_version) between 1 and 40),
  fiscal_year_start_month integer not null default 1 check (fiscal_year_start_month between 1 and 12),
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint plan_tenant_id_uniq unique (tenant_id, id),
  constraint plan_dates check (end_date >= start_date),
  constraint plan_pilot_one_line check (kind <> 'pilot' or (lines = 1 and amount = 0 and line_id is not null))
);
create index plan_plant_idx on plan (tenant_id, plant_id, id);
create index plan_line_idx on plan (line_id);
create index plan_created_by_idx on plan (created_by);

alter table plan enable row level security;
create policy tenant_isolation on plan for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table pilot_criteria (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  plan_id       uuid not null,
  position      smallint not null check (position between 0 and 9),
  criterion     text not null check (criterion ~ '^[a-z_]{3,40}$'),
  target        double precision not null check (target > 0),
  observed      double precision,
  met           boolean,                                          -- null until a person confirms
  evidence      jsonb not null default '[]'::jsonb,               -- [{text, value, ref, added_at}]
  confirmed_by  uuid references auth.users(id) on delete set null,
  confirmed_at  timestamptz,
  updated_at    timestamptz not null default now(),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's plan
  foreign key (tenant_id, plan_id) references plan (tenant_id, id) on delete cascade,
  constraint pilot_criteria_uniq unique (plan_id, criterion),
  constraint pilot_criteria_evidence_array check (jsonb_typeof(evidence) = 'array'),
  constraint pilot_criteria_confirmed check ((met is null) = (confirmed_at is null))
);
create index pilot_criteria_plan_idx on pilot_criteria (tenant_id, plan_id, position);
create index pilot_criteria_confirmed_by_idx on pilot_criteria (confirmed_by);

alter table pilot_criteria enable row level security;
create policy tenant_isolation on pilot_criteria for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table plan_quote (
  id                  uuid primary key,
  tenant_id           uuid not null references tenant(id) on delete cascade,
  plan_id             uuid,                                       -- the plan (pilot) it was made from
  plant_id            uuid not null references plant(id) on delete cascade,
  number              text not null check (number ~ '^Q-[0-9]{8}-[0-9A-F]{6}$'),
  kind                text not null check (kind in ('line', 'plant')),
  lines               integer not null check (lines between 1 and 200),
  amount              integer not null check (amount >= 0),
  currency            text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  issued_on           date not null,
  start_date          date not null,
  end_date            date not null,
  valid_until         date not null,
  body                jsonb not null,                             -- rules.pricing.Quote as issued
  calculator_version  text not null check (length(calculator_version) between 1 and 40),
  pdf_ref             text check (pdf_ref ~ '^sha256:[0-9a-f]{64}$'),
  status              text not null default 'issued' check (status in ('issued', 'signed', 'declined', 'withdrawn')),
  signed_by_name      text check (length(signed_by_name) between 1 and 120),
  signed_on           date,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint plan_quote_tenant_id_uniq unique (tenant_id, id),
  constraint plan_quote_number_uniq unique (tenant_id, number),
  constraint plan_quote_dates check (start_date >= issued_on and end_date >= start_date and valid_until >= issued_on),
  constraint plan_quote_signed check ((status = 'signed') = (signed_by_name is not null and signed_on is not null)),
  foreign key (tenant_id, plan_id) references plan (tenant_id, id) on delete set null (plan_id)
);
create index plan_quote_plant_idx on plan_quote (tenant_id, plant_id, id);
create index plan_quote_plan_idx on plan_quote (tenant_id, plan_id);
create index plan_quote_created_by_idx on plan_quote (created_by);

alter table plan_quote enable row level security;
create policy tenant_isolation on plan_quote for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
