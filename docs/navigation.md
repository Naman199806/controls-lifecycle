# Navigation map (brief 103)

Line first: the line is the home of almost everything. At every level there are at most six choices, and
anything is two clicks or one search away. No URL changed; pages that left the sidebar keep their address
and light up the item that now holds them.

Source of truth (unit-tested, so this page and the app cannot drift silently):

| What | Code | Tests |
|---|---|---|
| Sidebar groups, active item, phone bar | `apps/web/components/shell/nav-items.ts` | `nav-items.test.ts` (every route in `app/` maps to exactly one item) |
| Line sections | `apps/web/features/lines/tabs.ts` | `features/machines/tabs.test.ts` (every `/lines/[id]/…` route maps to one section) |
| Machine sections | `apps/web/features/machines/tabs.ts` | same file (every `/machines/[id]/…` route maps to one section) |
| Context bar (Plant ▾ › Line ▾ › Machine ▾), last line | `apps/web/components/shell/context.ts`, `context-bar.tsx` | `context.test.ts` |
| Search everywhere (Ctrl/⌘ K) | `apps/web/features/search/` | `rank.test.ts` |
| Add data hub cards | `apps/web/components/shell/add-data-cards.ts` | via search tests |
| Browser walk-through | `tests/browser/specs/navigation.spec.ts` | |

## 1. Sidebar: 4 groups, 11 items

| Group | Item | Opens | Also lights up for |
|---|---|---|---|
| Work | Home | `/` | |
| | Lines | the last line you visited, else `/lines` (All lines) | `/plants/*`, `/machines/*`, `/voice/*`, `/reports/*`, `/hmi/*` |
| | Incidents | `/incidents` | |
| | Review (pending badge) | `/review` | |
| | Alerts (unread badge) | `/alerts` | |
| Parts | Spares | `/spares` | |
| | Find a part | `/select` | `/installed-base`, `/devices/*` |
| | Sourcing | `/sourcing` | |
| | Fixtures and brackets | `/cad` | |
| Data | Add data | `/add-data` | `/upload`, `/import/*`, `/capture`, `/walkdown`, `/work-orders/*` |
| Admin | Settings | `/settings/team` | `/settings/*` |

No sidebar item (chrome-free or separate audience): `/login`, `/invite/*`, `/onboarding`, `/design`, `/oem/*`
(the OEM portal).

Collapsed sidebar ("Collapse menu" at the bottom; remembered per browser): icons only, the name as a tooltip
and as the link's accessible name.

Phone (below `md`): a slim top bar (wordmark, pending reviews) and a bottom bar
**Home · Lines · Incidents · Search · More**. More opens the full menu as a drawer.

## 2. Context bar: where am I

On top of every page. On plant, line and machine pages it is a switcher trail:

**Plant ▾ › Line ▾ › Machine ▾**

- Each name links to its hub; each chevron opens a menu of siblings (plus "All plants" / "All lines").
- Switching a line or machine keeps the section you are in: `/lines/A/shift` → `/lines/B/shift`.
- On a line page the third segment is a **Machines ▾** menu.
- It replaces the ad hoc page breadcrumbs on those pages (the shell hides them).
- It remembers the last line per user (localStorage, guarded), which the Lines item and the Add data cards use.
- Off the hierarchy it names the group and page (for example "Work › Incidents") with a "Back to your line" link.
- Right side: the **Search** button (Ctrl K).

## 3. Line hub: 5 sections

| Section | Pages (pills) | URL |
|---|---|---|
| **Overview** (default) | — machines with live state, OEE today, top loss, open incidents and actions, shift status | `/lines/{id}` |
| **Run** | Live · Shift report · Daily meeting | `live`, `shift`, `meeting` |
| **Improve** | Losses & KPIs · Improvements · Simulate · Ask the line | `kpis`, `proposals`, `simulate`, `ask` |
| **Maintain** | Maintenance plan · SOPs · Skills · Safety & quality | `pm`, `sops` (+ `sops/{sopId}`), `skills`, `loto` (+ `loto/*`) |
| **Plan** | Roadmap · Sourcing · From the OEM | `roadmap`, `sourcing`, `oem` |

