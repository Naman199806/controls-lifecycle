# How we get "downtime minutes recovered"

<!-- Brief 140 owns this file and writes sections 1 to N above this line. Brief 149 adds the section below.
     If both land, keep brief 140's text and append this section at the end. -->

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
