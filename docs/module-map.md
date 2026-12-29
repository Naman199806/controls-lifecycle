# Module map (brief 178)

Every route and line tab: its job in one line, who uses it, and where it lives in the navigation.
Source of truth in code: `apps/web/components/shell/nav-items.ts` (sidebar), `apps/web/features/lines/tabs.ts`
(line tabs and More), `apps/web/components/shell/page-purpose.ts` (the one-line header text). Unit tests keep this
page honest: at most 6 sections with at most 6 items each, every route reachable, old URLs still open.

Who: **M** plant manager, **T** maintenance technician, **L** line owner / engineer, **A** admin.
Verdicts: **Main** = in the main sidebar, **More** = under "More tools" (shut by default, still found by "Go to…"),
**Merged → X** = same job as X; the old URL stays and opens X.

## What the menu starts with (brief 375)

Home, then up to five entries chosen by the role's commonest tasks, then **All pages** (every other page, searchable with
"Go to…" and Ctrl K). The sections below are what is inside All pages. A person's own pins come first and are not changed;
start entries only fill what is left of seven.

| Who | Starts with |
|---|---|
| Operator | Operator rounds, Incidents, Floor view, Capture a fix, Line book |
| Maintenance | My work, Work orders, Incidents, Spares, My machines |
| Line owner | My lines, Weekly review, Tickets, Floor view, Operator rounds |
| Plant manager | Plant, Weekly review, Reports, Projects, Goals |
| IT / Controls | Connect data, Data health, Settings (admins), What changed, Tickets |
| Quality | Tickets, Incidents, Reports, Weekly review, Line book |

## Sidebar

Home stays on top, alone. Then five sections and "More tools" (6 sections in all, at most 6 items each).
Order and content follow the person's role (next section); the section holding the page is always open; open/shut is remembered.

| Section | Item | Opens | Job | Who | Verdict |
|---|---|---|---|---|---|
| (top) | Home | `/` | Today's answer for your role | all | Main |
| My line | Plants and lines | `/lines` (`/plants/*`) | Pick a plant or line | L M | Main |
| My line | Machines | `/machines` | Machine list, each with history and HMI view | L T | Main |
| My line | Floor view | `/floor` | Machines as laid out on the floor | L T | Main |
| My line | Walkdown | `/walkdown` | Record what you see, machine by machine | T | Main |
| Fix | Work orders | `/work-orders` | One list of planned and open work | T L | Main |
| Fix | Incidents | `/incidents` | Every stop and what was done | T L M | Main |
| Fix | My work | `/my-work` | Your jobs this shift | T | Main |
| Fix | Capture a fix | `/capture` | Write the fix down for the next person | T | Main |
| Improve | Review | `/review` (`/workspace/*`) | Suggestions waiting for approval | L | Main |
| Improve | Alerts | `/alerts` (`/me/alerts`) | What needs someone now | L T | Main |
| Improve | Reports | `/reports` | Numbers and the story, to share | M | Main |
| Parts | Find a part | `/select` | Find a part and check what fits | T L | Main |
| Parts | Spares | `/spares` | Shelf stock and risk | T | Main |
| Parts | Installed base | `/installed-base` (`/devices/*`) | Every installed device and its lifecycle | L M | Main |
| Parts | Sourcing | `/sourcing` | Quotes and suppliers | L | Main |
| Data & setup | Add data | `/add-data` (`/upload`, `/import/*`, `/onboard`) | Bring files and tables in | L A | Main |
| Data & setup | Settings | `/settings/team` (`/settings/*`, `/it-review/*`) | Team, company, connections, IT review | A | Main (admins) |
| Data & setup | Admin | `/admin/pilots` (`/admin/*`) | Pilots, pilot command, go-live, pipeline | A | Main (admins) |
| More tools | HMI screens | `/hmi` | Lineside screens | L T | More |
| More tools | Voice notes | `/voice` | Spoken notes turned into text | T L | More |
| More tools | Use cases | `/use-cases` | Worked examples for choosing a start | M | More |
| More tools | ROI | `/roi` | What fewer stops are worth | M | More |
| More tools | Fixtures and brackets | `/cad` | Simple brackets from a few inputs | T L | More |
| More tools | Move from another system | `/migrate` | Bring history from an old system | A L | More |

