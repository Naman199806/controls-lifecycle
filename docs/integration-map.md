# Integration map (brief 90)

How the screens hand off to each other. Every deep link is built by one helper in
`apps/web/features/parts/links.ts` (or the tab lists in `features/machines/tabs.ts` and `features/lines/tabs.ts`), so a
URL changes in one place. The receiving screen pre-fills itself from the query string and works without it.

## Deep links

| Link | Built by | The receiving screen | Linked from |
|---|---|---|---|
| `/machines/{id}/troubleshoot?code=E-415` | `troubleshootHref(machineId, code)` | Troubleshoot: the fault-code box is filled in | Live tiles of stopped or faulted machines ("Troubleshoot E-415"), machine hub tab |
| `/lines/{id}/proposals?loss=JAM` | `proposalsHref(lineId, loss)` | Improvements: the loss group is outlined and scrolled into view. `loss` is a reason code (`JAM`) or a group key (`mach-press\|JAM`) | Dashboard "Top loss this week" ("Improvements for this loss") |
| `/select?plant=&catalog=&from=` | `selectHref({plant, catalog, from})` | Select a part: plant picked, "Alternative to …" filled in, the spec form filled from the part's datasheet, and a card that shows the current part's stock | "Find alternative" on every part |
| `/cad?machine={id}` | `cadHref(machineId)` | Fixtures and brackets: only that machine's parts, with a "Show all parts" link | Machine hub "Parts (CAD)" tab |
| `/spares?plant=&catalog=` | `sparesHref({plant, catalog})` | Spares: search filled with the catalog number, its row opened to show where it is and why | "See spares" on every part |
| `/devices/{id}?tab=replacement` | `replacementHref(deviceId)` | Device: the Replacement tab with the rule verdict | "Check replacement" on every part that is installed somewhere |
| `/lines/{id}/live?machine={id}` | `machineTabs()` | Live: that machine's tile is outlined | Machine hub "Live" tab, dashboard "Faulted now" |
| `/lines/{id}/proposals#{proposal id}` | dashboard top-opportunity tile | Improvements: scrolled to that proposal | Dashboard "Top opportunity" |

`from` is one of `selection`, `troubleshoot`, `retrofit`, `cad`, `proposal`, `manual`, `device`, `spares`. It is used only
for the "Finding an alternative to … (from …)" line; it never changes a verdict.

## Part availability: one component, one call per screen

`<PartAvailability catalogNumber plantId from />` (`features/parts/part-availability.tsx`) shows, for one part:
On the shelf here (Storeroom and bin), other plants, other series (shown, never counted), where it is installed, the
lifecycle with its source, the spare policy and the lead time. Zero stock is said in words: "None in stock: 10-day
lead time".

Every part on a screen asks the page loader (`features/parts/api.ts`, `createAvailabilityLoader`). It batches all
parts asked for in the same tick into one `POST /parts/availability` per plant (up to 200 catalog numbers) and caches
the answers for 60 s, so a screen with 30 parts makes one call, and opening a row later reads the cache.

Counting rule (the same as `api.routes.risk.shelf_count`, spares and retrofit): same base catalog number, and the
same series when both name one.

| Screen | Where it shows | Variant |
|---|---|---|
| Select a part | Every result card and "Other candidates" row, and the "Finding an alternative to" card | compact |
| Troubleshoot | Each of "Parts that may be needed" | compact |
| Retrofit pack | Each BOM line (table and phone list) | compact |
| Fixtures and brackets | A made part has no catalog number; the bracket line of a retrofit BOM shows it, and `?machine=` scopes the list | compact |
| Improvements | Each part a proposal cites (`part:<catalog>` evidence) | compact |
| Manuals | Each confirmed spare part | compact |
| Device | Overview | full |
| Spares | Each row's "Where and why" | compact |

## The same four actions everywhere

| Label | What it does |
|---|---|
| Find alternative | `selectHref` with the plant, the catalog number and where you came from |
| See spares | `sparesHref` with the plant and the catalog number |
| Check replacement | `replacementHref` for the first device it is installed as (hidden when it is installed nowhere) |
| Add to work order | Copies one line ("2 x 22F-D013N104 · None in stock: 10-day lead time · …") to paste into your CMMS. Nothing is sent: the app is read-only toward the CMMS |

## Hubs

- **Machine** (`MachineTabs`): Overview, Troubleshoot, Incidents, Process, Live, Retrofit, Parts (CAD), Manuals.
  Badges: fault codes waiting for review (Troubleshoot), drifting or out-of-spec parameters (Process).
- **Line** (`LineTabs`): Machines, KPIs, Live, Improvements, Ask.

## Dashboard (the morning view)

| Tile | Links to |
|---|---|
| Faulted now | The live page of the line with the most faulted machines, focused on the first one |
| Top loss this week | The machine, the line's KPIs, and Improvements for that loss (`?loss=`) |
| Top opportunity | The proposal on its line's Improvements page |
| Open action items | `/incidents?status=open` (brief 88; shows "—" until that service answers) |
| Parts at risk with no spare | `/spares` |

## Names used everywhere

Storeroom · On the shelf · Lifecycle · Rule verdict · AI suggestion · needs review. Manufacturers by full name
("Rockwell Automation", "Siemens", "Mitsubishi Electric").
