# 30-day pilot plan

**Goal:** in 30 days on one automated line, measure how many **downtime minutes per month Racklore
helps the plant recover**, compared with the 30 days before kickoff. The number comes from the
plant's own stop log and work orders, by a published method (`docs/impact-method.md`). Along the
way Racklore builds the installed base from files the plant already has and finds the discontinued
parts that have no spare. Read-only toward plant systems throughout. The pilot is free.

For a faster, one-week guided version, see `guided-pilot.md`.

## Scope

- **Area:** one automated line, with at least one machine the plant considers critical. The line
  needs enough stops to compare: at least 10 in the 30 days before kickoff and 10 in the pilot.
- **Data:** the files in `data-request.md`: the stop / downtime log first, then work orders, asset
  list, PLC exports, storeroom list and a few OEM manuals; nameplate photos if available.
- **Optional:** a read-only live connection (OPC UA, MQTT, SQL, historian, MES or PLC read) through
  the collector (`collector-install.md`).
- **Out of scope:** any write to a PLC, MES or CMMS; any change to plant systems; any purchase
  or installation decision based only on the pilot.
- **Before the first plant:** `go-no-go.md`.

## Week 0: readiness (before day 1)

| Activity | Owner | Done when |
|---|---|---|
| Security review: `security-overview.md`, `security-questionnaire.md` | Plant IT / OT security | Approved, or open items listed |
| Pilot agreement signed (`pilot-agreement-outline.md`) | Sponsor + Racklore | Signed |
| AI on or off for the pilot decided (`security-overview.md`, section 6) | Sponsor + IT | Written in the agreement |
| Pilot tenant created; plant admin invited | Racklore | Admin can sign in |
| Supabase region confirmed in writing | Racklore | Sent to IT |
| Data owners named for each file in `data-request.md` | Sponsor | Names on the kickoff sheet |

## Week 1: collect

| Day | Activity | Owner |
|---|---|---|
| 1 | Kickoff (1 h): goals, success criteria, contacts, data checklist | All |
| 1-2 | Export and upload the stop / downtime log for the pilot line (baseline window included); confirm the column mapping on the preview | MES admin or line supervisor, with the maintenance planner |
| 1-3 | Export and upload work orders and the asset list (`/import/assets`); check the preview and column mapping | Maintenance planner |
| 2-3 | Export PLC projects for the pilot lines and upload them (or set up the optional collector: `collector-install.md`) | Controls engineer |
| 3-4 | Upload the storeroom list | Storeroom lead |
| 3-5 | Upload 3 to 5 OEM manuals for critical machines with no PLC (machine page → Manuals) | Maintenance engineer |
| 4-5 | Set criticality (1-5) and downtime cost per hour on critical machines | Maintenance lead + Racklore |

### The line on screen, if it is connected live

| Step | Where | Who |
|---|---|---|
| Invite people with their job and line | Settings > Team | Plant admin |
| Connect each source, approve its map, turn it on | Settings > Integrations > Live connections | Controls engineer |
| No floor plan? Draft the layout from the machine list, give sizes where known, publish | The line's Map | Plant admin |
| Approve the areas; look at the line in 3D | The line's Map | Line owner |
| A machine is stopped: take it from the map, then close it with the cause | The line's Map (phone) | Operator or technician |
| End of shift: draft the handover from the shift's data, sign; the next shift acknowledges | The line's Shift and Handover pages | Operators |
| Weekly: hold the review in meeting mode | The line's Review page | Line owner |
| Someone leaves: hand over their work first, then remove them | Workspace > Hand over, then Settings > Team | Plant admin |

A source whose clock is wrong shows its stops at the wrong time of day: set its time sync before turning it on.
While a source cannot be read, the KPIs list it as a gap: that time is neither running nor stopped.
On MQTT (Sparkplug B), if the list of signals is empty, have the edge node announce itself again (a rebirth): the
collector only reads, so it cannot ask. The handover and weekly review do not yet say when a stretch was not read:
check the line's KPI page. All open points: `rehearsal-findings.md`.

**Checkpoint:** every file imported, bad rows listed with their reason and fixed or accepted. The baseline (30 days before kickoff) is captured and shows at least 10 stops, or we say now that it will not.

## Week 2: review and verify

| Activity | Owner |
|---|---|
| Review queue: accept or reject AI suggestions (asset clean-up, manual parts, nameplates). Each shows its evidence: the source row, or the PDF page and quoted line. | Maintenance engineer |
| Physical spot check of a sample (at least 3 cabinets or 10 machines, ideally 50+ items) against the installed base | Controls engineer / technician |
| Record matches, misses (on the floor, not in the data) and extras; time the check per item: this is the manual baseline | Same |
| Fill gaps: nameplate photos for equipment in no file | Technician |

