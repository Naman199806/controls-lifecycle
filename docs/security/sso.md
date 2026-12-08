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
