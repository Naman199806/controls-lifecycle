# 30-day pilot plan

**Goal:** in 30 days, prove on one plant area (one or two lines and the machines around them) that
Racklore builds an accurate installed base from files the plant already has, for every kind of
equipment, finds the spares gaps that would stop a line, and does it in a fraction of the time of
a manual walkdown. Read-only toward plant systems throughout. The pilot is free.

For a faster, one-week guided version, see `guided-pilot.md`.

## Scope

- **Area:** 1 or 2 lines, with at least one machine the plant considers critical. Mixed equipment
  is ideal: PLC-controlled machines plus compressors, robots, drives or CNC machines.
- **Data:** the files in `data-request.md`: asset list, PLC exports, storeroom list, a few OEM
  manuals; work orders and nameplate photos if available.
- **Out of scope:** any connection to PLCs, MES or CMMS; any change to plant systems; any purchase
  or installation decision based only on the pilot.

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
| 1-3 | Export and upload the asset list (`/import/assets`); check the preview and column mapping | Maintenance planner |
| 2-3 | Export PLC projects for the pilot lines and upload them (or set up the optional collector: `collector-install.md`) | Controls engineer |
| 3-4 | Upload the storeroom list | Storeroom lead |
| 3-5 | Upload 3 to 5 OEM manuals for critical machines with no PLC (machine page → Manuals) | Maintenance engineer |
| 4-5 | Set criticality (1-5) and downtime cost per hour on critical machines | Maintenance lead + Racklore |

**Checkpoint:** every file imported, bad rows listed with their reason and fixed or accepted.

## Week 2: review and verify

| Activity | Owner |
|---|---|
| Review queue: accept or reject AI suggestions (asset clean-up, manual parts, nameplates). Each shows its evidence: the source row, or the PDF page and quoted line. | Maintenance engineer |
| Physical spot check of a sample (at least 3 cabinets or 10 machines, ideally 50+ items) against the installed base | Controls engineer / technician |
| Record matches, misses (on the floor, not in the data) and extras; time the check per item: this is the manual baseline | Same |
| Fill gaps: nameplate photos for equipment in no file | Technician |

**Checkpoint:** installed-base coverage measured (definition below).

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
| Measure the success criteria | Racklore, checked by sponsor |
| Results readout (1 h): numbers, gaps found, what did not work; final risk report handed over | All |
| Decision: expand, extend, or stop | Sponsor |
| If stop: exit and deletion (below) | Racklore + plant IT |

## Success criteria

Agreed at kickoff; the targets below are our proposal.

| Criterion | How it is measured | Target |
|---|---|---|
| **Installed-base coverage** | Items found in the data ÷ items found in the spot check, for the sample. Manufacturer and model (or catalog number and series for PLC modules) must match. | ≥ 90 % |
| **Spares gaps found** | Critical-machine parts with no valid spare (none in stock, or only a near miss), confirmed by the maintenance lead | Every gap in the pilot area listed; the plant judges which were unknown before |
| **Hours saved** | (Manual minutes per item from week 2 × items in the pilot area) − (hours spent on exports, review and spot check) | ≥ 50 % fewer hours than a full manual walkdown |

We report misses honestly: equipment that appears in no file is listed separately as "not in any
export".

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
