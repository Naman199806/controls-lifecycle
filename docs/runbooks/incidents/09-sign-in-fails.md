# Incident 09: people cannot sign in

Game-day scenario: `sign_in_fails`

## Symptom
Several users at a plant cannot sign in, or the synthetic check "Sign in" fails. Users see "Your session ended" repeatedly.

## Detect
- Synthetic check "Sign in" fails (the first check; nothing else runs without it).
- A burst of 401 responses in `/metrics`.

## Checks
1. Is the auth provider up (its own status page)? If it is down for everyone, wait and tell the plants.
2. Only the robot user? Its password may have been rotated: see the checker's settings (`ops/synthetic/README.md`).
3. Only SSO users? The identity provider's certificate or group mapping changed (`docs/sso-role-mapping.md`).
4. Clock skew? Tokens are checked with a 5 second leeway; a server clock that is wrong breaks every sign-in.
5. Did a deploy change the auth settings (JWT secret or issuer)? Compare the env with the last good deploy.

## Fixes
1. Provider outage: nothing to fix; post a short note to the pilot plants.
2. Robot user: reset its password, update the checker env, re-run.
3. SSO: fix the mapping or certificate, ask users to sign in again.
4. Env drift: restore the previous auth settings and redeploy.

## Escalate
Provider is up, the robot user is right and real users still fail: capture one failing `request_id` and search the API log; a `UNAUTHORIZED` or `AUTH_INVALID` code says whether the token, the issuer or the audience was refused.

## Never
Share a login between people to get around this.
