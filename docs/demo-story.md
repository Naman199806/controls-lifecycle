# The demo story: one plant, the same numbers everywhere (brief 150)

Every page in the demo tells this one story. The plant, the people and every number are invented and labelled
**Sample data**. No real company names or logos.

- **Plant:** Lakeside Bottling, **Line 2** (the brief 139 rehearsal plant). A bottling line: Filler, Capper,
  Labeler, Case Packer, Palletizer. The filler's controller is `L2_Filler` (a 1756-L61 rack with a 1756-ENBT bridge).
- **Cost of downtime:** $21,600 an hour, the plant's own figure (finance, Line 2 contribution margin).
- **History:** 60 days. Baseline **Dec 5, 2026 to Jan 3, 2027** (30 days), pilot **Jan 4, 2027 to Feb 2, 2027**
  (30 days, day 1 = Jan 4).

Source files (edit these, nothing else holds the story):

| File | What it holds |
|---|---|
| `data/rehearsal/stops.json` | Brief 139: the machines, the 26 unplanned stops, the plant's cost |
| `data/rehearsal/story.json` | Brief 150: the cast, the two windows, the five use cases as dated events |
| `apps/web/lib/mock/story-data.ts` | Mirror of both files for the web demo (the test checks they agree) |
| `apps/web/lib/mock/story.ts` | The numbers, computed, and the words every surface uses (`FACTS`) |
| `scripts/seed_demo.py` | Seeds the same plant, its 26 stops as work orders, and the same use-case numbers |

## The cast (invented)

| Person | Role |
|---|---|
| Priya Raman | Plant manager |
| Tom Becker | Maintenance lead, owner of Line 2 |
| Luis Ortega | Night-shift maintenance tech |
| Glen Hartley | Senior filler tech, retired Dec 31, 2026 |
| Aisha Bello | Maintenance tech, joined Jan 4, 2027 |
| Ken Mori | Controls engineer |

## Baseline: the 30 days before the pilot

14 unplanned stops, 1,135 minutes. The filler's infeed jam (F201) four times, the capper's head 4 torque fault
(C22) three times, each time "adjusted". On Dec 21 nobody on nights knew the F201 reset sequence: 100 minutes.

| WO | Machine | Code | Start | Minutes |
|---|---|---|---|---|
| WO-24101 | Filler | F201 | Dec 6 07:10 | 95 |
| WO-24108 | Capper | C22 | Dec 8 14:30 | 70 |
| WO-24115 | Filler | F201 | Dec 10 09:05 | 110 |
| WO-24121 | Labeler | L05 | Dec 12 22:40 | 55 |
| WO-24127 | Case Packer | CP31 | Dec 14 03:15 | 80 |
| WO-24130 | Filler | F310 | Dec 15 11:20 | 120 |
| WO-24136 | Capper | C22 | Dec 17 16:45 | 85 |
| WO-24142 | Palletizer | P08 | Dec 19 06:00 | 40 |
| WO-24150 | Filler | F201 | Dec 21 13:10 | 100 |
| WO-24157 | Labeler | L05 | Dec 23 08:30 | 65 |
| WO-24163 | Case Packer | CP31 | Dec 26 19:55 | 90 |
| WO-24170 | Capper | C14 | Dec 28 10:40 | 45 |
| WO-24176 | Filler | F201 | Dec 30 05:25 | 105 |
| WO-24182 | Capper | C22 | Jan 2 15:15 | 75 |

## Pilot: 30 days, and the five use cases as dated events

