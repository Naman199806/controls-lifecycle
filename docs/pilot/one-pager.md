# Controls Lifecycle: know what's installed, what's at risk, and whether the spare will fit

*For plant managers and maintenance leaders.*

## The problem

Your lines run on PLCs, drives and I/O from several vendors, some of it 15 or 20 years old. When a
part fails, three questions decide how long the line is down:

1. **What exactly is installed?** The drawings are out of date and the walkdown list is from years ago.
2. **Is there a spare, and will it actually fit?** "Same family" is not the same part. A series B
   module on the shelf does not replace a series C in the rack.
3. **Which parts are end of life, and on which machines does that hurt most?**

Answering these by hand means walking cabinets with a clipboard, and the answers go stale fast.

## What Controls Lifecycle does

- **Builds your installed base from files you already have.** Engineers export the controller
  projects they already maintain (Rockwell Studio 5000, Siemens TIA Portal, Mitsubishi GX Works).
  We read every controller, module, catalog number, series and firmware from them in minutes.
- **Checks your storeroom against it.** For each installed part: a valid spare on the shelf, a
  near-miss that will *not* fit (wrong series), or no spare at all.
- **Ranks risk per machine.** End-of-life parts, missing spares and how critical the machine is,
  in one list, so you spend the spares budget where downtime costs the most.
- **Keeps lifecycle facts honest.** Every "discontinued" or "use this successor" has a source, and a
  person approves it before it is used.

## What it does not do

- **It never connects to your PLCs, HMIs, MES or CMMS** and never changes anything in them. A small
  service reads exported files from a folder and sends them out over a standard encrypted web
  connection. It accepts no incoming connections.
- **AI never decides whether a part is safe to install.** Compatibility answers come from fixed
  rules with cited vendor sources. AI features (reading a nameplate photo, answering questions,
  drafting a migration plan) only suggest and explain, and they can be switched off for your site.

## What a 30-day pilot looks like

| Week | What happens | Your team's time |
|---|---|---|
| 1 | IT installs the collector; engineers export projects for one or two lines; storeroom list uploaded | Engineer ~1 day, IT ~half a day |
| 2 | We spot-check the data against real cabinets | Engineer ~1 day |
| 3 | Review spares gaps and end-of-life parts on critical machines | Maintenance lead ~half a day |
| 4 | Results and a go / no-go decision | 1 hour meeting |

**We measure three things:** how much of the installed base we captured, how many spares gaps we
found on critical machines, and how many hours it saved compared with a manual walkdown.

If you stop, we delete your data and confirm it in writing.

## For your IT and security team

Security overview, questionnaire answers and the collector install guide are in this folder:
`security-overview.md`, `security-questionnaire.md`, `collector-install.md`.
The full pilot plan is `pilot-plan.md`.
