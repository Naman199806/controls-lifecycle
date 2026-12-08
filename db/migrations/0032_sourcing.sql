-- 0032 Parts sourcing: request quotes from distributors, refurbishers and surplus dealers (brief 98). Additive only.
--
--  * supplier: the tenant's own supplier list. kind authorized | refurbisher | surplus | other; authorized_for
--    lists the manufacturers (full names) it is an authorized distributor for (empty = every brand it sells);
--    conditions lists what it sells (new, surplus, refurbished, used). rules.sourcing reads these for the
--    grey-market and counterfeit-risk flags.
--  * rfq: one request for quote, owned by one line (line-first; the plant view rolls lines up). Status
--    draft -> sent -> quoting -> decided, or cancelled. source / source_ref say where the part was shown
--    ("Get quotes" from spares, lifecycle, device, selection ...).
--  * rfq_line: a part on the RFQ: normalized catalog number, quantity, need-by, allowed conditions, safety flag.
--  * rfq_recipient: a supplier the RFQ goes to and when the buyer sent it from their own mail (sent_at).
--    Racklore never sends e-mail itself.
--  * quote: a supplier's answer for one line. AI-extracted rows start 'extracted' with the cited words in
--    extraction; a person confirms (status 'confirmed') before rules.sourcing compares them.
--  * sourcing_decision: who chose which quote and why, with the rules' comparison at that moment; links to a
--    work order / improvement proposal; status on_order -> received | cancelled. Spares and lifecycle views
--    show "on order" from here.
-- No payments and no orders are placed by Racklore. Read-only toward the plant: nothing here reaches a PLC, MES or CMMS.

create table supplier (
  id              uuid primary key,                             -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  name            text not null check (length(name) between 1 and 200),
  kind            text not null check (kind in ('authorized', 'refurbisher', 'surplus', 'other')),
  authorized_for  text[] not null default '{}',
  conditions      text[] not null default '{new}'
                    check (conditions <@ array['new', 'surplus', 'refurbished', 'used']::text[]),
  email           text check (length(email) <= 320),
  phone           text check (length(phone) <= 50),
  contact_name    text check (length(contact_name) <= 200),
  notes           text check (length(notes) <= 2000),
  active          boolean not null default true,
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint supplier_tenant_id_uniq unique (tenant_id, id)
);
create unique index supplier_name_uniq on supplier (tenant_id, lower(name));
create index supplier_created_by_idx on supplier (created_by);

create table rfq (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  line_id         uuid not null references line(id) on delete cascade,
  machine_id      uuid references machine(id) on delete set null,
  title           text not null check (length(title) between 1 and 300),
  status          text not null default 'draft'
                    check (status in ('draft', 'sent', 'quoting', 'decided', 'cancelled')),
  currency        text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  note            text check (length(note) <= 2000),
  source          text check (source in ('spares', 'lifecycle', 'device', 'selection', 'troubleshoot',
                                         'retrofit', 'cad', 'proposal', 'manual', 'work_order', 'other')),
  source_ref      text check (length(source_ref) <= 200),
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint rfq_tenant_id_uniq unique (tenant_id, id)
);
create index rfq_line_idx on rfq (tenant_id, line_id, id);
create index rfq_line_fk_idx on rfq (line_id);
create index rfq_machine_idx on rfq (machine_id);
create index rfq_created_by_idx on rfq (created_by);

create table rfq_line (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  rfq_id             uuid not null,
  catalog_number     text not null check (length(catalog_number) between 1 and 100),  -- normalized
  manufacturer       text check (length(manufacturer) <= 200),
  description        text check (length(description) <= 500),
  quantity           integer not null check (quantity between 1 and 100000),
  need_by            date,
  conditions_allowed text[] not null default '{new}'
                       check (cardinality(conditions_allowed) >= 1
                              and conditions_allowed <@ array['new', 'surplus', 'refurbished', 'used']::text[]),
  safety_part        boolean not null default false,
  device_id          uuid references device(id) on delete set null,
  position           integer not null default 0,
  constraint rfq_line_tenant_id_uniq unique (tenant_id, id),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's RFQ
  foreign key (tenant_id, rfq_id) references rfq (tenant_id, id) on delete cascade
);
create index rfq_line_rfq_idx on rfq_line (tenant_id, rfq_id, position);
create index rfq_line_catalog_idx on rfq_line (tenant_id, catalog_number);
create index rfq_line_device_idx on rfq_line (device_id);

