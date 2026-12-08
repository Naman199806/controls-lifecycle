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

## What a plant gets on day one

One line, one working day, no help from us: open **/onboard**, name the line and what an hour of
downtime costs it (default $25K, with the source shown and editable), and drop the files you have.
The **line health report** (PDF and Excel) then shows, every number cited to the rows it came from:

- **Discontinued and end-of-life parts installed**, and how many have **no spare on the shelf**;
- **Top repeat faults** in the last 90 days of work orders, the hours they cost and what that is at
  your line's rate;
- **PM gaps:** machines that fail and have no PM plan;
- **Knowledge gaps:** machines with no manual or no fault codes;
- **One headline sentence**, for example *"14 discontinued or end-of-life parts with no spare on a line
  that costs $25K an hour"*. It is always one of a fixed set of sentences filled with the numbers
  above, never written by an AI.

Every file card is optional; the report says which inputs are missing. Matches that need a person
(an asset name the CMMS uses that matches no machine, a spare part read from a manual) wait in one
short review queue, biggest downtime impact first.

The **pilot tracker** then compares baseline and now (downtime hours, MTTR, repeat faults) and lists
results that a person at the plant confirmed ("found 14 parts", "avoided a 6-hour stop"). It exports
as a one-page PDF for the plant manager. Only confirmed results appear on it.

## What we never do

- **We never connect to your PLCs, robots, HMIs, machines, MES or CMMS** and never change anything in
  them. You export files; we read the files. Nothing is written back, ever.
- **AI never decides whether a part is safe to install**, and never writes the headline or a result.
  Compatibility comes from fixed rules with cited vendor sources. AI proposes (reading a messy asset
  description, a manual's parts table, a nameplate photo) and labels each result "AI suggestion ·
  needs review". A person confirms it. Your data is never used to train AI models, and AI can be
  switched off for your pilot.
- **We never count a result you did not confirm**, and we never call a part "fine" that nobody
  researched: it reads **Unknown**.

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
- `playbook.md`: day 1 / week 1 / week 4 checklist and the success criteria we agree up front
- `pilot-plan.md`: the 30-day plan · `pilot-agreement-outline.md`: what the pilot agreement covers
- `collector-install.md`: the optional on-site collector
