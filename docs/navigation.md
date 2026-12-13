# Navigation map (briefs 103, 104)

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
| Personas: landing, sidebar, line picker | `apps/web/features/personas/logic.ts`, `nav-items.ts` (`navGroups`, `phoneBar`) | `logic.test.ts`, `nav-items.test.ts` |
| Browser walk-through | `tests/browser/specs/navigation.spec.ts`, `personas.spec.ts` | |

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

## 3. Line hub: 5 sections (brief 104 addendum)

| Section | Pages (pills) | URL |
|---|---|---|
| **Overview** (default) | — machines with live state, OEE today, top loss, open incidents and actions, shift status | `/lines/{id}` |
| **Run** | Live · Shift report · Daily meeting · PMs due (roll-up; each row opens the machine's PM plan) | `live`, `shift`, `meeting`, `pm` |
| **Improve** | KPIs & losses · Line story · Improvements · Simulate · Ask the line | `kpis`, `story`, `proposals`, `simulate`, `ask` |
| **Plan** | Roadmap · Sourcing · From the OEM | `roadmap`, `sourcing`, `oem` |
| **Engineering** | Library (placeholder, brief 106) · SOPs · Skills · Safety & quality | `engineering`, `sops` (+ `sops/{sopId}`), `skills`, `loto` (+ `loto/*`) |

A section tab opens its first page. Page titles use the pill names; the eyebrow names the line.

## 4. Machine hub: 6 sections (brief 104 addendum)

Strict hierarchy Plant › Line › Machine: anything about one machine lives on the machine.

| Section | Pages (pills) | URL |
|---|---|---|
| **Overview** (default) | — header facts, risk, devices, robot section, open actions | `/machines/{id}` |
| **Performance** | OEE & downtime · Live · Process | `performance` (new), `/lines/{line}/live?machine={id}`, `process` |
| **Maintenance & history** | History (one dated timeline) · PM plan · Work orders · Incidents · Downtime log · LOTO · PLC changes | `history`, `pm`, `work-orders`, `incidents`, `downtime`, `loto` (all new but incidents), `changes` |
| **Troubleshoot** | Ask / fault code · PLC logic | `troubleshoot`, `fault-trace` |
| **Parts** | Parts and spares · Retrofit · Fixtures · Quotes | `parts`, `retrofit`, `/cad?machine={id}`, `/sourcing/new?machine={id}&line={line}` |
| **Knowledge** | Notes (placeholder, brief 106) · Manuals · SOPs · HMI view | `knowledge`, `manuals`, `/lines/{line}/sops`, `/hmi/setup/{id}` |

Machine header: one primary action, **Open incident**, and **More ▾** (Upload PLC project, Export report,
HMI view, Get quotes). Old line links redirect: `/lines/{id}/pm?machine=M` → `/machines/M/pm`,
`/lines/{id}/kpis?machine=M` → `/machines/M/performance`, `/lines/{id}/loto?machine=M` → `/machines/M/loto`.

Plant hub (`/plants/{id}`): Overview · Roadmap · Sharing · Add data.

## 4b. Personas (brief 104)

A persona shapes the app for one person: landing page, sidebar, density. It is **not** a permission; every page
stays reachable by search and links. Default from the tenant role (owner/admin → Manager, others → Line
engineer); switch any time in the sidebar's **Role** control (brief 183: one role, one control; each role sees only its sections, see module-map.md). Stored per member (`member_profile`, 0037).

| Persona | Lands on | Sidebar | Phone bar |
|---|---|---|---|
| **Line owner** (engineer) | their line `/lines/{home}` (no line yet: `/` with a "Pick my lines" prompt) | Home, Lines, Incidents, Review, Alerts · Spares, Find a part, Sourcing, Fixtures · Add data · Settings | Home, Lines, Incidents, Search, More |
| **Manager** | plant scorecard `/` (line filter, remembered) → line story `/lines/{id}/story` | Home, Lines, Incidents, Reports · Settings | Home, Lines, Incidents, Search, More |
| **Maintenance** | My work `/my-work` | My work, Incidents · Find a part, Spares · Settings | My work, Incidents, Spares, Search, More |

Manager pages show KPIs and the story behind them: no catalog numbers, PLC terms or device detail.

**Line first.** The **Lines** item always opens the line picker (`/lines`): cards with plant, owner, OEE today
and open incidents; **My lines** first, then **All lines in {plant}**. A user with one line skips the picker
(`/lines?all=1` shows it anyway). Engineers own several lines and pick them in **Settings › My lines** (also the
first-login prompt); new picks are *unconfirmed* until an owner/admin confirms or overrides them in
**Settings › Team**. Home line = chosen, else the first line owned, else the first worked on.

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
| KPIs | Improve › KPIs & losses (one machine: Machine › Performance) |
| Live, Shift, Meeting | Run › Live / Shift report / Daily meeting |
| Improvements, Simulate, Ask | Improve › Improvements / Simulate / Ask the line |
| Maintenance (PM plan) | Machine › Maintenance & history › PM plan; the line keeps Run › PMs due |
| SOPs, Skills, Safety & quality | Engineering › … (LOTO per machine: Machine › Maintenance & history › LOTO) |
| Roadmap, Sourcing, From the OEM | Plan › … |

| Old machine tab | Now |
|---|---|
| Overview | Overview |
| Troubleshoot, PLC logic | Troubleshoot › Ask / fault code / PLC logic |
| Incidents, PLC changes | Maintenance & history › Incidents / PLC changes |
| Process, Live | Performance › … |
| Retrofit, Parts (CAD) | Parts › Retrofit / Fixtures (and Parts and spares, Quotes) |
| Manuals | Knowledge › Manuals (and Notes, SOPs, HMI view setup) |
