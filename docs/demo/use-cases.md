# Demo use cases: talk track (brief 133)

Five stories for a plant manager or an investor, each about 2 minutes. Open `/use-cases`, pick a
card, and follow the walkthrough steps; each step deep-links into a real demo screen.

**Say this first, every time:** the plant, the line and every Racklore number (minutes, dollars,
OEE, payback) are a **demo scenario on sample data**. The industry figures are public and each one
is shown with its source and year. We have no pilot results yet.

Dollars follow the machine's downtime cost setting. In the web demo the Filler PLC cell on Filler
line 1 is set to $4,800 per hour, so the page shows the numbers below. The database seed
(`scripts/seed_demo.py`) uses its own setting ($12,000 per hour), so its dollars differ; the
formulas are the same (`use_case_results`).

Rules when you talk: quote public figures exactly with source and year, never round them up, and
never use the automotive figure for this bottling line. Racklore suggests and cites; a person decides.

---

## 1. Night-shift filler stop, owner away

- **Situation (0:00-0:30).** 2 a.m. The filler stops on fault E-101. The line owner is asleep;
  last month they saved the fix to line main.
- **What Racklore shows (0:30-1:30).** Cockpit: the stop is the top item. Floor app: the tech scans
  the machine and gets line main's approved E-101 guide. Troubleshoot: the same fault with the
  manual page and last time's work order.
- **Result (1:30-2:00).** Fixed in 18 minutes instead of about 135 waiting for the owner:
  117 minutes saved, $9,360 of downtime avoided at $4,800 per hour (demo scenario on sample data).
- **Why it matters.** Siemens, The True Cost of Downtime 2024: in FMCG/CPG an hour of downtime costs
  about $36,000. ABB (2023): most industrial respondents put sudden downtime at $10,000 to $500,000
  per hour.

## 2. Discontinued Ethernet bridge

- **Situation.** A 1756-ENBT bridge is installed in the filler rack. No spare is on the shelf.
- **What Racklore shows.** Cockpit flags "obsolete, no spare" before it fails. Parts tab: the
  lifecycle status with its source. Rockwell Automation lists 1756-EN2T as the functional
  replacement: Racklore shows it as the part to check, not as a verdict. Projects: open a project
  to plan the swap.
- **Result.** Found ahead of a failure. If it had failed with no spare, about 8 hours down is
  $38,400 of exposure at $4,800 per hour (demo scenario on sample data).
- **Source.** Rockwell Automation product page: 1756-ENBT discontinued December 31, 2021;
  functional replacement 1756-EN2T.

## 3. The PLC change nobody approved

- **Situation.** A rung change shows up in the filler program. No change request was approved.
- **What Racklore shows.** Changes tab: the version diff and the fault rate before and after.
  The cockpit flags the change without an approved request. Changes (MOC): the request is filed
  after the fact, so the record is complete. Racklore only reads the program; it never writes to a PLC.
- **Result.** 1 unapproved rung change caught, 1 change request filed after the fact (demo
  scenario on sample data).
- **Why it matters.** Copia Automation survey (2024, reported by DevOps.com): about half of downtime
  at surveyed large manufacturers is tied to industrial code changes, code confusion or PLC issues.
  ServiceMax / Vanson Bourne (2017, reported by CTE): user error causes 23% of unplanned downtime in
  manufacturing.

## 4. Retrofit that proves itself

- **Situation.** The team retrofitted the filler fixture. The manager asks: did it work?
- **What Racklore shows.** Retrofit and Projects: OEE from MES data for 10 production days before
  and 10 after, with the ISO 22400 formulas. Payback from a fixed calculator.
- **Result.** OEE 70.1% to 73.2%: +3.1 points. An $18,000 retrofit pays back in about 6.0
  production days at 20 planned hours a day and $4,800 per hour (demo scenario on sample data).
- **Why it matters.** Siemens, The True Cost of Downtime 2024: unplanned downtime costs the world's
  500 largest companies about $1.4 trillion a year, 11% of their revenue (8% in 2019).

## 5. New tech, senior expert retired

- **Situation.** The same E-101 stop, but the senior tech who knew this filler has retired. A new
  tech is on shift.
- **What Racklore shows.** Line main / Ask: the answer comes from line main with its cited
  sources (the approved guide and the manual page). A person confirms before acting; the answer
  never says a part is safe to install.
- **Result.** Fixed in 18 minutes from a cited answer with 2 sources (demo scenario on sample data).
- **Why it matters.** Deloitte and The Manufacturing Institute (2024): US manufacturing may need
  3.8 million workers from 2024 to 2033, and about 1.9 million of those jobs could go unfilled.

---

Sources and access dates: `data/benchmarks/sources.yml`.
