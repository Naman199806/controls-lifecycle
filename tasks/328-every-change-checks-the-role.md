# 328 Every change checks the person's role

Over 500 write routes are `scope_only` in `services/api/tests/inventory/`: a coarse API scope is the only guard. Since brief 325 a member's scopes come from their company role, so any ordinary member can, for example, change the company's data retention (`PUT /settings/data-retention`) or lock a pilot's baseline. A viewer is already limited to read scopes. Plant IT will ask who can change what.

1. Go through every `scope_only` and `pending` write route and put it in one of four groups, in the inventory: company setting (owner or admin), plant setup (a named permission-matrix action), floor work (any member: log a stop, write a note, hand over), own record. Public token links, collector ingest and OEM routes keep their own rule and say which.
2. Enforce it: company settings and plant setup get `require_permission`, with new matrix actions only where none fits. Floor work must not get harder for an operator.
3. A test that signs in as owner, admin, member, operator and viewer and calls one route of every group, asserting allowed and refused. A new write route without a group fails the build.
4. The web hides or disables what the person cannot do and says who can. No button that ends in a 403.
5. One table in `docs/pilot/security-overview.md`: role against what they can change, generated from the inventory so it cannot go stale.

API keys and service principals behave as before. Owns: the inventory, `core/permissions.py`, the permission rules and the route guards. List any route whose behaviour changed for an existing role.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
