# 183 One role, and each role sees only what it needs

Why (founder, Dec 12, with a screenshot): the sidebar "Workspace" says Manager while the Home header says Maintenance. Two controls for the same idea confuse people. And every role still sees every section; a manager, a maintenance tech and a line owner should each see only what they need.

Decisions (made, do not reopen):
- **One role, one control.** `Persona` (engineer | manager | maintenance, `features/personas`) and `Role` (line-owner | manager | maintenance, `features/roles`) are the same thing, 1:1 (engineer = line owner). Make the persona the single source of truth: `useRole()` reads and writes the persona; the stored `rl.role.v1` preference is migrated once into the persona and then ignored. Labels everywhere: "Plant manager", "Maintenance", "Line owner".
- **Where it is switched:** the sidebar control (today "Workspace") becomes "Role" with those three labels. Remove the role switch from the Home header; Home's title keeps "Home · <role>" and gets a small "Change role" link that focuses the sidebar control. The first-visit "What do you do here?" picker sets the same persona.
- **Each role sees only its sections.** Define per role, in `components/shell/nav-items.ts` (and `docs/module-map.md`), which sidebar sections and items it sees. Starting point, adjust only with a reason in the PR:
  - Plant manager: Home, My line (Plants and lines, Results), Improve, Reports and results, Inbox. Not Fix, Parts details, Data & setup, More tools.
  - Maintenance: Home, Fix (stops, work orders, my work, incidents), Parts, Machines, Floor view, Walkdown, Inbox. Not Improve, Results, Data & setup.
  - Line owner: Home, My line (overview, handover, machines, floor), Fix (stops, work orders), Improve, Inbox. Not Data & setup, admin pages.
  - Admin or owner scope (tenant settings): also Data & setup and Admin, whatever the role.
- **Hidden is not blocked:** a page outside the role still opens by its URL (links from the inbox, a shared link), with a thin banner "This page is usually used by <role>. Switch role" — no 404, no permission change (API scopes still decide what anyone may do).
- **Search (Ctrl K):** pages outside the role are not listed; records (machines, faults, parts, work orders) still are.
- **Line "More" tabs:** the same rule; each role sees its tabs.
- Every Home role card and the tour use the same role.

Own: `features/roles/**`, `features/personas/**` (switching only), `components/shell/**` (sidebar, nav-items, header), `features/home/role-home-view.tsx` and `home-gate.tsx`, `features/search/**` (page filter only), `features/tour/steps.ts` (role pick only), `docs/module-map.md`, browser specs under your own names; update existing specs that assert the old two controls.

Tests first: unit tests for the persona⇄role mapping and migration, and for each role's visible nav items; browser specs: one control (no header switch), switching role changes Home and the sidebar without reload, a manager does not see Fix or Data & setup, an admin sees Data & setup, a hidden page still opens by URL with the banner.

Done means: web tests, tsc, lint, your specs and `sidebar`, `navigation`, `tidy-navigation`, `home-by-role`, `ui-regressions`, `inbox` pass, one file at a time with `--workers=1` (8 GB machine; if memory runs out, push and open the PR and let CI run them). Normal PR. Report under 200 words.
