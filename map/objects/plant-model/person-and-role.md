---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: Who a person is and what they may do: tenant role, line role, org seat and permission actions.
entity: services/api/src/api/core/permissions.py
---

# Person and role

There is no single user table: a person is a Supabase `auth.users` row plus a tenant role, line roles and an org seat.

## Why this shape

Three axes answer three questions: what may you do in this company (`tenant_member.role`), on this line (`line_member.role`), and where do you sit (`org_person`, `org_position`). Every write route is in one group of `core/write_rules.py` and one app-wide guard checks the group's action for people; `require_permission` stays for checks inside a route.

## Shape

- Tenant role: owner, admin, member, viewer (`0001_core_schema.sql:19`).
- Line role: owner, engineer, maintenance, operator, viewer, contractor (`0057_line_members.sql:20`).
- Org seat: `org_person` and `org_position` (`0223_org.sql:27`, `:37`).
- Route guard: `enforce_write_rules` (`core/write_rules.py`), `require_permission(action, scope)` and `DbPermissionResolver` (`core/permissions.py:62`, `:37`).

Citations: `db/migrations/0001_core_schema.sql:16`; `db/migrations/0057_line_members.sql:15`; `db/migrations/0223_org.sql:27`; `services/api/src/api/core/permissions.py:62`; `packages/store/src/store/access.py`

## Connected to

- **Job (briefs 330, 335):** `member_profile.job` (operator, technician, supervisor, engineer, manager, quality, controls), set by an invite, an owner or admin, or the identity provider. One table maps it to persona, line roles and the permission role (`packages/store/src/store/tenants.py`, mirrored in `apps/web/features/personas/jobs.ts`). **The permission role is read from the job, never from the persona** (the view a person picks). No job: floor work only. A trigger (`0335_job_is_given.sql`) stops a member writing their own job. It decides permissions and Home, never RLS tenancy.
- **Menu (brief 375):** a role decides what the sidebar starts with, never what may be opened. Home, the person's pins and the role's start entries make at most seven with All pages (`apps/web/features/sidebar-prefs/start.ts`, keyed by department; an operator job has its own list). A page added to the menu is found under All pages without further work. Settings groups and the staff-only pages: `apps/web/features/tenants/settings-groups.ts`.
- **Name and email:** `member_contacts()` (`0330_people_jobs.sql`): the name given when joining, else the sign-in's, else the org chart's. Members see names; only owners and admins see emails.
- **Floor settings (briefs 304, 319):** language (English or Spanish), glove mode and glare mode follow the person (`user_locale`, `0319_floor_settings.sql`; `GET/PUT /me/floor-settings`). The browser copy is a cache; the account wins at sign-in and a signed-out kiosk keeps its own (`apps/web/features/floor-mode/account.ts`). Words in `apps/web/messages/`; review sheet `docs/spanish-review.csv`.
- **owned-by:** [tenant](../plant-model/tenant.md)
- **joins:** [department](../plant-model/department.md), [line](../plant-model/line.md)
- **looks-like-but-is-not:** the ownership `handover` row (a person leaving a line), see [handover](../work/handover.md)

## If you change this

- **Hits:** a new job changes both job tables (store and web); every route's permission list (`core/write_rules.py`), the web's `features/write-access` gates, the role table in `docs/pilot/security-overview.md`, the permissions page, SSO role mapping and SCIM, onboarding.
- **Does not hit:** what a role may see inside the database (RLS only knows tenants; role checks live in the API).

## Points in from outside

- **The customer's identity provider** (SSO and SCIM, `0248_sso_saml_scim.sql`, `routes/scim.py`) maps roles in: renaming a role here silently breaks their mapping.

## Surfaces

| Surface | Role |
|---|---|
| API every route | checks permissions |
| Web admin and `me` | reads |
| IdP via SSO or SCIM | maps roles in |

## See

- Source: [services/api/src/api/core/permissions.py](../../../services/api/src/api/core/permissions.py)
- As-built: [docs/permissions.md](../../../docs/permissions.md), [docs/sso-role-mapping.md](../../../docs/sso-role-mapping.md)
