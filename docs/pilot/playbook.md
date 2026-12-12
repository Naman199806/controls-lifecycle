# Pilot playbook: first line live in a day

*For the plant's pilot lead and for us. One line per pilot; three design-partner lines in the next 90 days.*

The goal of day 1 is a headline result the plant manager recognises, for example *"14 discontinued or
end-of-life parts with no spare on a line that costs $25K an hour"*, reached by the plant's own team in
one working day from files they already have. Everything happens in **/onboard**. Racklore only reads
files: nothing is ever written to a PLC, robot, HMI, MES or CMMS.

## Before day 1: agree the success criteria (30 minutes, with the plant manager)

Write them into the pilot's goals on step 1 of /onboard; they print on the pilot report.

| Criterion | Measured by | Typical target |
|---|---|---|
| **Downtime minutes recovered per month** | Tracker, rule `impact-1` (`docs/impact-method.md`): baseline (30 days before kickoff) vs the first 30 days; at least 10 stops in each | A positive number the maintenance lead accepts, with the checks shown |
| Obsolete parts with no spare found on the pilot line | Line health report, "with no spare" (cited device rows) | Every one on the line named by end of week 1 |
| Repeat faults named with their cost | Line health report, repeat faults (cited work orders) | Top 3 have an owner by week 4 |
| MTTR on repeat faults | Tracker: mean minutes from stop to running again, same machine and fault within 14 days | Down, or explained |
| Results the plant confirms | Tracker: confirmed results ("found 14 parts", "avoided a 6-hour stop") | At least 2 by week 4 |

The cost of downtime per hour is the plant's figure (finance, line P&L, or an agreed estimate) and its
source is written next to it. Until then the default is $25K an hour, shown as a default.

## What we need from the plant

Every file is optional: the report says which inputs are missing and works with the rest.

| Card | File | Who usually has it | Time |
|---|---|---|---|
| PLC project | Studio 5000 `.L5X`, TIA Portal AutomationML `.aml`, GX Works CSV | Controls engineer | 15 min |
| Robot / HMI backups | FANUC `.LS`, ABB RAPID, robot alarm logs; HMI alarm list (FactoryTalk, WinCC, Weintek, Pro-face) | Controls / robot tech | 15 min |
| Manuals | OEM manual PDFs for the line's machines | Maintenance planner | 15 min |
| Spares list | Storeroom export (part number, quantity on hand, bin) | Storeroom / MRO buyer | 10 min |
| **Stop / downtime log** | Start, end or duration, machine, reason (MES export or the line's stop sheet) for the 30 days before kickoff and since | MES admin / line supervisor | 20 min |
| CMMS work orders | Work-order export with asset, dates, failure code and downtime (Maximo, SAP PM, Fiix or any CSV), 12 months | Maintenance planner | 20 min |

Strip anything sensitive first (see `data-request.md`). No network access, VPN or plant credentials.

## Day 1 (one working day)

1. **Name the line and its cost of downtime per hour.** Keep the default $25K or enter the plant's
   figure with its source. Add the goals agreed above. Start the pilot: the baseline (stop minutes,
   MTTR, repeat faults over the 30 days before the start date) is captured from the stop log, or from
   the failure work orders if there is none.
2. **Drop files, one card each.** Each card says what we read and that we never write back; it ticks
   when its file is in. Skip what you do not have.
3. **Work the review queue.** The short list of matches that need a person, biggest downtime impact
   first: CMMS asset names that match no machine, and spare parts or fault codes read from manuals.
4. **Open the line health report.** Check the headline, then the cited rows behind it: click through
   the parts with no spare and the work orders behind each repeat fault. Download the PDF and Excel.
5. **Record the first result** ("found N parts with no spare") from the report and have the pilot lead
   confirm it.

**Done when:** the report shows a headline, every card is either done or knowingly skipped, and the
first result is confirmed.

## Week 1

- Finish the review queue; re-open the report (numbers update from the same files and rules).
- Request lifecycle research for parts that read Unknown (machine page): Unknown is never counted as safe.
- For each obsolete part with no spare: decide stock it, source a successor (rule verdict with its
  cited source), or accept the risk. Record what was done as a result.
- Give each top repeat fault an owner. Add missing manuals for machines listed under knowledge gaps.

## Week 4

- Export the **pilot report** (one page): goals, baseline vs now, downtime cost change at the line's
  rate, and the results the plant confirmed. Unconfirmed results never appear on it.
- Review against the success criteria with the plant manager: expand to the next line, extend, or stop.
- Stopping is just stopping: nothing was installed on the plant network and nothing was written to any
  plant system. On request we delete the data and confirm in writing.

## Rules we hold ourselves to

- Every number in the report cites the rows it came from (device, work order, machine).
- The headline is one of a fixed set of sentences filled with those numbers. No AI writes it.
- A result counts only after a person at the plant confirms it.
- Read-only toward PLCs, robots, HMIs, MES and CMMS. Always.
