# Persona journeys (brief 144)

The browser suite already clicks every button on every page. These journeys walk **a real person's day** through the
screens and check that it makes sense: the next step is findable, the numbers agree from page to page, nothing
dead-ends. Each is a short story here, then a Playwright spec on the offline mock build, run at 1440 and at 390.

- Specs: `tests/browser/specs/journeys/*.journey.spec.ts`
- Harness: `tests/browser/journeys/journey.ts` (steps, checks, the journey table), `journeys/numbers.ts`
- Fixture: `tests/browser/journeys/fixtures/messy-work-orders.csv` (synthetic)

```
cd tests/browser
npx playwright test -c journeys/playwright.config.ts              # builds apps/web, serves it, runs the journeys
MOCK_PORT=3144 SKIP_WEB_BUILD=1 npx playwright test -c journeys/playwright.config.ts   # reuse a build, own port
JOURNEY_SHOTS=1 ...                                                # also writes docs/screenshots/144/
npx playwright test --project=journeys --workers=2                 # the CI step (shared config, after the mock shards)
```

Use your own `MOCK_PORT` when other workspaces run on this machine: port 3100 is often another checkout's server,
and a journey then tests the wrong build.

**In CI (brief 159).** The 13 journeys (6 journeys at 1440 and 390, plus the no-URL-bar guard) run in the
browser-mock job after the mock shards: `npx playwright test --project=journeys --workers=2`, about 30 seconds on the
mock build the shards already made. A journey that breaks fails the job, so a moved link is noticed the day it moves.

**Selectors.** Journeys find things by role and name, never by position: `j.sidebar("Settings")` finds a sidebar
link by name (on a phone it opens the phone bar's More first; if the sidebar folds into sections, brief 162, it
opens them until the link shows), and `j.fromMenu(button, item)` opens a menu button and returns its item.

## Checks on every step

| Check | How |
|---|---|
| The next action is visible without scrolling more than one screen | `j.next(target)`: the target is on screen or less than one more screen below where the person is |
| The same number shows the same value on every page | `j.remember(key, value, where)`: the first page sets it, every later page must match. With `known` (a listed break), a mismatch is an open row instead |
| No step needs the URL bar | a journey opens one address with `j.start` (a bookmark, the link in an alert); `no-url-bar.journey.spec.ts` fails any `page.goto` in a journey |
| Back returns where you were | `j.go(link, url)`: click, check, Back, check, Forward, check |
| No console errors | every console error or uncaught page error during a step fails it |

Every run prints a **journey table** (step, pass / FAIL / open, screenshot path) and attaches it to the report.
A failing step gets a full-page screenshot in `tests/browser/test-results/journeys/`. A break we know about and did
not fix in this brief is an **open** row: listed in the table and below, never silently skipped.

## The six journeys

