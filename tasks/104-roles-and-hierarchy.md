# 104 Role workspaces and a strict Plant › Line › Machine hierarchy

Why (founder feedback, Dec 8): 1) each engineer owns a line and should open straight into *their* line; 2) managers want KPIs and the story behind them (especially big downtime), not technical detail; 3) maintenance technicians need a simple work view, not everything an engineer sees; 4) navigation must follow the plant: anything about a machine (its KPIs, PMs, process, incidents, parts, PLC) lives under that machine, anything about a line under the line, anything plant-wide under the plant. Builds on brief 103's shell (sections, context bar, search). Keep all URLs working; add redirects only where a page moves.

This brief OWNS: `apps/web/components/shell/**`, `apps/web/components/ui/**` (nav primitives), `apps/web/features/{lines,machines,personas,home,search}/**`, `apps/web/app/page.tsx`, `apps/web/app/{plants,lines,machines}/**/page.tsx` (layout and placement only), new machine-scoped pages that wrap existing feature views, `db/migrations/0037_personas.sql` (tenant tables, RLS: `member_profile` user_id, persona engineer|manager|maintenance, home_line_id, line assignments `line_owner` (line_id, user_id, role owner|member)), `packages/store/src/store/personas.py` + tests, `services/api/src/api/routes/personas.py` + tests, `tests/browser/specs/personas.spec.ts`, `docs/navigation.md`, `docs/screenshots/104/**`. Feature views (kpis, pm, process, incidents, etc.) may get a `machineId` filter prop if they lack one; keep their logic.

## 1. Personas (UI shaping, not a security boundary)
- `member_profile.persona`: engineer (line owner), manager, maintenance. Default from tenant role (owner/admin → manager, member → engineer); user can switch in the user menu; admins assign in Settings → Team, plus line ownership (who owns which line).
- Permissions stay the API scopes; personas only choose the landing page, nav and density. Anyone can still reach any page they are allowed to via search.

## 2. Three landing pages
- **Engineer / line owner → My line** (`/lines/{home_line}` Overview): opens on their line; switcher to other owned lines; everything as today, organised by section 3.
- **Manager → Plant scorecard** (`/` for managers): one card per line: OEE today and 30-day trend, downtime hours and cost this week, top loss, open incidents (count + oldest), shift status; lines sorted by downtime cost; a red banner for any line with abnormal downtime (rule: today's downtime > 2× its 30-day median, stated). Click a line → **Line story** (`/lines/{id}/story`): KPI trend, Pareto, the AI weekly narrative ("what happened, why, what we are doing", every number from rules, cited), top improvement with payback, roadmap risk. No device tables, PLC, or part numbers on manager pages.
- **Maintenance → My work** (`/my-work`): today for my lines: open incidents (assigned to me first), PMs due today/overdue for my machines, work orders, quick fault-code box (→ troubleshoot), scan/QR to open a machine, parts lookup with stock, big buttons, voice. No KPIs charts, no roadmap, no PLC diffs (they can still open them from a machine).

## 3. Strict hierarchy (where things live)
- **Plant**: Overview (line scorecards), Roadmap roll-up, Sharing (OEM), Add data for the plant.
- **Line**: Overview · Performance (line KPIs & losses, Live, Shift report, Daily meeting) · Improve (Improvements, Simulate, Ask the line) · Plan (Roadmap, Sourcing) · People & standards (SOP library, Skills, Safety & quality overview). Line pages show roll-ups of machine data with links down; they never host machine-specific tools.
- **Machine**: Overview · Performance (machine OEE/availability, downtime by reason, MTBF/MTTR, Live state, Process parameters) · Maintenance (PM plan **for this machine**, work orders, Incidents, LOTO records) · Troubleshoot (fault code/ask, PLC logic, PLC changes) · Parts (parts & spares, retrofit, fixtures, quotes for this machine) · Docs (manuals, SOPs for this machine, HMI view).
- Move: PM plan from line → machine (line Maintain becomes a roll-up "PMs due across the line" linking to machines); machine KPIs into Machine › Performance (filter existing KPI view by machine); incidents for a machine under Machine › Maintenance; LOTO per machine. Old URLs redirect to the new place.
- Sidebar per persona: manager: Home (scorecard), Lines, Incidents, Reports; maintenance: My work, Incidents, Find a part, Spares; engineer: as brief 103. Settings for admins.

## 4. Fixes from founder screenshots
- Context-bar switchers and More menus already fixed in hotfix #117 (fixed-position menus); keep that behaviour and add a browser test that opens each switcher and picks a sibling machine.

## Done means
Unit tests for persona defaults, landing resolution and route→section mapping (every route maps to exactly one place in the hierarchy); store/API tests incl. RLS for 0037; browser spec logs in as each persona (mock mode) and checks landing page, nav items, and that manager pages show no catalog numbers or PLC terms. Screenshots per persona (1440 and 390). `docs/navigation.md` updated with the persona map. Lint/test/build/check:api, e2e. PR, report under 200 words.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file brief 105 owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.

## Addendum (founder feedback, Dec 8, 13:20): supersedes conflicting points above
1. **Line first.** Every persona starts by choosing a line. "Lines" opens a line picker (cards per line: plant, owner, OEE today, open incidents); once a line is chosen, everything else is inside it. The context bar always shows the current line. Users with one line skip the picker.
2. **Multiple lines per owner; a plant has many lines.** An engineer can own several lines: on first login (and in Settings → My lines) they pick which lines they own from the plant's list (admins can confirm/override). The picker shows "My lines" first, then "All lines in <plant>".
3. **Managers choose lines too.** The manager scorecard has a line filter (all / pick lines, remembered); the line story opens for the chosen line.
4. **Machine sections (6, replaces section 3's machine list):** Overview · Performance (KPIs, downtime, live, process) · Maintenance & history (PMs for this machine, work orders, incidents, downtime log, LOTO, PLC changes, a single dated history timeline of everything that happened to the machine) · Troubleshoot (fault code/ask, PLC logic) · Parts (spares with stock, retrofit, fixtures, quotes) · Knowledge (editable machine notes and manuals, SOPs, drawings: built by brief 106; add the tab and a placeholder page that brief 106 replaces).
5. **Line sections (5):** Overview · Run (live, shift report, meeting) · Improve (KPIs & losses, improvements, simulate, ask) · Plan (roadmap, sourcing) · Engineering (library, FMEAs, DOE, designs & fixtures, SOPs, skills, safety: built by brief 106; add the tab and placeholder).
