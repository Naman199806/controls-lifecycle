# 223 Org chart: every department, reporting lines and dotted lines

Why: a plant isn't just line owners and maintenance. Fifteen or more departments run it, and each person reports up a chain. Racklore rolls up by place today (line → plant → company, 219). This brief adds the people side: who reports to whom, in which department, and who works on which line. Briefs 224–227 build KPIs, goals, manager views and department work on top of it, so get this model right.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

Own: new `features/org/**`, `app/settings/org/**`, `packages/store/src/store/org.py`, `services/api/src/api/routes/org.py`, migration `0223_org.sql`, `packages/rules/src/rules/org.py`, and specs and e2e under your own names. Reuse teams (200), permissions (206) and invites. 221 owns `components/shell`: put any sidebar change under Integration notes.

1. **Departments:** a starter catalog the admin can rename, hide or add to:
   - Plant leadership
   - Production
   - Maintenance and reliability
   - Quality
   - Controls and automation
   - Manufacturing / process engineering
   - Industrial engineering and continuous improvement
   - EHS (safety and environment)
   - Planning and scheduling
   - Materials and logistics (warehouse, receiving, shipping)
   - Purchasing
   - Tooling
   - Facilities and utilities
   - NPI / launch
   - IT/OT
   - HR and training
   - Finance (plant controller)
   A department can exist at company level (shared across plants) or at plant level.
2. **Positions:** a person holds one position, made of a title, a department, a plant (or company) and a level (director, manager, lead, individual). A person can move positions, and the history is kept.
3. **Solid line:** each person reports to one manager. Block cycles. A person with no manager sits at the top. Moving a manager moves their whole subtree.
4. **Dotted lines:** a person can also work for lines, areas or projects outside their chain. Examples: a maintenance tech assigned to Filler line 1, or a quality engineer supporting a launch. The dotted-line owner sees that person's work *on that line or project* only, not their whole scorecard.
5. **Ownership:** a position owns places and things: lines, areas, machines, teams, processes (for example "supplier quality for plant A"). 224 builds KPIs from this. Show unowned lines and machines as gaps.
6. **Setup:** Settings › Org has a tree view (drag to move), a list view, and CSV import (email, title, department, plant, manager_email; an optional dotted_line column). Validate the CSV and show a preview with errors before applying it. Show an "Org health" panel listing people with no department, lines with no owner, managers with over 25 direct reports, and vacant positions.
7. **Visibility:** compute subtree visibility on the server. You see your solid-line subtree, plus your dotted-line work slices. Admins and the operations role see everything. Expose a reusable `can_see(viewer, person)` for 224–226, and add the routes to the permission inventory.
8. **Demo:** a labelled sample org of about 60 people across 2 plants and every department, including dotted lines.
9. **Tests first:** cycles, moving a subtree, dotted-line slice visibility, CSV validation, and org health rules. API tests that peers and people above you get 403/404. A browser spec for the tree, the CSV preview and org health. An e2e scenario.

Done means: web tests, tsc, touched Python tests, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
