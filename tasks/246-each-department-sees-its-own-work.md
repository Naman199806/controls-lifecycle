# 246 Each department sees its own work

Why: the user found that the sidebar still shows everything to everyone, and the matrix confirms it. In `features/access/matrix.json`, an individual in any department opens about 45 of the 59 pages; Quality opens PLC/HMI screens, sourcing, CAD, migrate and add-data. 230 made access enforceable, but its starting values are close to "open to all", and 231's sidebar shows every page you *can* open. The sidebar must show what your department *does*, and access must be narrower.

Own: `packages/rules/src/rules/access.py` and the generated `features/access/matrix.json`, `features/sidebar-prefs/**`, `components/shell/nav-items.ts` (section contents only), `services/api/tests/read_access_inventory.json`, and specs under your own names. Follow the sidebar table now in `docs/departments.md`; it's the agreed list.

1. **Sidebar from relevance, not access:** each department's sidebar is exactly its row in `docs/departments.md`, plus Me. Managers and leads add My team and My department, and admins add Setup. Pins (221) can add any page the person may open, up to 8. Everything else is reachable through search only.
2. **Tighten access** to three tiers per department:
   - **open:** its own rows;
   - **read-only:** shared plant facts (lines, machines, line book, reports, weekly review);
   - **none:** specialist tools outside the department, such as HMI screens, CAD, PLC changes, sourcing, migrate, add-data and connect data for non-controls; ROI and use-cases for non-CI and non-leadership.
   Each cell gets a one-line `why`. Admins can still widen (230), audited.
3. **The server follows:** read routes for "none" pages refuse (403/404). Update the read-route inventory. 230's guard shows "Request access" on the web.
4. **Persona audit table:** CI prints, for each of the 8 departments at individual and manager level, the sidebar items and the open, read-only and none counts. Add a test that each department's individual sidebar has 6–9 items plus Me, and that no department opens more than 30 pages.
5. **Demo:** the persona switcher shows the difference immediately. Quality must not see HMI screens, PLC changes or Spares in its sidebar, and opening them by address shows "Request access".
6. **Update** the nav, personas, sidebar, role-nav and access specs, and list every changed expectation in the PR.

Tests first. Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
