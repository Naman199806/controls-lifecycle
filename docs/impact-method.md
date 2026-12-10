# How we get "downtime minutes recovered"

This is the one method behind every MTTR, repeat-stop and recovered-minutes number Racklore shows: the pilot
tracker and pilot report, the case study, and a project's result check. The code is `packages/rules/src/rules/impact.py`
(rule version `impact-1`). You can redo every number below with a calculator and your own stop list.

## 1. The two windows

- **Baseline**: the 30 days before the pilot starts.
- **Pilot**: the first 30 days of the pilot (fewer while the pilot is younger than 30 days).

Both are whole days in UTC, first and last day included. A stop belongs to the window its **start** falls in.

## 2. Which records count as stops

- If the line has a **stop log** (MES or PLC stop records with a start and an end), we use it.
- If not, we use the line's **failure work orders** from the CMMS: corrective orders, and orders with a failure
  code that are not preventive or inspection. The stop starts when the order was opened. It ends after the
  order's recorded downtime minutes; if no downtime was recorded, it ends when the order was closed.
- Never both at once, so nothing is counted twice. Every result says which source it used.
- A stop with **no end time** (or an end before its start) is left out of every number, and the count left out is
  shown next to the result.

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
