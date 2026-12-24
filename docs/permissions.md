# Who can do what (brief 206)

One answer to "who can change a setpoint, see a restricted ticket, or open the board without logging in?", and a log of it.

## The matrix
Code: `packages/store/src/store/permissions.py` (`ACTIONS`). Screen: Settings > Permissions. Fixed rules, no AI.

Roles are the five app roles (a persona under another name): plant manager, maintenance, line owner, quality, controls.
Areas and actions: tickets (create, comment, assign, close, see restricted), projects (edit, post status), line book (edit
general, propose change, approve per controlled section type: settings, recipe, safety, quality spec, SOP steps, PLC version,
substitution/BOM), teams and routing (edit), connections (edit), plant settings (edit; and since brief 328 set up lines and
machines, maintenance plans and machine records, quality limits, spares and buying, import files).

Someone who is on lines only as operator or viewer may not do plant setup (`SETUP_ACTIONS`); their floor work is unchanged.
A company `viewer` passes no action. A person picks their own persona (their plant role) and an admin can change it, so
company settings are owners and admins only (`company.settings`) and never depend on it.

- **Defaults are fixed.** An admin can only TIGHTEN: remove a role from an action for the whole plant or for the members of
  one team (`permission_override`, deny rows only). There is no allow row, so nobody can loosen a default.
- **Safety floor.** Roles in `Action.floor` (the approvers a controlled line-book change always needs) cannot be removed, and
  every action keeps at least one role.
- **Owners and admins pass every check**, so tightening can never lock the plant out. Changing permissions, managing links and
  reading the audit trail are admin-only (`ADMIN_ONLY`), not part of the matrix.
- Service principals (API keys, the collector) are decided by their scopes alone: the matrix is about people.
- `tickets.see_restricted` is an extra gate; the row-level security of restricted tickets (brief 195) always applies too.

## Enforcement (brief 328)
`api/core/write_rules.py` lists every POST/PUT/PATCH/DELETE route in one group: company setting (owner or admin), plant setup
(a named action), floor work (any member), own record, or a route that keeps its own rule (public link, collector, OEM
portal, record owner...). One app-wide guard, `enforce_write_rules`, applies the group's action to signed-in people; API
keys and service principals are decided by their scopes. `require_permission(action)` stays for routes that need it in the
handler. A refusal is a 403 naming what the role cannot do, and an audit row.

`tests/test_write_route_permissions.py` fails on a write route with no group, and generates the per-module inventory and the
role table in `docs/pilot/security-overview.md` (`--write`). In the web, `features/write-access` `<Needs action>` switches off
what the person cannot do and says who can.

## Where a person's role comes from (brief 335)
What a person **sees** and what they **may do** are separate. The view (persona) is their own choice. The permission role
is read from the job an owner or admin gave them (or their identity provider):

| Job | Permission role |
|---|---|
| Operator, or no job | Operator: floor work only (create, comment, assign and close tickets; general line-book pages; propose a change; project status posts) |
| Technician | Technician |
| Supervisor, Engineer | Supervisor or engineer |
| Manager | Manager |
| Quality | Quality |
| Controls | Controls |

Owners and admins pass every check whatever their job. A viewer only reads. Migration `0335_job_is_given.sql` wrote every
existing member's role down as a job, so nobody lost anything.

## Audit
Every mutating request writes an `audit_log` row (middleware, brief 101): who, when, route, target, status, request id, and now
the **IP address and device type** (phone, tablet, computer, script; never the raw user agent). Routes add a **before/after
summary** with `api.core.audit_context.note_change(request, before=..., after=...)`. Permission, security and link changes
also write an explicit same-transaction row (`permissions.changed`, `plant_security.changed`, `link.created`, `link.revoked`).
Refused attempts are rows too (status 403, `permission` and `refused` in the detail). The table is append-only (trigger plus
row-level security). Settings > Audit filters by person, line, date, kind, area and text, and exports CSV.

## Links without login
Settings > Links lists every shift-board and guest link: who made it, when, when it expires, last opened (and how often), with
a one-click revoke. Defaults: boards expire after 30 days, guests after 7 (guest cap 14). Create through
`POST /settings/links` so the defaults apply; the public pages call `store.permissions.touch_link` to record an open.

## Session timeout
`GET/PUT /plants/{plant_id}/security`: idle minutes before sign-out, 15 to 1440, default 480. Served by the API; the web session
reads it. SSO role mapping: see `docs/sso-role-mapping.md`.
