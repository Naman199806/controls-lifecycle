# Migration playbook: from your current tools to Racklore, safely

This is the plan we hand to a customer. Every plant already has a CMMS, spreadsheets, an MES or historian,
SQL reports behind Power BI, PLC projects and a folder of manuals. Switching must feel safe, so the rules are:

- **Read only, always.** We take copies of exports (files, read-only API, allow-listed SELECT queries). We never
  write to your CMMS, MES, historian, databases, PLCs, robots or HMIs, in any phase.
- **Run in parallel.** Your current system stays the system of record until you decide otherwise.
- **Nothing lost.** Every import keeps the source row it came from; rejected rows are listed with the reason;
  re-syncs update and add, they never delete.
- **Start with one line.** One line in one to two weeks, then the next lines reuse the saved mapping.

In the app: **Migration center** (`/migrate`). One project per source and scope (a line, or a plant).

## Phases

| Phase | What happens | Typical time | Done when |
|---|---|---|---|
| 1. Discover | Pick the sources (cards say what we take, how, and what we never do). Upload one export per kind of data. We detect the columns; you check them and save the mapping as a template. Dry run: counts, duplicates (by id, name, serial), unmatched machines, rejected rows with reasons. Nothing is written. | 1 to 3 days | The dry run is clean or every issue has an owner |
| 2. Line pilot | Import the line's data through the existing importers (assets, work orders, downtime, production). New assets and parts go to the review queue as always; nothing is guessed. | 2 to 5 days | The line owner recognises their line in Racklore |
| 3. Parallel run | The old system stays the system of record. A scheduled re-sync (CMMS API, or the same export into the collector's watched folder) keeps Racklore current. Each re-sync shows a reconciliation: counts, records missing on our side (recent work orders first), records only we have. | 1 to 2 weeks per line | Reconciliation stays clean for a week |
| 4. Expand lines | A new project per line (or one for the plant). The saved mapping templates are reused. | Days per line | All target lines in parallel run |
| 5. Cut-over (optional) | The customer decides which workflows move first (troubleshooting, incidents, shift report, ...) and what stays in the CMMS (work order execution can stay there). Sign-off is recorded with who and when. | Customer's choice | Signed off, or never: parallel run can continue indefinitely |

A typical first line: **1 to 2 weeks** from the first export to a clean parallel run.

## Roles

| Role | Does |
|---|---|
| Plant IT | Approves the read-only access: a read-only database login for SQL, an API token with read scope for a CMMS, the collector's watched folder. Keeps the SQL allow list. |
| Maintenance lead | Exports from the CMMS, checks the mapping and the dry run, owns rejected rows and duplicates in the source. |
| Line owner | Confirms the pilot line looks right (machines, downtime, counts), names what moves first. |
| Us (Racklore) | Prepares mapping templates, runs the dry runs with you, watches reconciliation, writes the step reports. |

## Data security

- **What we read:** only the exports and allow-listed queries listed per source in this folder.
- **How:** file upload over HTTPS; the on-site collector uploads over outbound HTTPS only; SQL runs through
  allow-listed `SELECT` queries with a read-only login inside a read-only transaction that is always rolled back
  (`services/collector/src/collector/sql`).
- **Where it is stored:** your tenant's rows in Postgres with row-level security (no other company can see them),
  uploaded files in object storage under your tenant. Every import keeps its file name and source row numbers.
- **Deletion:** deleting your company's data deletes these rows and files; your source systems are untouched.
- **No AI decides anything here:** column detection, dry runs and reconciliation are fixed rules. AI only
  proposes normalisations of messy asset rows, which wait in the review queue for a person.

## Rollback

We never write to your systems, so **stopping is just stopping**. There is nothing to undo on your side. On ours,
a project and its imported data can be deleted at any time.

## Per-source pages

CMMS: [Maximo](maximo.md) · [SAP PM](sap_pm.md) · [Fiix](fiix.md) · [MaintainX](maintainx.md) ·
[UpKeep](upkeep.md) · [Limble](limble.md) · [eMaint](emaint.md) · [Infor EAM](infor_eam.md)
Other: [Spreadsheets and Access](spreadsheet.md) · [SQL database behind Power BI](sql-database.md)
MES: [Ignition](ignition.md) · [FactoryTalk](factorytalk.md) · [AVEVA / Wonderware](aveva.md) · [Plex](plex.md) ·
[Other MES](mes_generic.md)
Historian: [PI](pi.md) · [Canary](canary.md) · [Other historian](historian_csv.md)
Engineering: [PLC, robot and HMI projects](plc-projects.md) · [Manuals folder](manuals.md)

Menu paths in these pages are **typical; verify on your version**. Exports differ by version and by how a site
configured its system; the column mapping step exists for exactly that.