| WO | Machine | Code | Start | Minutes | In the story |
|---|---|---|---|---|---|
| | Filler | | **Jan 4** | | **Use case 2: discontinued Ethernet bridge.** The day-one report flags ENET_1, a 1756-ENBT, discontinued, 0 on the shelf (bin MR-A-04). 1756-EN2T is the replacement for a person to check. Exposure if it fails with no spare: 8 h × $21,600 = **$172,800**. |
| WO-24190 | Filler | F201 | Jan 5 08:20 | 60 | Tom Becker saves the F201 fix to line main. |
| WO-24196 | Capper | C22 | **Jan 7** 13:00 | 50 | **Use case 4: retrofit that proves itself.** Head 4's clutch is replaced (CP-CLUTCH-H4, $310) instead of adjusted, as the capper manual says. Head 4 torque faults: **3 stops, 230 min** ($82,800) in the 30 days before, **0** after the swap. |
| WO-24203 | Labeler | L05 | Jan 9 21:35 | 40 | |
| WO-24209 | Filler | F201 | **Jan 12** 06:50 | 45 | **Use case 1: night-shift filler stop, owner away.** Luis Ortega follows the saved fix from the floor app: **45 min** against an F201 mean of **102.5 min** before the pilot, **57.5 min** saved, **$20,700**. |
| WO-24215 | Case Packer | CP31 | Jan 14 10:10 | 55 | |
| WO-24220 | Palletizer | P08 | Jan 16 17:30 | 30 | |
| | Filler | | **Jan 18** | | **Use case 3: the PLC change nobody approved.** A rung in L2_Filler's MainRoutine changed with no approved change request. Ken Mori files it after the fact on Jan 19. Racklore only reads the program. |
| WO-24226 | Filler | F310 | Jan 19 09:45 | 70 | The answer for F310 pointed at the bowl level probe; the tech rejected it (the cause was the CO2 supply). A person confirms before acting. |
| WO-24233 | Capper | C14 | Jan 21 04:15 | 35 | |
| WO-24238 | Labeler | L05 | Jan 23 12:00 | 35 | |
| WO-24245 | Case Packer | CP31 | Jan 26 15:40 | 50 | |
| WO-24251 | Filler | F201 | **Jan 29** 07:05 | 40 | **Use case 5: new tech, senior expert retired.** Glen Hartley retired; Aisha Bello asks the line. The answer cites 2 sources (the filler manual's fault table, WO-24209). **40 min**, 62.5 min saved, $22,500. |
| WO-24258 | Capper | C22 | Feb 1 11:30 | 45 | Head 2, not head 4. |

12 stops, 555 minutes.

## The result, by brief 140's rule

Rule `impact-1` (brief 140, `rules.impact`; `docs/impact-method.md` once merged): a stop belongs to the window its
start falls in; **MTTR** = stop minutes / stops; a **repeat stop** is the same fault on the same machine within 14
days of an earlier one in the same window; **downtime minutes recovered per month** = baseline minus pilot stop
minutes, each per 30 days. Rounding half away from zero, minutes to 0.1. Brief 140 is not merged yet: these numbers
were checked by running its `rules/impact.py` from the brief 140 branch on `stops.json`, and
`apps/web/lib/mock/impact.ts` mirrors it for the demo.

| | Baseline | Pilot |
|---|---|---|
| Stops | 14 | 12 |
| Stop minutes | 1,135 | 555 |
| **MTTR** | 1,135 / 14 = **81.1 min** | 555 / 12 = **46.3 min** |
| **Repeat stops** (within 14 days) | **6**: F201 Dec 10, 21, 30; C22 Dec 17; L05 Dec 23; CP31 Dec 26 | **3**: F201 Jan 12; L05 Jan 23 (13.6 days after Jan 9); CP31 Jan 26 |

- **Downtime recovered:** 1,135 − 555 = **580 min a month** (both windows are 30 days).
  - from faster fixes: 12 stops × (81.07 − 46.25) min = **417.9 min a month**
  - from fewer stops: (14 − 12) stops × 81.07 min = **162.1 min a month**
- **Value:** 580 min × $21,600 / 60 = **$208,800 a month**, at the plant's own cost.

### Cross-check: the 139 runbook's day-25 hand calculation

The pilot tracker today (before brief 140) counts repeat stops as (machine, fault) pairs seen 2 or more times and
shows MTTR in hours. On day 25 (Jan 4 to Jan 28) it shows **1.35 h → 0.78 h** and **4 → 3** repeat pairs, exactly
as `docs/runbooks/pilot-rehearsal.md` works it out. Same stops, older rule; the demo quotes the brief 140 numbers.

## Where each number appears

| Surface | Shows | From |
|---|---|---|
| Home | MTTR 81.1 → 46.3 min, repeat stops 6 → 3, 580 min a month, $208,800 a month | `HOME` in `lib/mock/story.ts` |
| Results (pilot tracker) | both windows, stops, MTTR, repeats, 580 min split 417.9 + 162.1, $208,800, $21,600 an hour | `RESULTS` |
| Case study example | MTTR, repeat stops, 580 min a month, the pilot window | `CASE_STUDY` |
| Tour | Home step: MTTR, repeats, 580 min; night-shift step: Jan 12, 45 min | `TOUR` |
| Use-case pages | the numbers above per use case | `numbersFor` in `features/use-cases/logic.ts` → `storyNumbers` |
| ROI calculator example | $21,600 an hour, 14 stops a month, 81.1 min to fix, 42.9% repeats | `roiExample` |
| Offline mock plant | the filler's `L2_Filler` devices, the storeroom's PLC parts (ENBT: 0 on hand) | `lib/mock.ts` |
| Seeded demo database | the plant, 5 machines, 26 work orders, the use-case numbers | `scripts/seed_demo.py` |

`apps/web/lib/mock/story.test.ts` (the consistency test) and `tests/e2e/test_demo_story.py` fail if any of these
disagree. Home, Results, the case study example and the tour pages read their sample data from their own feature
modules today; wiring them to `lib/mock/story.ts` is listed in the brief 150 PR's integration notes.