1. **Line owner's morning** (engineer, home line Filler line 1). Opens Home: OEE today (the last 24 hours) and this
   week. Sees the biggest loss of the week, opens it (the machine's downtime by reason), then the line story to see
   what is being done. Opens **Results** (brief 141: Settings › Plan, the pilot against its baseline) and exports the
   results PDF. *Checks:* OEE this week, the biggest loss and its minutes are the same on Home, the machine page and
   the line story.
2. **Tech at 2 a.m., phone width** (maintenance). A stop alert arrives (the notification opens My alerts). Opens it:
   troubleshoot opens on E-415. Asks, gets a cited answer, taps citation 1 and opens the cited manual page (p.14).
   Finds the spare 22F-D013N104 and where the nearest one is. Opens an incident and logs what worked. Marks the
   answer right.
3. **Maintenance manager's week**. Opens the line; its Overview leads with the **biggest loss** (the repeat stop that
   cost the most minutes this week, "what to fix first") and opens what is being done about it. Then the open stops
   (line Overview, the line's Work page, the incident list), the spares to buy, the review queue. Approves one
   suggestion and sees it reflected: the queue count and the sidebar badge both drop by one. *Checks:* open stops on
   the Work page equal the incident list (and the Overview, an open row while they differ); queue count equals the
   badge.
4. **New plant admin, day one**. Signs in (demo mode), opens the new site, adds a line, opens its onboarding (line
   Overview › More actions › Onboard this line),
   uploads a messy work-order export (title rows, blank rows, mixed dates and units, names typed several ways),
   sees the day-one report, invites a tech from Settings › Team.
5. **Investor demo**. Starts "Take the tour", goes start to finish, resets the demo.
6. **Founder**. Design partners (the deck counts; the pipeline of brief 142 is not walked yet), a letter of intent (Design partners › New letter of intent), a case study draft
   (Settings › Case studies › Build a case study).

## Breaks found

### Brief 159: steps rewritten after the tidy pages (143) and Results (141)

On 2026-12-10, 8 of 13 journeys failed on main: the app worked, the tests pointed at links that had moved.

| Journey | Step | Was | Now |
|---|---|---|---|
| 1 | Open Results | Stand-in: line Overview › "Onboard this line" › Pilot tracker chip | Results (brief 141, `RESULTS_HREF`): sidebar Settings › Plan; the spec checks the URL against `features/focus/items.ts` |
| 1 | Export the one-page summary | "Download pilot report" on onboarding | "Results PDF" on Results; offline it says "Sample data: the PDFs are made by the API." |
| 3 | Repeat stops | link "Recurring …" (problem-solving reports) under the cockpit | the line Overview's **Biggest loss** card (stops and minutes), then its "Being worked on: …" link |
| 3 | Open work | "Open incidents and actions" tile (gone since 143) | Overview's Open stops, the line's Work page ("N open: 1 stop, …"), the incident list |
| 3, 4, 6 | Sidebar | `getByRole("navigation", { name: "Primary" })` after the first button named More/Menu (on a line page that is the line tabs' More) | `j.sidebar(name)`: the phone bar's More, then the link by name; opens folded sections (brief 162) |
| 4 | Open the onboarding | `main` link "Onboard this line" | line Overview › "More actions" menu › "Onboard this line" (`j.fromMenu`) |
| 2 | Ask | button "Ask" (also matched the "More · Ask / fault code" tab) | `{ name: "Ask", exact: true }` |

### Fixed in brief 144 (smallest change each)

| # | Journey | Break | Fix |
|---|---|---|---|
| 1 | 1 | Home and the line story disagreed: OEE this week 78.1% (down 2.5) vs 81.7% (up 2.5); biggest loss "Filler valve jam, 4 h 30" vs "Cap jam, 195 min". | `features/cockpit/mock.ts` reads the same generated KPI week as the story, KPI page and scorecard. |
| 2 | 1, 3 | "OEE today" had three values: Home 76.2%, line overview 81.7% (the whole week), plant scorecard 80.6%. | Cockpit mock uses the week's last day; `features/kpis/api.ts` offline returns the last day for a 1-day window, as the API does. |
| 3 | 1 | Home's "Do today" opened "Incident not found" (i1, i2) and "Change request not found" (cr1); "What changed" opened a missing change (c1). | Items point at records the demo has (`inc-demo-open`, the review queue, `cr-air-b`); the incident with no record was dropped (6 items). |
| 4 | 1 | The biggest loss could not be opened, only its machine. | The loss name links to the machine's downtime by reason (`features/cockpit/cockpit.tsx`). |
| 5 | 2 | Every phone alert dead-ended: "Incident not found" (inc-1), "Line not found" (line-1). | `features/alerts-mobile/mock.ts`: line-a1; the stop opens troubleshoot on E-415; the review alert opens the queue. |
| 6 | 2 | "CP-200 manual.pdf p.14" opened the manuals list, not the page; the demo manual had no page 14. | Manuals open the page a link names (`?document=` or `?doc=`, `page=`); the mock manual has its fault-table page. |
| 7 | 2 | Tapping a citation marker added a `#src-1` history entry; Back to it left the manual page on screen. | Markers scroll to the source without a history entry (`features/troubleshoot/troubleshoot-view.tsx`). |
| 8 | 1 | "Download pilot report" did nothing offline: no file, no message. | Offline it says the file is built by the API (same `OFFLINE` notice as CAD, LOI, compliance). |
| 9 | 1 | The pilot tracker is ~3,000 px down the onboarding page. | The checklist chips at the top jump to their step. |
| 10 | 3 | My work listed the same three work orders once per machine, labelled "Machine", each opening the import page. | Offline, the sample history belongs to the filler cell only (`features/work-orders/api.ts`). |
| 11 | 3 | The review badge kept the old count while on the queue. | Half fixed: `features/review/api.ts` fires `review:changed`; the shell listener is an integration note. |

### Left open

| Journey | Break | Owner / why not here |
|---|---|---|
| 1 | Three costs of downtime: Home $12,000 an hour, onboarding $25K an hour, machine rates $900–$6,000 an hour (line story: 8 h cost $20,315). | Brief 140 (one impact rule). |
| 1 | The line story's "What we are doing" is about the infeed jam; nothing addresses the biggest loss (Cap jam). | Demo data (brief 147). |
| 2 | "Was this answer right?" is at the very end of a long answer: ~3,500 px below at 1440, ~4,900 px at 390. The citation list is also far on a phone. | Troubleshoot answer layout (needs a design call: a sticky feedback bar). |
| 2 | Back, Forward, Back from a manual page leaves its page drawer over the troubleshoot answer. Closing the drawer first avoids it. | Next keeps the hidden route mounted; needs a look at the drawer (portal or route-change close). |
| 2 | Stock chip on 22F-D013N104 says "1 on shelf · T-4" while the row says 0 on the shelf here (the one is in Toledo). Alert "1756-IB16: 0 on the shelf" vs the manuals chip "3 on shelf · T-1". | `components/parts` stock chip (shared). |
| 2 | The manual is "CP-200 maintenance manual.pdf" on the Manuals tab and "CP-200 manual.pdf" in answers; the fixes panel cites p.31 of a 14-page manual. | Demo data. |
| 2 | The demo's only open stop (F-231 on the filler) has no OEM entry, fix or manual page; the rich path is E-415 on the cap press. | Demo data (brief 147). |
| 2 | Home says "Lubricate chain: PM on Cap press 10 days overdue"; My work says "No PMs due on your machines today". | PM mock vs cockpit mock. |
| 3 | No workspace fits a maintenance manager: Manager has no Review or Spares, Maintenance has no Review or line pages. The journey uses Line engineer. | Personas (brief 104 follow-up). |
| 3 | Nothing links to the repeat stops found in work orders (`/work-orders/stops`, brief 149): the Biggest loss card names one fault, the list is reached only by URL. | Shell nav or the Biggest loss card (brief 162 / line layout). |
| 3 | The sidebar badge still refetches only on navigation. | Shell (integration note). |
| 4 | Offline, the day-one report is the sample report whatever the file says. | Only the API reads the export. |
| 4 | The day-one report card is third on the onboarding page, under the cost and five file cards (~1,800 px below at 1440, ~3,500 px at 390). | Onboarding layout. |
| 5 | "Reset demo" lives only on the tour card: after Finish, the only way back is to start the tour again. | Tour (brief 137 follow-up). |
| 6 | The pipeline (`/admin/pipeline`, brief 142) is on main, but nothing links to it; the journey still takes the deck counts from Design partners. | Shell nav (platform-admin link); walking the pipeline is a follow-up. |
| 6 | Nothing in the nav links to `/admin/design-partners` (only the pipeline does); the founder starts from a bookmark. Its breadcrumb reads "Admin › Settings". | Shell nav (platform-admin link). |

Closed in brief 167 (the demo agrees with itself; `lib/mock/demo-agrees.test.ts` and `demo-agrees-navigation.spec.ts`
keep it so): the line Overview, the Work page and the incident list read one list of open stops (one stop, F-231 on
the filler); Home's top losses and the Overview's Biggest loss are ranked by one function (`features/focus/fix-first.ts`)
over the same last 7 days and both name the window; MTTR, repeat stops and downtime on the Overview and the Results
sample are `rules.impact`'s numbers over the same two windows (3 Oct to 1 Nov, 2 Nov to 1 Dec), each page naming them.

Closed since brief 144: no Results page (brief 141 added it), "Onboard this line" and the recurring problems
below the cockpit (brief 143: the Overview answers first, the onboarding is in More actions), the pilot tracker
sample line ("Akron bottling", no longer on the line owner's path), no list of repeat stops (brief 149:
`/work-orders/stops`, though nothing links to it yet).

## Department journeys (brief 266)

One journey per department in `docs/departments.md`, each crossing modules, each run at 1440 and 390 on the mock build.
They find things by role and label only. Each file opens one address (the department's own queue or Home) and clicks the rest.
A department that has no role in the Role menu (Process engineering, Continuous improvement, NPI) is set the way
`access-by-role.spec.ts` sets it: `rl.access.viewer` in localStorage, then it opens its queue.

| Spec | Department | The three tasks |
|---|---|---|
| `maintenance-department` | Maintenance and reliability | An alert opens its fault, then becomes a work order that carries the fault code; the order is closed as fixed with the fix written down; the machines list (Fault history) opens each machine's last fixes, and the next work order for that fault shows the fix as "last time". |
| `quality` | Quality | The hold in the Quality queue; a rework ticket for it; a controlled line-book setting is proposed, approved by Controls, Quality and Production, and published as version 2. |
| `controls` | Controls and automation | What changed lists a PLC change with no request; the program diff opens; an engineering change request is raised for it and is in the change register. |
| `production` | Production | An operator round finds a low reading and raises a ticket; a stop is logged in two taps and opens as a ticket; a changeover is run on the floor and is in the line's log. |
| `plant-leadership` | Plant leadership | The scorecard opens a line's story; the plant page names the departments at risk and opens one; the goals list and the department page agree. |
| `process-engineering` | Process engineering | An engineering change is approved by Quality and Production; a new request cannot be approved by whoever asked for it; it is in the ticket list. |
| `continuous-improvement` | Continuous improvement | An idea is sent in three taps; it is in the queue with its author; the queue leads on to all tickets. |
| `npi` | NPI / launch | An issue past its SLA shows; a PPAP item is added with a due date; it is a ticket. |

The two most important ones also run on the real API: `tests/browser/specs/stack/z-department-journeys.stack.ts`
(Maintenance's fix is shown "last time", and Process engineering's requester cannot approve their own change).

### Breaks found by the department journeys

| Break | Fix |
|---|---|
| The fault-history cards of brief 242 (last time, close with a fix, repeat faults) were not on any page, so a fix could never be written down from a ticket. Five of the six `fault-history.demo.spec.ts` scenarios skipped, saying they waited for the lead to mount them. | Mounted: "Last time" and "Close with a fix" on the ticket page, "Last time" and the repeat faults on the machine's Now page. All six scenarios now run. |
| The sidebar entry **Fault history** opened the Line book. | It opens Machines, where each machine shows its last fixes (`components/shell/nav-items.ts`, unit test). |
| An alert's troubleshoot page had no way to make a work order: the person retyped the machine and the fault, so the fault code was lost and the fix could not be found later. | A **Create work order** button opens the ticket form with the machine and fault code filled in (`workOrderHref`, unit test). |
| Line-book sections had no accessible name, so a person using a screen reader could not tell them apart. | Each section is a named region. |
