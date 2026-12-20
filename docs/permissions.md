# Who can do what (brief 206)

One answer to "who can change a setpoint, see a restricted ticket, or open the board without logging in?", and a log of it.

## The matrix
Code: `packages/store/src/store/permissions.py` (`ACTIONS`). Screen: Settings > Permissions. Fixed rules, no AI.

Roles are the five app roles (a persona under another name): plant manager, maintenance, line owner, quality, controls.
Areas and actions: tickets (create, comment, assign, close, see restricted), projects (edit, post status), line book (edit
general, propose change, approve per controlled section type: settings, recipe, safety, quality spec, SOP steps, PLC version,
substitution/BOM), teams and routing (edit), connections (edit), plant settings (edit).

- **Defaults are fixed.** An admin can only TIGHTEN: remove a role from an action for the whole plant or for the members of
  one team (`permission_override`, deny rows only). There is no allow row, so nobody can loosen a default.
- **Safety floor.** Roles in `Action.floor` (the approvers a controlled line-book change always needs) cannot be removed, and
  every action keeps at least one role.
- **Owners and admins pass every check**, so tightening can never lock the plant out. Changing permissions, managing links and
  reading the audit trail are admin-only (`ADMIN_ONLY`), not part of the matrix.
- Service principals (API keys, the collector) are decided by their scopes alone: the matrix is about people.
- `tickets.see_restricted` is an extra gate; the row-level security of restricted tickets (brief 195) always applies too.

## Enforcement
`api.core.permissions.require_permission(action)` is the one dependency (scope check first, then the matrix):

```python
@router.post("/tickets/{id}/status")
def set_status(id: UUID, principal=Depends(require_permission("tickets.close"))): ...
```
A refusal is a 403 naming what the role cannot do. `tests/test_write_route_permissions.py` lists every POST/PUT/PATCH/DELETE
route of the real app against `tests/inventory/<route module>.json` (one small file per route module, brief 298): a new write route with no decision, a route that lost its
check, or a stale entry fails the test. Statuses: `checked`, `pending` (a matrix area owned by another brief; the action it
needs is recorded), `scope_only` (outside the matrix, an API scope decides, or public by design).
Regenerate on purpose with `python services/api/tests/test_write_route_permissions.py --write`.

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