Not in the sidebar on purpose (sign-in, other audiences): `/login`, `/auth`, `/invite`, `/try`, `/embed`,
`/onboarding`, `/oem/*` (OEM portal), `/design`, `/it-review/<token>` (IT reviewer's page, lights Settings).

## One role, and what each role sees (brief 183)

The sidebar's **Role** control is the only place a role is switched (Line owner, Plant manager, Maintenance). The role is
the persona (line owner = engineer), one setting; the old separate `rl.role.v1` preference is moved into it once.
Code: `ROLE_NAV` in `components/shell/nav-items.ts`, `LINE_VIEW` in `features/lines/tabs.ts`.

| Section | Plant manager | Maintenance | Line owner |
|---|---|---|---|
| My line | Plants and lines | all four (lines included: line pages hold the stops and handover it uses) | all four |
| Fix | – | all four | Work orders, Incidents |
| Improve | all three (Results are the Reports) | – | all three |
| Parts | – | all four | – |
| Data & setup | owners and admins only (all three roles) | owners and admins only | owners and admins only |
| More tools | – | – | – |

Hidden is not blocked: a page outside the role opens by its address (inbox links, shared links) under a thin banner
"This page is usually used by <role>. Switch to <role>"; API scopes still decide what anyone may do. Search (Ctrl K) does not
list pages outside the role; machines, faults, parts and work orders are still found. Line tabs follow the same rule:
the manager has no Work tab, maintenance has no Improve tab, the line owner has no "Check the setup" group; admins see all.

## One role, and what each role sees (brief 183)

The sidebar's **Role** control is the only place a role is switched (Line owner, Plant manager, Maintenance). The role is
the persona (line owner = engineer), one setting; the old separate `rl.role.v1` preference is moved into it once.
Code: `ROLE_NAV` in `components/shell/nav-items.ts`, `LINE_VIEW` in `features/lines/tabs.ts`.

| Section | Plant manager | Maintenance | Line owner |
|---|---|---|---|
| My line | Plants and lines | all four (lines included: line pages hold the stops and handover it uses) | all four |
| Fix | – | all four | Work orders, Incidents |
| Improve | all three (results are the Reports) | – | all three |
| Parts | – | all four | – |
| Data & setup | owners and admins only | owners and admins only | owners and admins only |
| More tools | – | – | – |

Hidden is not blocked: a page outside the role opens by its address (inbox links, shared links) under a thin banner
"This page is usually used by <role>. Switch to <role>"; API scopes still decide what anyone may do. Search (Ctrl K) does not
list pages outside the role; machines, faults, parts and work orders are still found. Line tabs follow the same rule:
the manager has no Work tab, maintenance has no Improve tab, the line owner has no "Check the setup" group; admins see all.

## Line tabs

Six tabs and one grouped More menu. Every `/lines/[id]/…` route belongs to one of them.

| Tab / More group | Page | Job | Who | Verdict |
|---|---|---|---|---|
| Overview | `/lines/[id]` | Status now, the week against baseline, biggest loss | L M | Main tab |
| Equipment | `/equipment` | Every machine with status | L T | Main tab |
| Work | `/work`, `/pm` | Stops, work orders, PMs due on this line | T L | Main tab |
| Improve | `/kpis`, `/kpi-check`, `/projects`, `/changes`, `/proposals`, `/story`, `/adoption` | Losses, projects and the changes that fix them | L M | Main tab |
| Handover | `/shift` | Last shift's stops, fixes, open items; daily meeting as `?view=day` | L T | Main tab |
| Line main | `/hub` (`/hub/*`) | What the line knows: items, reviews, stewards | L | Main tab |
| More › Run the shift | `/live` | Live line view | L T | More |
| More › What the line knows | `/ask`, `/sops`, `/skills`, `/engineering` (Library, FMEAs, DOE, Designs) | Ask, procedures, skills, engineering records | L T | More |
| More › Safety and people | `/loto`, `/members` | Safety and quality records, who is on the line | L A | More |
| More › Plan and buy | `/roadmap`, `/sourcing`, `/oem` | Obsolescence plan, quotes, OEM material | L M | More |
| More › Check the setup | `/simulate`, `/readiness`, `/accuracy` | Is the line set up and answering well | L A | More |

Plant tabs: Overview · Roadmap · Sharing · Add data. Machine tabs: Now · Parts and documents · History, plus More
(unchanged by this brief).

## Duplicates

| Same job | Kept | Old URL | What happens |
|---|---|---|---|
| Daily meeting vs Shift report | Handover tab (`/lines/[id]/shift`) | `/lines/[id]/meeting`, `?view=tv` | Redirects to the Handover daily view (brief 180); the Handover tab lights up |
| Shift report / Daily meeting as separate More items | Handover tab | n/a | Both names still found by search and open Handover |
| `/me/alerts` vs `/alerts` | Alerts item | `/me/alerts` | Different page (your own inbox and quiet hours), so it stays; it lights the Alerts item |
| Settings → IT review item vs Settings | Settings | `/it-review/*`, `/settings/plan` | One item; no second sidebar entry |

Not merged, to be reviewed with the owners of those pages: PM plan (line) vs the machine PM page, and Reports vs the
pilot Results view. They were not changed here because their logic differs; this brief does not delete features.
