# Expected back-up time, version 2 (brief 164)

When a line stops, the tech's first question is "how long?". Brief 152 answers it with a fixed rule
(`rules.back_up_time.estimate`, method `back-up-time-1`). Brief 160 measured that rule on public packaging
data (PIADE, 5,000 sampled stops), and it came out level with a simple guess: "the median of every earlier
stop of the machine". Brief 164 builds version 2 (`rules.back_up_time.estimate_v2`, method `back-up-time-2`)
and measures it the same way.

Every part of version 2 is a fixed rule. There is no LLM, no randomness and no network, and it is read-only.

## The rule

1. **Stops that had ended.** A past stop counts only when it started *and ended* before the moment asked
   about. Version 1 counted any stop that had started before it.
2. **Four-step back-off.** Same machine and fault, then the fault on any machine of the line, then the
   machine with any fault, then any stop of the line. Each step needs at least 3 stops. The stop log is
   tried first, then stops found in work orders. One estimate never uses both.
3. **Recent stops count more.** The rule takes the newest 200 stops of the chosen step. Each stop's weight
   halves for every 50 newer stops (`0.5 ** (age / 50)`). The number is the weighted median.
4. **Calibrated upper bound** (split-conformal style). The rule takes the newest 200 earlier stops of the
   same machine and re-estimates each one as of its own start, using only stops that had ended by then. The
   bound is the estimate times the 80th percentile of actual ÷ estimate over those stops. With fewer than 30
   such stops, the bound is the plain 80th percentile of the stops used, and a note says so.
5. **Very short stops.** The rule reports the weighted share of stops used that lasted under a minute. When
   that share is half or more, a note says so.

The sentence reads: *"Usually running again in about 1 min (200 past stops; 8 in 10 within 3 min)."*

## The backtest

`scripts/public_proof/backtest_v2.py` replays the data. It uses brief 160's PIADE reader and walk
(`convert.read_piade`, `backtest.walk`), so the data, the sample and the baseline are the same as in brief
160:

- the same seed (`racklore-public-proof-160`), 1,000 stops per machine;
- one line per machine, as brief 160 imported it;
- each stop estimated at its start, to the second;
- the dataset's own elapsed time as the actual.

The script calls the rule with the history the API would read for that stop. To save time, the calibration
estimates are computed once per machine. A spot check then runs the full rule on the whole history, from
nothing, for 3 stops per machine. All 15 checks gave the same result.

Leak checks: no stop used, and no stop calibrated on, had started after the stop being estimated or was still
running when it started.

The results are in `docs/public-proof/back-up-time-v2.json`. Rerun with
`python scripts/public_proof/backtest_v2.py --data .public-data` (about 7 minutes).

### Results (5,000 stops; error in minutes)

| method | median abs. error | bound covers (target 80%) | median bound |
|---|---|---|---|
| baseline: machine median, 75th pct bound | 0.454 | 74.7% | 1.70 min |
| version 1 (`back-up-time-1`) | 0.424 | 72.9% | 1.58 min |
| **version 2 (`back-up-time-2`)** | **0.391** | **80.1%** | 2.01 min |

Version 1's numbers here (0.424 and 72.9%) match brief 160's run through the app (0.43 and 72.8%).

### By machine

| machine | baseline | version 1 | version 2 |
|---|---|---|---|
| s_1 | 0.913 / 74.6% | 0.738 / 73.2% | **0.678 / 79.3%** |
| s_2 | 0.424 / 73.7% | 0.483 / 70.2% | **0.407 / 79.1%** |
| s_3 | 0.677 / 74.6% | **0.644** / 74.1% | 0.650 / **80.5%** |
| s_4 | 0.328 / 75.0% | 0.262 / 71.8% | **0.250 / 79.7%** |
| s_5 | 0.423 / 75.4% | 0.295 / 75.4% | **0.258 / 81.7%** |

Each cell shows median absolute error / bound coverage.

Where version 2 does not win:

