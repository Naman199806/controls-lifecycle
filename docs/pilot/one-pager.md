# Racklore: get downtime minutes back on your line

*For plant managers and maintenance leaders.*

## The number we report

**Downtime minutes recovered per month**: the line's stop minutes in the 30 days before the pilot,
minus the first 30 days of the pilot, from your own stop log. One published method (rule `impact-1`,
`docs/impact-method.md`); you can redo it with a calculator. It needs at least 10 stops in each
window, shows every check next to the result, and never claims Racklore caused the whole change.
If the line lost time, it says so.

Racklore also reports mean time to repair on repeat faults, and the discontinued parts on the line
that have no spare.

**What we have proved so far, and what we have not.** We have no customer pilot result yet.
`proof.html` on our site replays public stop logs through the same rules: on a brick line's
published logs our number was 176.9 minutes per month against 185.6 from the plant's own OEE
export, 4.7 % lower. That checks our *accuracy* on data we did not write. It is not an impact claim
and not a pilot result.

## The problem

A plant runs on hundreds of machines from dozens of vendors: compressors, robots, CNC machines,
drives, sensors, gauges and the PLCs that tie them together. Some of it is 20 years old. Every
stop costs minutes, and the same faults come back. When something fails, three questions decide how
long the line is down:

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
| 1 | Send the stop log and work orders for one automated line, the asset list, PLC exports, a few manuals and the storeroom list | Maintenance planner ~half a day, controls engineer ~half a day |
| 2 | Review AI suggestions; spot-check the data against real equipment | Engineer ~1 day |
| 3 | Review spares gaps and end-of-life equipment on critical machines | Maintenance lead ~half a day |
| 4 | Results, risk report, and a go / no-go decision | 1 hour meeting |

**We measure four things, agreed up front:** downtime minutes recovered per month (baseline: the 30
days before kickoff), MTTR on repeat faults, answers with every citation checked, and discontinued
parts with no spare. Week 1 also needs the line's **stop log**; see `data-request.md`.

The pilot is free. At the end, or whenever you ask, we delete your data and confirm in writing.

## For your IT and security team

Everything is in this folder:

- `security-overview.md`: data flow, where data lives, encryption, tenant isolation, AI, retention, subprocessors
- `security-questionnaire.md`: answers in SIG Lite style
- `data-request.md`: exactly which exports to send, and what to strip first
- `playbook.md`: day 1 / week 1 / week 4 checklist and the success criteria we agree up front
- `pilot-plan.md`: the 30-day plan · `pilot-agreement-outline.md`: what the pilot agreement covers
- `collector-install.md`: the optional on-site collector
