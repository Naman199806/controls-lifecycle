# Incident 05: "I cannot see this" or "they can see too much"

Game-day scenario: `permission_complaint`

## Symptom
A user gets "You do not have access to this", or a plant lead worries someone sees a department's records they should not.

## Detect
- A plant complaint, or a spike of 403 responses for one tenant in `/metrics` (`http_requests_total{status="403"}`).

## Checks
1. Who is the user and which role do they hold? Settings, Team shows role, line and department membership.
2. What does the permission matrix say for that action (`GET /settings/permissions`)? The plant may have tightened it.
3. Is the user on the right line or department? Many reads are limited to a department's, another person's or an admin-only record.
4. Is it SSO? A role mapped from the identity provider changes at sign-in (`docs/sso-role-mapping.md`): ask them to sign out and in.
5. The audit log shows who changed the matrix or membership and when.

## Fixes
1. Missing access that the plant wants: a tenant admin adds the role or line; we do not edit the database.
2. Too much access: remove the membership or tighten the matrix (tighten only: the safety floor holds).
3. Wrong SSO mapping: fix the group-to-role map, then have the user sign in again.
4. Reply with what changed and who did it.

## Escalate
The matrix and membership look right but the user is still refused: capture the `request_id` from the error the user sees and search the API log for it (the line carries the exact rule that refused).

## Never
Hand out an admin key or a shared login to "unblock" someone.