- **s_3, error:** version 1 is slightly better (0.644 vs 0.650).
- **Coverage on s_1 and s_2** is a little under 80% (79.3% and 79.1%). On s_5 it is a little over (81.7%).
- **Stops of a minute or more:** the bound covers only 63% of them. Stops under a minute are covered 95% of
  the time. The 80% holds over all stops, not separately for long and short ones.
- **Width:** the bound is wider. Its median is 2.0 min, against 1.6 min for version 1. That is the price of
  covering 80% rather than 73%.

### What each change did (variants on the same stops)

| variant | error | coverage |
|---|---|---|
| version 2 | 0.391 | 80.1% |
| no recency weighting (all 200 stops weigh the same) | 0.391 | 80.0% |
| bound = plain 80th percentile of the stops used (no calibration) | 0.391 | 79.2% |
| separate calibration for estimates under / over 1 min | 0.391 | 79.9% |

- **Most of the error gain comes from using up to 200 stops instead of 20.** Recency weighting is level
  overall. It helps on s_1, s_2, s_3 and s_4 (for example 0.407 vs 0.423 on s_2) and costs a little on s_5.
  It stays in the rule because a machine that changes (a new part, a new setting) should move the estimate
  first.
- **Calibration takes coverage from 79.2% to 80.1%.** By machine it is closer to the target on 3 of 5 (s_2, s_3 and s_4). On s_1 and s_5 the plain percentile was closer.
- **Separate handling of short stops did not help.** It was tried for the bound (split calibration) and for
  the error (reported separately for stops under and over a minute). It is kept as an option
  (`MethodV2(split_short=True)`), not the default.
- **The back-off never went past "same machine, any fault" on PIADE.** Each machine is its own line there,
  so the "fault on the line" step is the same as the machine step and "any stop of the line" is the same as
  "same machine, any fault". The order is covered by unit tests.

### Caveats

The settings (half-life 50, 200 stops, 200 calibration stops) were chosen on this same data. Round numbers
were used, and the results barely move between half-lives of 20 and 200. Still, a second dataset would make
the case stronger.

## Decision

Version 2 wins overall on both numbers:

- lower median error than the baseline and version 1;
- coverage nearer 80% than either, and not below either.

So it is the method that should replace version 1 (`verdict.replaces_v1: true` in the JSON).

`estimate()` (version 1) keeps its API and behaviour for now, and `estimate_v2()` takes the same inputs.
Switching the app over means editing files this brief does not own:

- the API route has to call `estimate_v2`;
- it has to read up to 200 stops per step, plus the machine's newest 200 stops for the calibration;
- it has to add `line_any` to its basis type;
- it has to return `upper_minutes`.

The route tests, the e2e tests and the web page assert version 1's numbers and wording, so they need
updating too. These changes are listed in the PR as integration notes.

## Switched on (brief 167)

The app now answers with version 2 (`routes/back_up_time.py` calls `estimate_v2`; the card says "8 in 10 stops like
this were running again within X"). One change to the rule on the way:

- **Specificity before source.** Version 2 as built in brief 164 tried the whole back-off on the stop log, then the
  whole back-off on work orders, so "any stop of this line" in the stop log beat "same machine and fault" in work
  orders. The order is now: same machine and fault (stop log, then work orders), the fault on the line (stop log,
  then work orders), the machine with any fault, then any stop of the line. One estimate still never mixes the two
  sources.
- **Backtest re-run, same seed and sample** (`scripts/public_proof/backtest_v2.py`): the numbers are unchanged to
  the last digit (median error 0.391 min against 0.454 for the baseline and 0.424 for version 1; the 80% bound
  covers 80.1% of stops against 74.7% and 72.9%), because PIADE has a stop log only, so the order across sources
  cannot show there. Version 2 still beats the baseline on both numbers (`verdict.replaces_v1: true`). The new order
  is pinned by `test_back_up_time_v2.py` instead.
- **What the API reads.** Per source, the newest 200 stops at each step (machine and fault, the fault, the machine,
  the line), so the calibration replays each of the machine's recent stops against the history read, not the
  line's entire history. That is the one place the app can differ from the backtest's full replay.
