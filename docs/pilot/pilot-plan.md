# 30-day pilot plan

**Goal:** in 30 days, prove on one or two production lines that Controls Lifecycle builds an
accurate installed base from files your engineers already export, finds the spares gaps that
would stop a line, and does it in a fraction of the time of a manual walkdown. Read-only toward
plant systems throughout.

## Scope

- **Lines:** 1 or 2 lines, ideally ones with mixed vendors (Rockwell Automation, Siemens,
  Mitsubishi Electric) and at least one machine the plant considers critical.
- **Storeroom:** the storeroom (or the part of it) that serves those lines.
- **Out of scope:** any connection to PLCs, MES or CMMS; any change to plant systems; any purchase
  decision based only on the pilot.

## Week 0: readiness (before day 1)

| Activity | Owner | Done when |
|---|---|---|
| Security review: `security-overview.md`, `security-questionnaire.md` | Plant IT/OT security | Approved, or open items listed |
| Pilot agreement signed: scope, data handling, deletion, notification window | Sponsor + vendor | Signed |
| Pilot tenant created; plant admin invited | Vendor | Admin can sign in |
| Environment check: object storage with encryption on (`DOCUMENT_STORE=s3`), AI on or off per your choice (`ai:use` scope), region agreed | Vendor | Written confirmation to IT |
| Collector host chosen; outbound 443 approved | Plant IT | Firewall change ticket raised |

## Week 1: connect and collect

| Day | Activity | Owner |
|---|---|---|
| 1 | Kickoff (1 h): goals, success criteria, contacts | All |
| 1-2 | Install the collector (`collector-install.md`), `collector doctor` all PASS | Plant IT + vendor |
| 2-3 | Engineers export the projects for the pilot lines into the watched folder (L5X from Studio 5000, AML from TIA Portal, CSV from GX Works) | Controls engineer |
| 3-4 | Upload the storeroom list (CSV with at least part number and quantity on hand; bin location and manufacturer if available) | Maintenance / storeroom lead |
| 4-5 | Create plants, lines and machines; set criticality (1-5) and downtime cost per hour on critical machines (`services/api/src/api/schemas/machines.py`) | Controls engineer + vendor |

**Checkpoint:** every pilot-line export uploaded with a `job_succeeded` entry in the collector
audit log; storeroom imported.

## Week 2: verify the installed base

| Activity | Owner |
|---|---|
| Pick a sample of cabinets (at least 3, ideally 50+ devices) for a **physical spot check** against the parsed installed base | Controls engineer |
| Record matches, misses (device in the cabinet, not in the data) and extras | Controls engineer |
| Time the spot check per device: this is the manual baseline | Controls engineer |
| Fix gaps: missing exports, devices outside any project (stand-alone drives, panels) | Engineer + vendor |

**Checkpoint:** installed base coverage measured (definition below).

## Week 3: spares and lifecycle

| Activity | Owner |
|---|---|
| Review spare matches per machine: valid spare, series mismatch, no spare | Maintenance lead |
| Review lifecycle status of installed parts; confirm or reject proposed lifecycle facts in the review queue | Controls engineer |
| Review risk ranking per machine (lifecycle + spares exposure + criticality) | Maintenance lead + sponsor |
| Optional (if AI is enabled): nameplate photos for devices not covered by exports; migration plan for one end-of-life part | Technician / engineer |

**Checkpoint:** a list of spares gaps on critical machines, agreed by the maintenance lead.

Some views are API-only today (the storeroom match, `POST /match`, has no web page yet; see
`docs/demo-script.md`). Where a screen is missing, the vendor runs the API call and shares the result.

## Week 4: results and decision

| Activity | Owner |
|---|---|
| Measure the three success criteria (below) | Vendor, checked by sponsor |
| Results readout (1 h): numbers, gaps found, what did not work | All |
| Decision: expand, extend, or stop | Sponsor |
| If stop: exit and deletion process (below) | Vendor + plant IT |

## Success criteria

Agreed at kickoff; targets below are our proposal.

| Criterion | How it is measured | Target |
|---|---|---|
| **Installed base coverage** | Devices found in the data ÷ devices found in the physical spot check, for the sampled cabinets. Catalog number and series must match. | ≥ 90 % of devices in sampled cabinets that sit in a PLC project |
| **Spares gaps found** | Count of critical-machine devices with no valid spare (no stock, or only a series mismatch), confirmed by the maintenance lead. | Every gap on the pilot lines listed; the plant judges whether any were unknown before |
| **Hours saved vs manual walkdown** | (Manual minutes per device from week 2 × devices in the pilot lines) − (hours spent on exports, review and spot check with the product). | ≥ 50 % fewer hours than a full manual walkdown of the pilot lines |

We report misses honestly: devices that are not in any controller project (for example a stand-alone
drive with no network connection) are listed separately as "not visible from exports".

## Roles

| Role | Side | Time needed | Responsibilities |
|---|---|---|---|
| Executive sponsor (plant or maintenance manager) | Plant | 2 h total | Goals, decision at day 30 |
| Controls engineer | Plant | ~1 day per week | Exports, machine setup, spot check, lifecycle review |
| Maintenance / storeroom lead | Plant | ~half a day per week | Storeroom list, spares review |
| IT / OT security contact | Plant | ~half a day in week 0-1 | Security review, firewall, collector host, incident contact |
| Pilot lead | Vendor | Weekly 30 min check-in, on call | Plan, environment, results report |
| Support engineer | Vendor | As needed | Collector install, parser issues, data fixes |

## Data needed from the plant

| Data | Format | Notes |
|---|---|---|
| Controller project exports for the pilot lines | `.L5X` (Studio 5000), `.aml` (TIA Portal), `.csv` (GX Works) | Exports only; no `.ACD` files, no online connection |
| Storeroom list | CSV: part/catalog number and quantity on hand required; bin, manufacturer, description optional | Column names are matched flexibly (`packages/parser/src/parser/inventory/storeroom.py`) |
| Machine list per line, with critical machines marked | Entered in the web app | Downtime cost per hour, if you have it, sharpens the risk ranking |
| Spot-check results | Simple sheet: cabinet, device, catalog number, series | Used only to measure coverage |
| Nameplate photos (optional, AI) | JPEG / PNG / WebP | Only if AI is enabled for your tenant |

## Exit and deletion

At the end of the pilot, or at any time on request from the sponsor or IT contact:

1. **Collector:** plant IT stops and uninstalls the service (`collector-install.md`, section 8). The
   tenant admin revokes the API key. Nothing remains on plant systems except the files you own and
   the optional local audit log.
2. **Export:** on request, before deletion, we provide the installed base as CSV and can return the
   uploaded files.
3. **Deletion (vendor, within the period set in the pilot agreement; we propose 10 business days):** delete the tenant, which removes every
   tenant row through `on delete cascade` (`db/migrations/`); delete the tenant's `<tenant_id>/`
   prefix in object storage; revoke all keys and invites. Job status in the queue expires within
   7 days on its own.
4. **Backups:** database backups age out on the provider's schedule; we state the date by which the
   last backup containing your data expires.
5. **Confirmation:** a written deletion confirmation to the sponsor and IT contact.

Deletion is operator-run today, not self-service (see `security-overview.md`, section 9).
