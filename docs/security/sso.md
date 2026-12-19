# Sign-in and single sign-on

## How people sign in

* **Email and password** (or a magic link) through Supabase Auth in the cloud, GoTrue on an on-site server.
  This keeps working for every company that has not made SSO required.
* **Single sign-on** with **Microsoft Entra ID** or **Google Workspace** over OpenID Connect. Supabase Auth
  runs the OIDC flow with your identity provider (Entra ID is Supabase's `azure` provider) and issues the
  same short-lived access token the API checks for every request.

Every request's token is verified by the API: signature (HS256 secret or the project's JWKS), expiry,
audience and issuer; the company comes only from the token's `app_metadata`, never from user-editable data
(`services/api/src/api/core/auth.py`, `docs/auth.md`).

## Turning SSO on (Settings > Security)

1. An owner or admin picks the provider and enters your company email domain, e.g. `plant.example.com`.
   Public mail domains (gmail.com, outlook.com, ...) are refused, and a domain belongs to one company only
   (`packages/store/src/store/tenant_admin.py`, `db/migrations/0044_tenant_admin.sql`).
2. People at that domain now see "Continue with Microsoft Entra ID" (or Google Workspace) when they type
   their address on the sign-in page. Discovery tells the page the provider and the Supabase authorize
   URL, never which company owns the domain (`GET /auth/sso/discover`).
3. **SSO required:** the admin switches it on. To avoid locking everyone out by a typo, the switch is only
   accepted from a session that itself signed in through that provider with an address in that domain.

With SSO required, the API refuses (401, `WWW-Authenticate: Bearer error="sso_required"`) any token that
did not sign in through an identity provider (`amr` = `oauth`), was not linked to the configured provider,
or carries an address outside the domain (`services/api/src/api/core/sso.py`, `check`). The policy is read
per company with a 30-second cache, so a change applies within 30 seconds on every API instance, at once on
the one that made it. If the policy cannot be read, the request fails closed (503).

Collector API keys are machine credentials, not sign-ins, and are not affected.

## Supabase / IdP setup (operator)

* Entra ID: register an app in your tenant, redirect URI `https://<supabase-project>/auth/v1/callback`,
  put the client id/secret and the tenant URL in the Supabase `azure` provider.
* Google Workspace: OAuth client in your Google Cloud project, same redirect URI, in the `google` provider.
  The sign-in URL carries `hd=<domain>` so Google shows only your Workspace accounts.
* Set `SUPABASE_URL` on the API so discovery can build the authorize URL.
* New SSO users still need to be members of the company: invite them (Settings > Team) before they sign
  in, as with email sign-in.

## Tests (fake identity provider, no network)

* `services/api/tests/core/test_sso.py`: claims, the rule, authorize URLs, cache, enforcement.
* `services/api/tests/test_tenant_admin_routes.py`: settings, discovery, the lock-out guard, RLS.
* `tests/e2e/test_tenant_admin.py::test_pilot_security_signoff`: enable SSO for a domain, refuse a password
  session, sign in through the authorize URL.

## SAML 2.0 and OIDC with Entra ID and Okta (brief 276)

Besides the built-in Entra ID and Google OIDC buttons, a company can register **its own** identity provider as a
SAML 2.0 or OpenID Connect "SSO provider" in Supabase Auth, with Microsoft Entra ID or Okta (or anything that
publishes standard metadata). Provider kinds in Settings > Security: `saml` and `oidc`, next to `azure` and `google`
(`services/api/src/api/core/sso.py`, migration `db/migrations/0248_sso_saml_scim.sql`).

1. **Give the IdP our service-provider details.** Entity id, ACS URL, name-id format (email) and the `groups`
   attribute (role mapping: [../sso-role-mapping.md](../sso-role-mapping.md)) come from
   `service_provider_details` in `services/api/src/api/core/sso_metadata.py` (Supabase's SAML endpoints).
2. **Paste the IdP's metadata.** SAML: the `EntityDescriptor` XML (Entra: *Federation Metadata XML*; Okta: *Identity
   Provider metadata*). OIDC: the `.well-known/openid-configuration` document. We read it with `defusedxml`, require
   https endpoints, refuse an endpoint on a host other than the issuer's, and show back the signing certificate
   SHA-256 fingerprint so you can compare it with your IdP console before saving.
3. **Sign-in** starts with `POST {supabase}/auth/v1/sso {domain}` (`enterprise_start`): Supabase finds the provider
   from the email domain, so one button works for Entra ID or Okta. The token comes back with
   `amr = sso/saml` or `sso/oidc` and a `sso:<provider id>` identity, which "SSO required" accepts for a `saml` or
   `oidc` policy and refuses for passwords, other providers and addresses outside the domain.

Needs a Supabase plan that includes SAML SSO; on-site GoTrue supports OIDC only (SAML on-site: **planned 2027-02-28**).

### Deprovisioning: a removed person loses access within 5 minutes

Wire your IdP's SCIM client (Entra *Provisioning*, Okta *Provisioning*) to `https://<api-host>/scim/v2` with a company
API key (Settings > API keys, `plant:write`) as the bearer token. What we implement is the lifecycle step that matters
for security:

| IdP does | We do |
|---|---|
| unassigns the user, or sets `active=false` (PATCH) | the person is marked revoked at once |
| deletes the user (DELETE) | same: revoked; their work history keeps its author |
| sets `active=true` again | access returns |
| tries to create a user (POST) | answers 501: people join by invite or first SSO sign-in, so SCIM cannot hand out access |

How the 5 minutes are kept: every request from a person is checked against current membership and revocation
(`services/api/src/api/core/deprovision.py`, wired in `core/auth.py`). The answer is cached **60 seconds**, not the
hour an access token lives; the API instance that took the SCIM call applies it immediately, the others within
60 seconds. If the check cannot be made the request is refused (503), never allowed. The last owner of a company cannot
be deprovisioned (409). Tests: `services/api/tests/core/test_deprovision.py` (pins cache lifetime below the 5 minute
promise, a mock IdP signing in over SAML and OIDC), `services/api/tests/test_scim_routes.py`,
`packages/store/tests/test_scim_db.py`. Not yet: SCIM group push and user creation (**planned 2027-04-30**); a
dedicated `scim:write` scope instead of `plant:write` (**planned 2027-01-31**).
