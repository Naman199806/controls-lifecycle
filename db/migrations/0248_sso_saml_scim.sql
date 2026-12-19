-- Brief 276: SAML / OIDC (Okta, Entra ID) sign-in and SCIM-style deprovisioning.
--  * tenant_sso_config.provider also accepts 'saml' and 'oidc' (Supabase Auth "SSO providers"), with the
--    metadata the admin pasted kept for display (never a secret: IdP metadata is public by design).
--  * tenant_access_revocation: a person the identity provider deprovisioned. The API checks it (cached at most
--    60 s) so access ends within 5 minutes even while the person's access token is still valid. Written only by
--    the service role through the SCIM endpoint; the only policy is "closed", so a session can neither read nor edit it.
-- Additive: no existing row or policy changes.

alter table tenant_sso_config drop constraint if exists tenant_sso_config_provider_check;
alter table tenant_sso_config add constraint tenant_sso_config_provider_check
  check (provider in ('azure', 'google', 'saml', 'oidc'));
alter table tenant_sso_config add column if not exists idp_entity_id text;
alter table tenant_sso_config add column if not exists idp_cert_sha256 text[];

create table tenant_access_revocation (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null,
  revoked_at  timestamptz not null default now(),
  source      text not null default 'scim' check (source in ('scim', 'admin')),
  primary key (tenant_id, user_id)
);
alter table tenant_access_revocation enable row level security;
-- Closed to every signed-in session on purpose (the policy is "nothing"); the service role bypasses RLS and is the only
-- reader and writer.
create policy closed_to_sessions on tenant_access_revocation for all to authenticated using (false) with check (false);
