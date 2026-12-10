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
```

Use your own `MOCK_PORT` when other workspaces run on this machine: port 3100 is often another checkout's server,
and a journey then tests the wrong build.

## Checks on every step

| Check | How |
|---|---|
| The next action is visible without scrolling more than one screen | `j.next(target)`: the target is on screen or less than one more screen below where the person is |
| The same number shows the same value on every page | `j.remember(key, value, where)`: the first page sets it, every later page must match |
| No step needs the URL bar | a journey opens one address with `j.start` (a bookmark, the link in an alert); `no-url-bar.journey.spec.ts` fails any `page.goto` in a journey |
| Back returns where you were | `j.go(link, url)`: click, check, Back, check, Forward, check |
| No console errors | every console error or uncaught page error during a step fails it |

Every run prints a **journey table** (step, pass / FAIL / open, screenshot path) and attaches it to the report.
A failing step gets a full-page screenshot in `tests/browser/test-results/journeys/`. A break we know about and did
not fix in this brief is an **open** row: listed in the table and below, never silently skipped.

## The six journeys

1. **Line owner's morning** (engineer, home line Filler line 1). Opens Home: OEE today (the last 24 hours) and this
   week. Sees the biggest loss of the week, opens it (the machine's downtime by reason), then the line story to see
   what is being done. Opens the results and exports the one-page summary. *Checks:* OEE this week, the biggest
   loss and its minutes are the same on Home, the machine page and the line story.
2. **Tech at 2 a.m., phone width** (maintenance). A stop alert arrives (the notification opens My alerts). Opens it:
   troubleshoot opens on E-415. Asks, gets a cited answer, taps citation 1 and opens the cited manual page (p.14).
   Finds the spare 22F-D013N104 and where the nearest one is. Opens an incident and logs what worked. Marks the
   answer right.
3. **Maintenance manager's week**. Opens the line, its recurring problems, the open incidents, the spares to buy,
   the review queue. Approves one suggestion and sees it reflected: the queue count and the sidebar badge both drop
   by one. *Checks:* open incidents on the line page equal the incident list; queue count equals the badge.
4. **New plant admin, day one**. Signs in (demo mode), opens the new site, adds a line, opens its onboarding,
   uploads a messy work-order export (title rows, blank rows, mixed dates and units, names typed several ways),
   sees the day-one report, invites a tech from Settings › Team.
5. **Investor demo**. Starts "Take the tour", goes start to finish, resets the demo.
6. **Founder**. The pipeline, a letter of intent (Design partners › New letter of intent), a case study draft
   (Settings › Case studies › Build a case study).

## Breaks found

### Fixed in this brief (smallest change each)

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
| 1 | No **Results** page on main. Stand-in: Line › Onboard this line › Pilot tracker. | Brief 141 (pilot focus). |
| 1 | The pilot sample is another synthetic line ("Akron bottling", Filler / Capper, $25K an hour); its numbers match neither Home nor the line story. | `features/onboarding/pilot-demo.ts`; brief 147 (one demo story). |
| 1 | Three costs of downtime: Home $12,000 an hour, onboarding $25K an hour, machine rates $900–$6,000 an hour (line story: 8 h cost $20,315). | Brief 140 (one impact rule). |
| 1 | The line story's "What we are doing" is about the infeed jam; nothing addresses the biggest loss (Cap jam). | Demo data (brief 147). |
| 1, 3, 4 | On the line page "Onboard this line" and the recurring problems sit below the cockpit (~2,300–3,100 px on a phone). | Line page layout; brief 141 puts Results in the sidebar. |
| 2 | "Was this answer right?" is at the very end of a long answer: ~3,500 px below at 1440, ~5,000 px at 390. The citation list is also far on a phone. | Troubleshoot answer layout (needs a design call: a sticky feedback bar). |
| 2 | Back, Forward, Back from a manual page leaves its page drawer over the troubleshoot answer. Closing the drawer first avoids it. | Next keeps the hidden route mounted; needs a look at the drawer (portal or route-change close). |
| 2 | Stock chip on 22F-D013N104 says "1 on shelf · T-4" while the row says 0 on the shelf here (the one is in Toledo). Alert "1756-IB16: 0 on the shelf" vs the manuals chip "3 on shelf · T-1". | `components/parts` stock chip (shared). |
| 2 | The manual is "CP-200 maintenance manual.pdf" on the Manuals tab and "CP-200 manual.pdf" in answers; the fixes panel cites p.31 of a 14-page manual. | Demo data. |
| 2 | The demo's only open stop (F-231 on the filler) has no OEM entry, fix or manual page; the rich path is E-415 on the cap press. | Demo data (brief 147). |
| 2 | Home says "Lubricate chain: PM on Cap press 10 days overdue"; My work says "No PMs due on your machines today". | PM mock vs cockpit mock. |
| 3 | No workspace fits a maintenance manager: Manager has no Review or Spares, Maintenance has no Review or line pages. The journey uses Line engineer. | Personas (brief 104 follow-up). |
| 3 | No list of repeat stops (same fault, same machine, 14 days); only problem-solving reports marked recurring. | Brief 140. |
| 3 | The sidebar badge still refetches only on navigation. | Shell (integration note). |
| 4 | Offline, the day-one report is the sample report whatever the file says. | Only the API reads the export. |
| 4 | The day-one report card is third on the onboarding page, under the cost and five file cards. | Onboarding layout. |
| 5 | "Reset demo" lives only on the tour card: after Finish, the only way back is to start the tour again. | Tour (brief 137 follow-up). |
| 6 | No **pipeline** page on main. | Brief 142. |
| 6 | Nothing links to `/admin/design-partners`; the founder starts from a bookmark. Its breadcrumb reads "Admin › Settings". | Shell nav (platform-admin link). |
