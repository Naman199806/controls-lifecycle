# 230 Access by role and department, enforced everywhere

Why (audit, Dec 16): of 223 pages, only 2 check who is looking. "More tools" lists every page to everyone, and any page opens by its address. Roles are still the old 5 (manager, maintenance, line owner, quality, controls), so the 8 departments in `docs/departments.md` (process engineering, continuous improvement, NPI, plant leadership) have no role at all. The server checks writes (206) and people visibility (223 `can_see`), but the web app shows everything.

Own: `features/access/**`, `apps/web/middleware.ts` (new), `services/api/src/api/routes/access.py`, `packages/rules/src/rules/access.py`, store module `access.py`, migration `0230_access.sql`, and specs and e2e under your own names. 231 owns `components/shell` and `nav-items.ts` this round: put any nav change under Integration notes and expose `canOpen(pageKey)` for 231 to use. Read 206's permission inventory and 223's org.

1. **Roles = department + level.** Derive a person's role from their 223 position: the department (8 keys) plus the level (individual, lead, manager, director). Admin is a flag on top. Keep the old 5 roles as aliases so saved prefs and specs keep working.
2. **Page access matrix**, a fixed rule in `rules/access.py` and one row per page key from the module map:
   - access is `open`, `read-only` or `none` per department and level;
   - a short `why` per row;
   - starting point: everyone opens Home, Me, Tickets, Projects, Line book, Machines and their own lines;
   - Settings, Org, KPI library edit, Admin and the contribution module follow 206 keys and 229's switch;
   - department pages open to that department's chain plus plant leadership;
   - people pages go through `can_see`.
   Plant admins can widen a page for a role (never narrow below what the server needs), and every change is audited.
3. **Enforce on the web:** middleware plus a page guard. A page you can't open shows "You don't have access to <page>. Ask <admin name>" with a **Request access** button that makes an admin ticket. Never show a blank or broken page. Read-only pages hide write buttons, and the server still refuses writes.
4. **Enforce on the server:** every read route that returns another person's or department's data checks the same matrix. Add a test that walks the OpenAPI read routes and asserts each one has a decision (as 206 does for writes).
5. **Demo mode:** the persona switcher applies the same matrix, so a demo shows what each role really gets.
6. **Audit spec:** for each of 9 personas (8 departments plus admin), visit every route in the module map and assert open, read-only or blocked against the matrix. Output a table artifact in CI.
7. **Tests first:** the matrix rules, role derivation, the admin widening limits, the guard, and the read-route coverage test.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
