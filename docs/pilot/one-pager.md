# Racklore: know what's installed, what's at risk, and whether the spare will fit

*For plant managers and maintenance leaders.*

## The problem

A plant runs on hundreds of machines from dozens of vendors: compressors, robots, CNC machines,
drives, sensors, gauges and the PLCs that tie them together. Some of it is 20 years old. When
something fails, three questions decide how long the line is down:

1. **What exactly is installed?** The asset list in the CMMS is incomplete, the drawings are out of date.
2. **Is there a spare, and will it actually fit?** "Same family" is not the same part.
3. **Which equipment is end of life, and where does that hurt most?**

Answering these by hand means walking the plant with a clipboard, and the answers go stale fast.

## What Racklore does

- **Builds your installed base from files you already have, for every kind of equipment.**
  - Your **asset list** from Maximo, SAP PM, Fiix or a spreadsheet covers the whole plant.
  - **PLC project exports** (Studio 5000, TIA Portal, GX Works2) list every controller and module,
    down to catalog number, series and firmware.
  - **OEM manuals and spare-parts lists** (PDF) give a machine its bill of spares, each part with
    the page it came from.
  - **Nameplate photos** from a phone fill the gaps.
- **Checks your storeroom against it.** For each part: a valid spare on the shelf, a near miss that
  will *not* fit, or no spare at all.
- **Ranks risk per machine.** End-of-life status, missing spares, how critical the machine is and
  what downtime costs, in one cited report (PDF and Excel). See `sample/` for one made from demo data.
- **Keeps facts honest.** Every "discontinued" or "use this successor" carries its source and the
  date it was checked. Anything not researched yet reads **Unknown**, never "fine".

## What it does not do

- **It never connects to your PLCs, machines, MES or CMMS** and never changes anything in them.
  You export files; we read the files.
- **AI never decides whether a part is safe to install.** Compatibility comes from fixed rules with
  cited vendor sources. AI proposes (reading a messy asset description, a manual's parts table, a
  nameplate photo) and labels each result "AI suggestion · needs review". A person confirms it.
  Your data is never used to train AI models, and AI can be switched off for your pilot.

## What a 30-day pilot looks like

| Week | What happens | Your team's time |
|---|---|---|
| 1 | Send the asset list, PLC exports for one or two lines, a few manuals and the storeroom list | Maintenance planner ~half a day, controls engineer ~half a day |
| 2 | Review AI suggestions; spot-check the data against real equipment | Engineer ~1 day |
| 3 | Review spares gaps and end-of-life equipment on critical machines | Maintenance lead ~half a day |
| 4 | Results, risk report, and a go / no-go decision | 1 hour meeting |

**We measure three things:** how much of the installed base we captured, how many spares gaps we
found on critical machines, and the hours saved compared with a manual walkdown.

The pilot is free. At the end, or whenever you ask, we delete your data and confirm in writing.

## For your IT and security team

Everything is in this folder:

- `security-overview.md`: data flow, where data lives, encryption, tenant isolation, AI, retention, subprocessors
- `security-questionnaire.md`: answers in SIG Lite style
- `data-request.md`: exactly which exports to send, and what to strip first
- `pilot-plan.md`: the 30-day plan · `pilot-agreement-outline.md`: what the pilot agreement covers
- `collector-install.md`: the optional on-site collector
