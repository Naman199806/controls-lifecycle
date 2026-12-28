# How we get "downtime minutes recovered"

This is the one method behind every MTTR, repeat-stop and recovered-minutes number Racklore shows: the pilot
tracker and pilot report, the case study, and a project's result check. The code is `packages/rules/src/rules/impact.py`
(rule version `impact-1`). You can redo every number below with a calculator and your own stop list.

## 1. The two windows

- **Baseline**: the 30 days before the pilot starts.
- **Pilot**: the first 30 days of the pilot (fewer while the pilot is younger than 30 days).

Both are whole days in UTC, first and last day included. A stop belongs to the window its **start** falls in.

## 2. Which records count as stops

This is one rule for every screen, report and export (`rules.downtime`, brief 357).

- A line has two records: its **stop log** (MES, PLC or live stop records) and its **failure work orders** from the
  CMMS (corrective orders, and orders with a failure code that are not preventive or inspection).
- A record **covers** a period when it starts before the period ends and runs on to its start or later. The stop
  log runs until the latest of its last stop, its last production count and the last time a live connection was seen.
- The stop log is used when it covers the period. If it does not, failure work orders are used. The two are never
  added together. When the other record covers the period and has a different total, the screen says by how much and
  lists the stops that are in only one (the same machine and times within 30 minutes are the same stop).
- A work order's stop starts when the order was opened. It ends after the order's recorded downtime minutes; if none
  was recorded, when the order was closed, at most 8 hours later.
- Orders that carry only a date are stored as midnight. Several on one machine and date, each with its own downtime
  minutes, are added up: they did not all happen at midnight.
- **Downtime** is unplanned stop minutes added up over machines; on one machine an overlap counts once. **Time with
  a machine stopped** is the wall-clock time and is a different number with its own name. **Time to repair** is
  downtime divided by stops.
- A baseline and its pilot use the same record. If the baseline's record does not cover the pilot, the result says
  the source changed and nothing is converted.
- A stop with **no end time** (or an end before its start) is left out of every number, and the count left out is
  shown next to the result.
- A signed handover and a published report keep the numbers they had.
- **Views of the stop log** (stop reasons, fault-code map, area numbers) total the stop log's downtime for their
  window. A line counted from work orders shows them empty and says why.
- **Work orders alone**: when the baseline is from work orders and this week is from the stop log, and work orders
  cover both, the line overview also shows both by work orders alone, under that name. The stop log stays the number.
- **One machine** is counted from the same record as its line, so the machines add up to the line.
- **Adding up exports:** `GET /v1/stops?counted=true` returns the rows behind the number (see the API reference).
- The line health report's tables count work orders alone, timed by this rule; its headline downtime line follows
  the rule above.

## 3. The numbers

| Number | How it is computed |
|---|---|
| Stop minutes | end − start, added up over the window's stops |
| **MTTR** (mean time to repair) | stop minutes ÷ number of stops. A mean, not a median. |
| **Repeat stop** | a stop on the **same machine** with the **same fault code** as an earlier stop in the same window that started **14 days or less** before it. Stops with no machine or no fault code are never repeats. |
| Downtime per month | stop minutes ÷ days in the window × 30 |
| **Downtime minutes recovered per month** | baseline downtime per month − pilot downtime per month |
| … from faster fixes | pilot stops per month × (MTTR before − MTTR after) |
| … from fewer stops | (baseline stops per month − pilot stops per month) × MTTR before |
| **Value per month** | recovered minutes × cost per hour ÷ 60 |

The two parts add up to the total (apart from rounding to 0.1 minute). A negative number means the line lost
time during the pilot; we show it as it is.

**Cost per hour.** Only the plant's own figure is called the plant's value. If the plant has not given one, we
use a public benchmark and say so on the number: Siemens, *The True Cost of Downtime 2024* (FMCG/CPG, about
$36,000 per hour). Benchmarks come from surveys of large manufacturers; your own figure may be much lower.

**Rounding.** Minutes to one decimal, dollars to whole dollars, half away from zero. Later steps start from the
rounded stop minutes you see on the screen.

## 4. Checks shown with every result

| Check | What happens |
|---|---|
| At least **10 stops** in each window | Otherwise: "Too few stops to compare". Both sides are still shown, but there is no recovered number and no dollars. |
| Windows of **equal length** | Flagged if not. Totals are still compared per 30 days; repeat-stop counts are raw counts. |
| **Run hours** per day | If given for both windows and more than 20% apart, flagged: part of the change may come from running the line differently. |
| **Production volume** per day | Same as run hours. |
| Stops with **missing end times** | Left out and counted, per window. |

None of these is ever hidden: the "How we got this number" panel lists every check, passed or not.

## 5. Worked example (check it yourself)

Baseline, 1 to 30 October (30 days): 10 stops of 60 minutes each.
Pilot, 31 October to 29 November (30 days): 10 stops of 45 minutes each. Plant cost: $12,000 an hour.

1. Stop minutes: baseline 10 × 60 = **600**, pilot 10 × 45 = **450**.
2. MTTR: 600 ÷ 10 = **60.0 min** before, 450 ÷ 10 = **45.0 min** during.
3. Downtime per month: 600 ÷ 30 × 30 = 600, and 450 ÷ 30 × 30 = 450.
4. Recovered: 600 − 450 = **150.0 minutes per month**.
   From faster fixes 10 × (60 − 45) = 150; from fewer stops (10 − 10) × 60 = 0.
