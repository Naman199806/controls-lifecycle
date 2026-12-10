# Page audit (brief 143)

Every page a line owner, a maintenance tech or a maintenance manager reaches in two clicks from the sidebar,
with the one question it answers. Rules: `docs/design-system.md` › "Tidy pages". Screenshots before and after,
1440 and 390, are in `docs/screenshots/143/before/` and `docs/screenshots/143/after/` (file name in brackets).

Status: **Tidied** = the page now follows the rules (question header, answer first, at most three key numbers,
one primary action, details collapsed). **Moved** = the page is unchanged but now lives under a tab pill or a More
menu. **Next** = audited here, not yet changed by this brief (it belongs to another brief's folder or needs a
data change); the line says what to do.

## Line (four tabs)

| Page | The one question | On screen before | Moves under "Show details" | Goes | Status |
|---|---|---|---|---|---|
| Line › Overview `/lines/[id]` [line-overview] | How is this line doing this week? | 4 OEE tiles, health strip, 7-item do-today list, top 3 losses with $, projects, what changed, lifecycle stats, problem solving, the full machine table, an add-machine form, 3 shortcut links | OEE cockpit (health, do today, losses, projects, what changed, digest), lifecycle roll-up, problem solving, how numbers are counted | Machine table and add-machine form (moved to Equipment); shortcut links (moved to "More actions") | Tidied |
| Line › Equipment `/lines/[id]/equipment` (new) [line-equipment] | Which machines need attention? | (the machine table on Overview) | Add a machine; lifecycle and spares by machine | — | Tidied |
| Line › Work `/lines/[id]/work` (new) [line-work] | What needs doing on this line? | (spread over Incidents, PMs due, each machine's work orders) | PMs by machine | — | Tidied |
| Line › Work › PM plan `/lines/[id]/pm` [line-pm] | Which PMs are due on which machine? | Roll-up table per machine | — | — | Moved (was Run › PMs due) |
| Line › Improve › KPIs and losses `/lines/[id]/kpis` [line-kpis] | Where does this line lose time? | 4 OEE tiles, OEE per day, downtime by reason, top losses, downtime by machine, by shift, by machine, reliability, formulas, MES import | OEE per day, downtime by machine, by shift, by machine, reliability, quality, formulas | — (Quality moved into details: three key numbers) | Tidied |
| Line › Improve › Projects `/lines/[id]/projects` [line-projects] | What are we doing to fix the losses? | Project list with filters | — | — | Next: question header and answer ("2 open projects, 1 milestone late") in `features/projects` |
| Line › Improve › Changes `/lines/[id]/changes` [line-changes] | What changed on this line, and is it approved? | MOC list | — | — | Next: rename the title "Management of change" to "Changes" in `features/moc`; answer = open changes waiting for approval |
| Line › Improve › Ideas to improve `/lines/[id]/proposals` | What could we change to lose less? | Proposal cards with payback | Payback detail per card | "Proposals" wording in the title | Next: title in plain words (`features/proposals`) |
| Line › Improve › Line story `/lines/[id]/story` | What happened on this line this week, and why? | Narrative and charts | — | — | Moved |
| Line › More › Live `/lines/[id]/live` [line-live] | Which machine is running right now? | Live machine cards with timers | — | — | Moved (was Run › Live) |
| Line › More › Shift report `/lines/[id]/shift` [line-shift] | What does the next shift need to know? | Shift handover report | — | — | Moved |
| Line › More › Line main `/lines/[id]/hub` [line-main] | What is the official way to do things on this line? | Released items, review queue, owner status | — | — | Moved (also "Line main" in the pilot sidebar) |
| Line › More (every other page): Daily meeting, Ask the line, SOPs, Skills, Library, FMEAs, DOE, Designs and fixtures, Safety and quality, Members, Roadmap, Sourcing, From the OEM, Simulate, Readiness, Answer accuracy | One each (unchanged) | Unchanged | — | — | Moved, one click away in the grouped More menu; URLs unchanged |

## Machine (three tabs)

| Page | The one question | On screen before | Moves under "Show details" | Goes | Status |
|---|---|---|---|---|---|
| Machine › Now `/machines/[id]` [machine-now] | Is this machine running, and what needs doing? | Criticality and source-file meta, 4 device tiles, the device table with filters, risk card, open actions, line main, robots, replacement check, risk summary, spare coverage, 3 shortcut links, 6 header actions | The machine's own risk, line main for this machine, the floor link | Device table, replacement check, risk and coverage (moved to Parts and documents › PLC program); shortcuts (into "More actions") | Tidied |
| Machine › Parts and documents › Parts and spares `/machines/[id]/parts` [machine-parts] | Which parts could stop this machine? | Parts table (catalog, device, vendor, spare, on hand) | — | Vendor column (now under the part name) | Tidied: answer first, lifecycle and bin columns added |
| Machine › Parts and documents › PLC program `/machines/[id]/devices` (new URL for the old overview body) [machine-devices] | What is in this machine's PLC program? | (was the machine overview) | Risk, spare coverage and sub-assemblies (robots) | — | Tidied: answer, three numbers, one primary action (Upload PLC project) |
| Machine › Parts and documents › Manuals `/machines/[id]/manuals` [machine-manuals] | Where is the manual for this fault or part? | Manual list and upload | — | — | Next: question header in `features/manuals` |
| Machine › History `/machines/[id]/history` [machine-history] | What has happened to this machine? | One timeline (incidents, work orders, PLC changes, lockouts, PMs) | — | — | Tidied: answer (last event), fixes and part swaps added, filter chips by kind |
| Machine › More › Ask / fault code `/machines/[id]/troubleshoot` [machine-troubleshoot] | What does this fault mean and what fixed it last time? | Fault code search, answer, fixes | — | — | Moved |
| Machine › More (every other page): PLC logic, Notes, OEE and downtime, Live, Process, Downtime log, PM plan, Work orders, Stops, Lockout (LOTO), PLC changes, Retrofit, Fixtures, Quotes, SOPs, HMI view | One each (unchanged) | Unchanged | — | — | Moved, one click away; URLs unchanged |

## App-wide (sidebar, two clicks)

| Page | The one question | On screen before | Moves under "Show details" | Goes | Status |
|---|---|---|---|---|---|
| Home `/` [home] | What needs me today across my lines? | 3 + 2 + 4 tiles, top opportunity with dollars, top risks, review queue, plants | Opportunity dollars, the 4 lifecycle tiles, plants | — | Next: owned by the dashboard / pilot focus home (brief 141); with focus on, Home already answers in one sentence |
| Stops `/incidents` [stops] | Which stops are open, and what fixed them before? | Open / resolved tabs, list, search | — | "Incidents" in the title: say "Stops" | Next: title wording in `features/incidents` (the sidebar is lead-owned) |
| A stop `/incidents/[id]` [stop-record] | What is happening on this stop and what has been tried? | Timeline, summary, actions | — | — | Tidied: shows Plant › Line › Machine › the stop, each a link up |
| My work `/my-work` [my-work] | What do I do next? | Fault code, scan, part lookup, open stops, PMs due | — | — | Next: already one question; add an answer line ("2 open stops on your lines") in `features/personas` |
| Review `/review` [review] | What waits for me to confirm? | Pending list with counts | — | — | Next: answer line in `features/review` |
| Results `/settings/plan` [results] | Is the pilot working against its baseline? | Plan and usage | — | — | Next: owned by the pilot report briefs |
| Lines `/lines` [lines] | Which line do I open? | Line picker cards with owner, OEE, open stops | — | — | Unchanged (already one question and one list) |
| A part `/devices/[id]` | Is this part safe to keep running, and what replaces it? | Chain, catalog number, status, tabs | — | — | Unchanged (already shows Plant › Line › Machine › Component) |
| A part's work orders `/work-orders/devices/[id]` | How often has this part failed? | Failure history | — | — | Tidied: chain Plant › Line › Machine › Component › Work orders |
