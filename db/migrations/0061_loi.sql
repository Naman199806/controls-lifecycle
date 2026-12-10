-- 0061 Design-partner letters of intent (brief 135). Additive only.
--
--  * design_partner_loi: one row per non-binding letter of intent the founder prepares after a good call with a
--    plant. Plant, contact (name, title, email), the named line, the pilot start, the success criteria with
--    targets, the published price the plant may consider after the pilot, a status
--    (draft -> sent -> signed | declined | expired), a reference to the signed file, and the founder's notes.
--  * The plant views and downloads its letter through a signed, expiring link. The link is an HMAC over the row
--    id, the expiry and `link_nonce`; a new link (or "stop link") changes the nonce so older links fail.
--
-- A founder table, not a tenant table: there is no tenant_id. RLS is on with NO policy for `authenticated` or
-- `anon`, and their grants are revoked, so no plant user can read or write a row. Only platform admins reach it,
-- through the API's admin-scoped routes, which use the service role.
-- Read-only toward plant systems: nothing here describes or triggers a write to a PLC, MES or CMMS.

create table design_partner_loi (
  id                 uuid primary key,                                   -- UUIDv7 from the app
  plant_name         text not null check (char_length(plant_name) between 1 and 200),
  contact_name       text not null check (char_length(contact_name) between 1 and 200),
  contact_title      text check (contact_title is null or char_length(contact_title) <= 200),
  contact_email      text not null check (char_length(contact_email) between 3 and 320 and contact_email like '%_@_%'),
  line_name          text not null check (char_length(line_name) between 1 and 200),
  pilot_start        date not null,
  pilot_days         integer not null default 30 check (pilot_days between 1 and 90),
  -- [{"key": "time_to_fix" | "repeat_stops" | "discontinued_parts" | "oee_change", "target": number}]
  success_criteria   jsonb not null default '[]'::jsonb check (jsonb_typeof(success_criteria) = 'array'),
  price_after_pilot  integer not null check (price_after_pilot between 0 and 10000000),   -- USD a year
  currency           text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  status             text not null default 'draft'
    check (status in ('draft', 'sent', 'signed', 'declined', 'expired')),
  sent_at            timestamptz,
  signed_on          date,
  decided_at         timestamptz,
  signed_file_ref    text check (signed_file_ref is null or char_length(signed_file_ref) between 1 and 500),
  notes              text check (notes is null or char_length(notes) <= 4000),
  link_nonce         text check (link_nonce is null or link_nonce ~ '^[0-9a-f]{32}$'),
  link_expires_at    timestamptz,
  created_by         uuid,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  check (octet_length(success_criteria::text) <= 4000),
  check (status = 'draft' or sent_at is not null or status = 'declined'),
  check (status <> 'signed' or (signed_file_ref is not null and signed_on is not null)),
  check ((link_nonce is null) = (link_expires_at is null))
);
create index design_partner_loi_status_idx on design_partner_loi (status, id);
create index design_partner_loi_sent_idx on design_partner_loi (sent_at) where status = 'sent';

alter table design_partner_loi enable row level security;
alter table design_partner_loi force row level security;
-- No policy on purpose: platform admins only, through the service role (which bypasses RLS).
revoke all on design_partner_loi from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on design_partner_loi from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on design_partner_loi from authenticated';
  end if;
end $$;
