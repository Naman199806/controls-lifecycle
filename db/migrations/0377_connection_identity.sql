-- 0377 The PLC says who it is (brief 377). Additive only.
--
--  * connection_identity: what a connection's source says about itself (maker, product, version, serial number,
--    certificate fingerprint ...), in its own words: a claim, not a proof. One row per connection, with the time the
--    identity it holds was first and last heard, and the one change before it. The serial number is plant data: a
--    tenant table with RLS, so it is in the company export and goes with the connection (cascade).
-- Read-only toward the plant: the collector only reads the identity; nothing here is written to a PLC, MES or CMMS.

create table connection_identity (
  connection_id uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  identity      jsonb not null check (jsonb_typeof(identity) = 'object'),
  first_seen    timestamptz not null,
  last_seen     timestamptz not null,
  previous      jsonb,
  changed_at    timestamptz,
  change_kind   text check (change_kind in ('another_device', 'software_updated', 'certificate', 'changed')),
  -- FK checks bypass RLS: pairing tenant_id with the connection stops a row on another tenant's connection
  constraint connection_identity_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create index connection_identity_tenant_idx on connection_identity (tenant_id, connection_id);

alter table connection_identity enable row level security;
create policy tenant_isolation on connection_identity for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