5. Value: 150 × $12,000 ÷ 60 = **$30,000 per month** (the plant's own figure).

Both windows have 10 stops, so the minimum-sample check passes; they are the same length, and no stop is missing
an end. This example is a test (`packages/rules/tests/test_impact.py::test_worked_example_from_the_method_doc`).

## 6. What this number is not

- It is not a forecast. The ROI calculator (`rules.roi`) estimates what Racklore *could* save, with labelled
  assumptions; this method measures what *did* change, from the plant's own records.
- It does not claim Racklore caused the whole change. The checks above show what else moved.
- It never says a part is compatible or safe to install.

The web app has a mirror of this rule for the offline demo (`apps/web/features/impact/logic.ts`). Golden vectors
in `apps/web/features/impact/impact-vectors.json` make both give the same answer; `python -m rules.impact`
regenerates them.

## Stops found in work orders

Many plants never log stops separately. Their only record of a breakdown is a CMMS work order:
"Filler down, jammed star wheel", opened 02:14, completed 03:05. When a line has no stop log, Racklore can build
one from those work orders. We always call the result **stops found in work orders**, never a stop log, and the
pilot report says how each stop was timed. The code is `packages/rules/src/rules/stops_from_work_orders.py`
(rule version `wo-stops-1`).

### 1. Which work orders were breakdowns

Each work order is checked against fixed rules. Every rule that fires is shown next to the order, so a planner
can check it against the CMMS.

A work order is **left out** if any of these is true:

| Rule | Example |
|---|---|
| The work type is planned work | PM, Preventive, Inspection, Calibration, Programado, PM02, PM03 |
| It was opened by a PM schedule | Maximo `PMNUM` = PM200, Fiix "Scheduled Maintenance" = SM-12, MaintainX "Recurrence" = Weekly |
| Its asset is not on this line (when the line's assets are given) | "BOILER" on a bottling line |
| It has no asset | nothing to say which machine stopped |

Otherwise it is a breakdown if **at least one** of these is true:

| Rule | Words we look for |
|---|---|
| Work type | corrective, emergency, breakdown, repair, failure, reactive, unplanned, CM, EM, BD, PM01, correctivo, emergencia, avería, falla |
| Priority | emergency, urgent, critical, emergencia, urgente, crítica |
| Title or notes, English | down, stopped, stoppage, jam, jammed, fault, faulted, trip, tripped, breakdown, broke, broken, failed, seized, crashed, won't start, not running |
| Title or notes, Spanish | parado, parada, paro, detenido, no arranca, no enciende, no funciona, atasco, atascado, atorado, trabado, falla, fallo, avería, disparo, disparado, caído, fuera de servicio |

Words are matched as whole words, ignoring case and accents ("avería" = "averia"; "downstream" is not "down").
A planned order is never a breakdown, even when its notes say "down": that was planned downtime.

### 2. How long each stop was

From the order's own fields, in this order of trust. The method used is kept for every stop.

1. **Downtime field.** The order recorded downtime minutes (or hours). The stop starts when work started, or when
   the order was opened if no start was recorded, and lasts that long. A downtime of 0 is read as "not filled
   in", because many CMMS forms default to 0.
2. **Work started to work completed.**
3. **Opened to completed, capped at 8 hours.** Orders are often closed hours after the machine runs again, so
   one order counts for at most one 8-hour shift. Capped stops are marked.
4. **No end.** None of the above. The stop is listed but has no end, so the impact rule leaves it out of every
   number and counts it under "stops left out for a missing end time".

### 3. Two orders for one stop

Two breakdown orders on the **same machine** whose times **overlap** are one stop, from the earliest start to the
latest end (orders that only touch, one ending as the next starts, stay two stops). A merged stop is marked with
the **least** trusted method among its orders, so it never looks more exact than its weakest part. An order with
no end that was opened during another stop on the same machine joins that stop.

Worked example (Maximo-style export):

| Order | Times | Method |
|---|---|---|
| WO1001 "Filler down, jammed star wheel" | started 02:20, completed 03:05 | work started to completed |
| WO1006 "Filler stopped again, star wheel" | opened 02:30, completed 03:40 | opened to completed |

Same machine, overlapping: one stop, 02:20 to 03:40 = **80 minutes**, timed "opened to completed, capped at 8
hours" (the weaker of the two).

### 4. A person confirms the list

The rules propose; a person decides. The review screen shows every stop with its rule, reason and timing method,
and every work order that was left out with its reason. The reviewer excludes any stop that was not a real
stop and confirms once, with their name. Only the confirmed stops go to the impact rule, exactly like stops from a
stop log (start, end, machine, fault code). The confirmed list carries the SHA-256 of the export it came from.

### 5. What the pilot report says

Next to any number built on these stops, the report prints one sentence naming every method used, for example:

> Stops found in work orders (3 stops, not a stop log): 1 timed by work started to work completed, 2 timed by
> opened to completed, capped at 8 hours; 1 capped at 8 hours.

Use the same source in the baseline and the pilot windows. Comparing a stop log in one window with stops found
in work orders in the other compares two different measuring tapes.

## Stop durations
When a stop has both an end time and a duration that agree within 1 minute, the stop ends at start + duration, kept to the second (exports such as Evocon cut end times to the minute; brief 160 measured a 24.6% gap on downtime recovered without this). When they disagree by more than 1 minute, the end time is kept and the MES import lists a row warning naming both values.
