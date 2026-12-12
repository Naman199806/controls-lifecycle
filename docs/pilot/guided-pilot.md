# Guided pilot: one week from sign-up to a cited risk report

**Goal:** in five working days, one plant goes from a new account to a lifecycle risk report it
trusts, built from files it already has (an asset list, a PLC project or an OEM manual), and sees
its own **baseline downtime** from the stop log. The headline pilot number, downtime minutes
recovered per month, needs the full 30 days (see the [30-day pilot plan](pilot-plan.md)); this
week sets the baseline for it. Every
status in the report cites its source. Racklore reads files only; nothing is written to a PLC,
MES or CMMS.

This is the short, guided version of the [30-day pilot plan](pilot-plan.md). Use it when the plant
wants to see its own report before it commits to the full pilot.

## Who is in the room

| Role | From | Time needed |
|---|---|---|
| Sponsor (maintenance or engineering manager) | Plant | Day 0 kickoff, day 5 handoff (1 h each) |
| Controls engineer | Plant | Day 0, one export (30 min), day 3 review (1 h) |
| Maintenance planner or CMMS owner | Plant | One asset list export (30 min), day 3 review |
| Pilot lead | Racklore | Every day, about 1 h |

## Day 0: kickoff (1 hour, video or on site)

1. **Agree the scope.** One plant, one or two lines, at least one machine the plant calls critical.
2. **Agree success** (see [Success metrics](#success-metrics)). Write the numbers down.
3. **Sign up together.** The sponsor creates the account; the onboarding wizard (`/onboarding`) asks
   for the company, the first plant and line, then **Add your first data**.
4. **Pick the starting point** on the three cards. Start from whatever the plant has today:

   | Card | File it needs | Export it from |
   |---|---|---|
   | Asset list | CSV or Excel of the equipment register | IBM Maximo (Assets > Download), SAP PM (IH08 or IE05 > Spreadsheet), Fiix (Assets > Export to CSV) |
   | PLC project | L5X, AML or GX Works CSV hardware export | Studio 5000 (File > Save As > .L5X), TIA Portal (AutomationML .aml), GX Works2 (module configuration CSV) |
   | OEM manual | The machine builder's manual as a PDF | The electrical or spare parts section of the manual |

5. If a file is at hand, import it during the call. The wizard's last step, **Your first report**,
   shows machines, parts, End of Life, Discontinued and Unknown counts within minutes.
6. **Close with the file request** below and a date for the day 3 review.

## Files to request (send after kickoff)

Ask for what exists. One file is enough to start; more files give a fuller report.

- [ ] **Stop / downtime log** for the pilot line (start, end or duration, machine, reason), the 30
      days before kickoff and since. MES export or the line's stop sheet; you confirm the column
      mapping on the preview (`data-request.md`, item 1).
- [ ] **Asset list** for the pilot lines from the CMMS (Maximo, SAP PM, Fiix or any CSV/Excel).
      Manufacturer and model columns matter most. Location and parent help build the hierarchy.
- [ ] **PLC project exports** for the pilot lines' controllers (L5X, AML or GX Works CSV). Exports,
      not the native project files: Racklore never needs an `.ACD` or a live connection.
- [ ] **OEM manuals** (PDF) for machines with no PLC export, for example a packaged skid.
- [ ] **Storeroom list** (CSV): part number and quantity on hand; bin and manufacturer if available.
- [ ] **Work orders** (last 12 to 24 months): failure history for the pilot lines. Needed for repeat faults, and used for downtime if there is no stop log.

Data handling: synthetic examples are available on request so IT can review the formats before
real files are shared. Files go to the plant's tenant only and can be deleted at the end of the
pilot ([security overview](security-overview.md)).

## Days 1 and 2: import and research

| Activity | Owner |
|---|---|
| Import each file from the onboarding cards or the Upload and Import assets pages | Pilot lead with the engineer |
| Check the asset import preview: rows planned, rows rejected, columns mapped | Pilot lead |
| For **Unknown** parts, press **Request research** on the report step. Unknown means not researched yet, never safe | Pilot lead |
| Import the storeroom list for the plant, so spares on the shelf count in the risk | Pilot lead |

**Checkpoint:** every file received is imported, or the reason it could not be is written down.

## Day 3: review session (1 hour, with the engineer and planner)

1. Open **Review**. Go through AI suggestions together: lifecycle sources, asset-to-catalog
   matches and manual parts. Each one is labelled "AI suggestion · needs review"; a person
   confirms or rejects it. Only confirmed facts count.
2. Walk the top ten parts by risk. For each: is the status right, is the cited source right, is
   there a spare on the shelf?
3. Note every correction. Corrections are part of the pilot result, not a failure.

## Day 4: fill the gaps

- Re-import anything the review found missing (a stand-alone drive, a second controller).
- Re-request research for parts still Unknown.
- Optional: import work orders so failure history adds to the risk.

## Day 5: report handoff (1 hour, with the sponsor)

1. Open the **plant risk report** and export it (Excel and PDF with the API; the print view
   otherwise).
2. Walk the summary: machines, parts, End of Life, Discontinued, Unknown, parts with no spare.
3. Show where each status comes from: the cited source on every row, and the rule verdicts behind
   any replacement candidate. AI suggestions that were not confirmed are not in the report.
4. Agree the next step: the 30-day pilot, a second plant, or stop.

## Success metrics

Agree the targets on day 0 and measure them on day 5.

| Metric | How it is measured | Typical target |
|---|---|---|
| Time to first report | Sign-up to the first report with real data | Same day |
| Parts covered | Parts in the report divided by parts the plant expects on the pilot lines | 80% or more |
| Researched | Parts with a cited lifecycle status, not Unknown | 70% or more by day 5 |
| Review accuracy | AI suggestions confirmed without change in the day 3 review | Recorded, no target |
| Baseline downtime | Stop minutes per month and MTTR for the 30 days before kickoff, from the stop log; at least 10 stops | Captured, with the source named |
| Risk found | End of Life and Discontinued parts on critical machines with no spare | Recorded and agreed by the planner |
| Plant effort | Plant hours spent across the week | 4 hours or less |

## What the pilot never does

- No connection to a PLC, MES or CMMS. Files are exported by the plant and read by Racklore.
- No purchase or installation decision from AI. A replacement is shown only with a rule verdict
  and its cited source; AI output is always labelled "needs review".