create table rfq_recipient (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  rfq_id        uuid not null,
  supplier_id   uuid not null,
  sent_at       timestamptz,                                  -- the buyer says they sent it; null = not yet
  sent_by       uuid references auth.users(id) on delete set null,
  channel       text check (channel in ('email', 'copy', 'phone', 'portal')),
  created_at    timestamptz not null default now(),
  unique (rfq_id, supplier_id),
  foreign key (tenant_id, rfq_id) references rfq (tenant_id, id) on delete cascade,
  foreign key (tenant_id, supplier_id) references supplier (tenant_id, id) on delete cascade
);
create index rfq_recipient_rfq_idx on rfq_recipient (tenant_id, rfq_id);
create index rfq_recipient_supplier_idx on rfq_recipient (tenant_id, supplier_id);
create index rfq_recipient_sent_by_idx on rfq_recipient (sent_by);

create table quote (
  id                  uuid primary key,
  tenant_id           uuid not null references tenant(id) on delete cascade,
  rfq_id              uuid not null,
  rfq_line_id         uuid not null,
  supplier_id         uuid not null,
  status              text not null default 'extracted' check (status in ('extracted', 'confirmed', 'withdrawn')),
  catalog_number      text check (length(catalog_number) <= 100),
  condition           text check (condition in ('new', 'surplus', 'refurbished', 'used')),
  unit_price          numeric(14, 4) check (unit_price >= 0),
  currency            text check (currency ~ '^[A-Z]{3}$'),
  quantity_available  integer check (quantity_available >= 0),
  lead_time_days      integer check (lead_time_days between 0 and 3650),
  warranty_months     integer check (warranty_months between 0 and 240),
  traceable           boolean,
  valid_until         date,
  source_text         text check (length(source_text) <= 20000),   -- the pasted reply, for the cited words
  extraction          jsonb not null default '{}'::jsonb,           -- {model, label, fields: {name: {value, quote}}, dropped}
  confirmed_by        uuid references auth.users(id) on delete set null,
  confirmed_at        timestamptz,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint quote_tenant_id_uniq unique (tenant_id, id),
  constraint quote_extraction_object check (jsonb_typeof(extraction) = 'object'),
  constraint quote_confirmed_has_time check (status <> 'confirmed' or confirmed_at is not null),
  foreign key (tenant_id, rfq_id) references rfq (tenant_id, id) on delete cascade,
  foreign key (tenant_id, rfq_line_id) references rfq_line (tenant_id, id) on delete cascade,
  foreign key (tenant_id, supplier_id) references supplier (tenant_id, id) on delete cascade
);
create index quote_rfq_idx on quote (tenant_id, rfq_id, id);
create index quote_line_idx on quote (tenant_id, rfq_line_id);
create index quote_supplier_idx on quote (tenant_id, supplier_id);
create index quote_confirmed_by_idx on quote (confirmed_by);
create index quote_created_by_idx on quote (created_by);

create table sourcing_decision (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  rfq_id           uuid not null,
  rfq_line_id      uuid not null,
  quote_id         uuid not null,
  reason           text not null check (length(reason) between 1 and 2000),
  comparison       jsonb not null,                            -- rules.sourcing.Comparison at decision time
  policy_version   text not null check (length(policy_version) <= 50),
  status           text not null default 'on_order' check (status in ('on_order', 'received', 'cancelled')),
  expected_on      date,
  work_order_id    uuid references work_order(id) on delete set null,
  work_order_ref   text check (length(work_order_ref) <= 100),  -- the CMMS number when the WO is not imported
  proposal_id      uuid references improvement_proposal(id) on delete set null,
  decided_by       uuid references auth.users(id) on delete set null,
  decided_at       timestamptz not null default now(),
  status_changed_at timestamptz,
  status_reason    text check (length(status_reason) <= 1000),
  foreign key (tenant_id, rfq_id) references rfq (tenant_id, id) on delete cascade,
  foreign key (tenant_id, rfq_line_id) references rfq_line (tenant_id, id) on delete cascade,
  foreign key (tenant_id, quote_id) references quote (tenant_id, id) on delete cascade
);
-- one live decision per line; a cancelled one may be replaced
create unique index sourcing_decision_line_uniq on sourcing_decision (rfq_line_id) where status <> 'cancelled';
create index sourcing_decision_rfq_idx on sourcing_decision (tenant_id, rfq_id);
create index sourcing_decision_line_idx on sourcing_decision (tenant_id, rfq_line_id);
create index sourcing_decision_quote_idx on sourcing_decision (tenant_id, quote_id);
create index sourcing_decision_on_order_idx on sourcing_decision (tenant_id, status) where status = 'on_order';
create index sourcing_decision_work_order_idx on sourcing_decision (work_order_id);
create index sourcing_decision_proposal_idx on sourcing_decision (proposal_id);
create index sourcing_decision_decided_by_idx on sourcing_decision (decided_by);

alter table supplier enable row level security;
alter table rfq enable row level security;
alter table rfq_line enable row level security;
alter table rfq_recipient enable row level security;
alter table quote enable row level security;
alter table sourcing_decision enable row level security;

create policy tenant_isolation on supplier for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on rfq for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on rfq_line for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on rfq_recipient for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on quote for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on sourcing_decision for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
