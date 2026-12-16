# 231 A sidebar with real hierarchy: Me, My area, Work, Know, Setup

Why (audit, Dec 16): the sidebar is Home, a few pins, and one "More tools" fold holding about 40 pages under 6 sub-headings. Personal pages are buried: My scorecard hides behind Goals, and your own contribution page isn't linked at all. Duplicates confuse people: Review vs Weekly review, Plants and lines vs Plant overview, Add data vs Connect data. Nothing shows where you are: company › plant › department › line.

Own: `components/shell/**`, `components/shell/nav-items.ts`, `features/sidebar-prefs/**` (extend 221), `features/breadcrumbs/**`, and specs under your own names. Use 230's `canOpen(pageKey)`; until it merges, fake it in your tests. 232–234 add pages: they list their keys under Integration notes, and you place them.

1. **Five fixed sections**, in this order, each collapsible:
   - **Me:** My work, My scorecard, My contribution, My goals, My alerts. 232 builds the hub; link to `/me`.
   - **My area:** depends on role. Line owner: My lines (233). Manager or lead: My team, My department. Plant leadership: Plant (234). Maintenance: My machines.
   - **Work:** Tickets, Projects, PM, Operator rounds, Changeovers, Department queue.
   - **Know:** Line book, Machines, Parts, Reports, KPI library.
   - **Setup** (admins and data roles): Connect data, Data health, Org, Settings, Admin.
   Pins (221) stay, as a "Pinned" strip above the sections, limited to 8.
2. **Show only what you can open** (230). There is no "More tools" dump. Search (Ctrl+K) finds any page you can open.
3. **Merge the duplicates:** Weekly review absorbs Review (Review becomes a tab of it); Plant overview and Plants and lines become one Plant page (234 owns the content); Add data and Connect data become one Connect data page with an Uploads tab. Keep old addresses as redirects.
4. **Context bar and breadcrumbs** on every page: company › plant › department › line › machine, with sibling switchers (reuse the 208 menu). A breadcrumb level you can't open shows as plain text, not a link.
5. **Role defaults** per department from `docs/departments.md`. Admins still set plant defaults and up to 3 locks (221). Me and My area can't be removed.
6. **Update** the nav, personas and sidebar specs and the audit, and list every changed expectation in the PR.
7. **Tests first:** section building per role, hiding by `canOpen`, redirects, and breadcrumbs for each depth.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