A section tab opens its first page. Page titles use the pill names; the eyebrow names the line.

## 4. Machine hub: 5 sections

| Section | Pages (pills) | URL |
|---|---|---|
| **Overview** (default) | — header facts, risk, devices, robot section, open actions | `/machines/{id}` |
| **Troubleshoot** | Ask / fault code · Incidents · PLC logic | `troubleshoot`, `incidents` (new), `fault-trace` |
| **Data** | Process · Live · PLC changes | `process`, `/lines/{line}/live?machine={id}`, `changes` |
| **Parts** | Parts and spares · Retrofit · Fixtures | `parts` (new), `retrofit`, `/cad?machine={id}` |
| **Docs** | Manuals · SOPs · HMI view setup | `manuals`, `/lines/{line}/sops`, `/hmi/setup/{id}` |

Machine header: one primary action, **Open incident**, and **More ▾** (Upload PLC project, Export report,
HMI view, Get quotes). The long eyebrow link chain is gone (the context bar carries plant and line).

## 5. Search everywhere (Ctrl/⌘ K)

A modal combobox, also from the context bar button and the phone bar. It finds:

- pages and sections by name or common words ("shift report", "handover", "roadmap", "loto"), scoped to the
  current or last line and, on a machine, its sections;
- machines, lines, plants; installed catalog numbers (punctuation and case ignored: `22fd013` finds
  `22F-D013N104`); fault codes (`e415` finds `E-415`); incidents by title;
- for anything that looks like a part number, "Look up … in Spares".

Ranking (in `rank.ts`): exact label, then label prefix, word prefix, compact match, substring, keyword,
sublabel; every word must match. At most 6 per kind and 30 in all. Data comes from the existing list APIs,
capped (50 plants, 200 lines, 400 machines; devices and fault codes from the first 40 machines; 200
incidents), loaded on first open and cached for a minute. Works in mock mode.

Keyboard: arrows move, Enter opens, Escape closes and returns focus. The listbox uses
`aria-activedescendant`, results are grouped with labels, and a live region states the count.

## 6. Voice

A floating mic button, bottom right: on line and machine pages at every width, and on every page at phone
width. It opens voice mode for the current line (a machine's line, or the last line), else the line picker.
Voice is no longer in the sidebar; search also finds "Voice mode".

## 7. Add data hub (`/add-data`)

Cards: Upload files (L5X/AML/GX/robot/manuals) · Import assets · Import work orders · MES and downtime ·
Process data · HMI alarms · Capture nameplate · Walkdown · Integrations. Line- and machine-scoped imports
open on your last line. Existing pages stay where they were; empty states point here.

## Where every old page now lives

| Old sidebar item | Now |
|---|---|
| Plants | Context bar (Plant ▾ › All plants), search, "Plants" button on All lines |
| Installed base | Under Find a part (active state), search |
| Select a part | Renamed **Find a part** |
| Upload, Import assets, Capture, Walkdown, Work orders | **Add data** hub cards |
| Voice | Floating mic button, search |

| Old line tab | Now |
|---|---|
| Machines | Overview |
| KPIs | Improve › Losses & KPIs |
| Live, Shift, Meeting | Run › Live / Shift report / Daily meeting |
| Improvements, Simulate, Ask | Improve › Improvements / Simulate / Ask the line |
| Maintenance, SOPs, Skills, Safety & quality | Maintain › … |
| Roadmap, Sourcing, From the OEM | Plan › … |

| Old machine tab | Now |
|---|---|
| Overview | Overview |
| Troubleshoot, Incidents, PLC logic | Troubleshoot › Ask / fault code / Incidents / PLC logic |
| Process, Live, PLC changes | Data › … |
| Retrofit, Parts (CAD) | Parts › Retrofit / Fixtures (and new Parts and spares) |
| Manuals | Docs › Manuals (and SOPs, HMI view setup) |