**Checkpoint:** the spot check is recorded. It confirms the installed base the spares and lifecycle review rests on; it is not a success criterion.

## Week 3: spares, lifecycle and risk

| Activity | Owner |
|---|---|
| Review spare matches per machine: valid spare, near miss (will not fit), no spare | Maintenance lead |
| Review lifecycle status; confirm or reject proposed lifecycle facts. "Unknown" means not researched yet. | Controls engineer |
| Review the risk ranking per machine and the plant risk report (PDF / Excel) | Maintenance lead + sponsor |

**Checkpoint:** a list of spares gaps on critical machines, agreed by the maintenance lead.

## Week 4: results and decision

| Activity | Owner |
|---|---|
| Measure the success criteria (the pilot window is the first 30 days) | Racklore, checked by sponsor |
| Results readout (1 h): numbers, gaps found, what did not work; final risk report handed over | All |
| Decision: expand, extend, or stop | Sponsor |
| If stop: exit and deletion (below) | Racklore + plant IT |

## Success criteria

Agreed at kickoff and written into the pilot agreement. The pilot measures against a **baseline of
the 30 days before kickoff**; the pilot window is the first 30 days after it. Every number is
computed by rule `impact-1` (`docs/impact-method.md`) from the plant's own records and shown with
the checks behind it.

| Criterion | How it is measured | Target |
|---|---|---|
| **Downtime minutes recovered per month** | Baseline downtime per month minus pilot downtime per month, from the stop log (or failure work orders if there is no log). Needs at least 10 stops in each window; otherwise we show both sides and no recovered number. | A positive number the maintenance lead accepts. A negative number is shown as it is. |
| **MTTR on repeat faults** | Mean minutes from stop to running again, for stops on the same machine with the same fault code within 14 days of an earlier one, baseline vs pilot | Down, or explained |
| **Answers with every citation checked** | Troubleshooting answers the plant's engineers read during the pilot: share where every cited source (manual page, fault-code row, past work order) was opened and found to say what the answer says | Every answer checked by an engineer; the unchecked ones are not counted |
| **Discontinued parts with no spare** | Discontinued or end-of-life parts installed on the pilot line with no valid spare on the shelf (none in stock, or only a near miss), confirmed by the maintenance lead | Every one on the line named, with its source |

The run-hours and production-volume checks of `impact-1` are reported next to the first number, so
a change from running the line differently is visible. We do not claim Racklore caused the whole
change.

We report misses honestly: equipment that appears in no file is listed separately as "not in any
export", and results the plant does not confirm are not counted.

## Roles

| Role | Side | Time needed | Responsibilities |
|---|---|---|---|
| Executive sponsor (plant or maintenance manager) | Plant | 2 h total | Goals, AI decision, go / no-go on day 30 |
| Maintenance planner | Plant | ~half a day in week 1 | Asset list, work orders |
| Controls engineer | Plant | ~1 day per week | PLC exports, spot check, lifecycle review |
| Maintenance / storeroom lead | Plant | ~half a day per week | Storeroom list, manuals, spares review |
| IT / OT security contact | Plant | ~half a day in week 0 | Security review, incident contact, deletion sign-off |
| Pilot lead | Racklore | Weekly 30 min check-in | Plan, environment, results |
| Support engineer | Racklore | As needed | Imports, parser issues, data fixes |

## What you get

- The downtime minutes recovered per month for the pilot line, with the "How we got this number"
  panel: the method, the source (stop log or work orders), every check passed or not.
- The installed base for the pilot area, with sources.
- The plant risk report as PDF and Excel. `sample/` holds one generated from synthetic demo data
  (`scripts/sample_report.py`), so you can see the format before sending anything.
- The list of spares gaps on critical machines, and end-of-life equipment with cited sources.

## Exit and deletion

At the end of the pilot, or at any time on request from the sponsor or IT contact:

1. **Export (if wanted):** the installed base and risk report as CSV / Excel / PDF; original files returned on request.
2. **Collector (if installed):** plant IT uninstalls the service (`collector-install.md`); the tenant admin revokes its key.
3. **Deletion (within 10 business days):** we delete the tenant, which removes every tenant row in
   the database; delete the tenant's `<tenant_id>/` folder in Supabase Storage; revoke all keys
   and invites.
4. **Backups:** they age out on Supabase's schedule; we state the date by which the last one expires.
5. **Confirmation:** written deletion confirmation to the sponsor and IT contact.

Deletion is run by Racklore today, not self-service (`security-overview.md`, section 9).
