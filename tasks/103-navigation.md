# 103 Navigation and information architecture: one clear map, line first

Why: the founder (and any plant user) finds navigation confusing. We added ~25 features in three days: the sidebar is a flat list of 17 items, a line has 15 tabs, a machine 10, and headers are crowded with buttons. Users must always know where they are, see at most ~6 choices at each level, and reach anything in two clicks or one search. Line-first: the line is the home of almost everything.

This brief OWNS (and may edit) the shell and navigation everywhere: `apps/web/components/shell/**`, `apps/web/components/ui/**` (new nav primitives only), `apps/web/features/lines/**`, `apps/web/features/machines/**`, `apps/web/app/layout.tsx`, `apps/web/app/page.tsx`, every `apps/web/app/**/page.tsx` header/tabs/breadcrumbs (layout only; do not change feature logic), `apps/web/features/voice/**` (floating button only), new `apps/web/features/search/**`, `tests/browser/specs/navigation.spec.ts`, `docs/navigation.md`, `docs/screenshots/103/**`. Keep all existing URLs working (no route renames; add redirects only if a page is merged). No backend changes, no migrations.

## 1. Sidebar: 4 groups, 11 items max
- **Work**: Home · Lines · Incidents · Review (badge) · Alerts (badge)
- **Parts**: Spares · Find a part (Select a part; also searches installed base) · Sourcing · Fixtures and brackets
- **Data**: Add data (one hub page `/add-data` with cards: Upload files (L5X/AML/GX/robot/manuals), Import assets, Import work orders, MES and downtime, Process data, HMI alarms, Capture nameplate, Walkdown, Integrations link). Existing pages stay; the hub links to them.
- **Admin**: Settings
Plants, Installed base, Upload, Import assets, Capture, Walkdown, Work orders and Voice leave the sidebar (reachable from the hub, the context switcher, search, or the line/machine pages). Group labels small caps; collapsed sidebar shows icons with tooltips; phone: bottom bar with Home · Lines · Incidents · Search · More.

## 2. Context bar (top): where am I
Breadcrumb switcher: **Plant ▾ › Line ▾ › Machine ▾**: each segment is a dropdown to jump to a sibling. Remembers the last line per user (localStorage, try/catch) so Lines opens straight to it, with "All lines" one click away. Replaces the ad hoc Breadcrumbs on pages.

## 3. Line hub: 5 sections, sub-tabs inside
Primary tabs (always 5): **Overview · Run · Improve · Maintain · Plan**; a secondary pill row under the active section:
- Overview (default): machines with live state, OEE today, top loss, open incidents and actions, shift status (one screen, links into the sections)
- Run: Live · Shift report · Daily meeting
- Improve: Losses & KPIs · Improvements · Simulate · Ask the line
- Maintain: Maintenance plan · SOPs · Skills · Safety & quality
- Plan: Roadmap · Sourcing · From the OEM
Map every existing `/lines/{id}/...` route to its section (active state from the URL). Counts as badges only where cheap.

## 4. Machine hub: 5 sections
**Overview · Troubleshoot · Data · Parts · Docs**, sub-pills:
- Overview: header facts, risk, robot section, open actions
- Troubleshoot: Ask/fault code · Incidents · PLC logic
- Data: Process · Live · PLC changes
- Parts: Parts and spares · Retrofit · Fixtures
- Docs: Manuals · SOPs · HMI view setup
Machine header keeps one primary action (**Open incident**) plus a **More ▾** menu (Export report, HMI view, Get quotes). Remove the long eyebrow link chain.

## 5. Search everywhere (Ctrl/⌘ K)
Command palette: machines, lines, plants, catalog numbers (installed and catalog), fault codes, incidents by title, and every page/section by name ("shift report", "roadmap"). Keyboard and screen-reader friendly. Uses existing list APIs with small caps on results; mock mode works.

## 6. Voice as a floating button
A mic button bottom-right on phone widths and on machine/line pages, opening the voice mode for the current line/machine. Not in the sidebar.

## 7. Consistency
One page header pattern (title, one-line description, one primary action, More menu). Same names as the sidebar/sections everywhere. Empty states point to the Add data card that fills them.

## Done means
- `docs/navigation.md`: the full map (sidebar, line sections, machine sections, where every old page now lives).
- Unit tests for the nav model (groups, active state for every route), line/machine section mapping (every existing route maps to exactly one section), and search ranking.
- Browser spec: open Home → switch line in context bar → visit each line section and machine section → Ctrl+K to a fault code → back; check focus order and that no page shows more than 6 primary tabs.
- Before/after screenshots (desktop 1440 and phone 390) for Home, a line, a machine, Add data, search.
- `npm run lint && npm test && npm run build && npm run check:api`, `pytest tests/e2e`. Commit, push, PR. Final report under 200 words.
