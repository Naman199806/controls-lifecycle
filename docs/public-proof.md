# Proof on public data (brief 160)

Buyers ask "does it work?" before we have any customer data. This replays real line downtime from two public
datasets through the app (the table import API, the store and the fixed rules, on Postgres) and compares our
numbers with independent ones. Misses are reported, not hidden. The public page is
[`apps/landing/proof.html`](../apps/landing/proof.html); every number on it comes from
[`docs/public-proof/results.json`](public-proof/results.json).

## Run it

    python -m scripts.public_proof.fetch                       # download into .public-data/, check SHA-256
    PUBLIC_PROOF_DATABASE_URL=postgresql://...  python -m scripts.public_proof.run

`run.py` needs an empty local Postgres (it applies the migrations, like the e2e tests) and makes a throwaway
tenant there. It writes `docs/public-proof/results.json` and renders `apps/landing/proof.html` from it. The run is
deterministic: no ids, no clock time in the output. Run it twice and `diff` the two files. A full run takes about
6 to 25 minutes on a laptop, depending on load, most of it importing PIADE and the backtest.

The dataset files are never committed (`.public-data/` is gitignored). `fetch.py` pins their SHA-256; `run.py`
refuses files that differ unless `--no-verify` is given (only the synthetic test fixtures use that).

## The datasets (CC BY 4.0)

| Key | Dataset | Version, DOI | Files used |
|---|---|---|---|
| `heavy_clay` | *Overall Equipment Effectiveness and Downtime datasets in Heavy Clay production line*, Panos Ntoas and Andreas Kyprianou, University of Cyprus | v2 (Zenodo record 24553268, 2026-11-26), [10.5281/zenodo.24553268](https://doi.org/10.5281/zenodo.24553268) | `DowntimeDataset.csv`, `DowntimeDataset_afterLSS.csv`, `OEEdataset.csv`, `OEEdataset_afterLSS.csv`, `README.md` |
| `piade` | *Packaging Industry Anomaly DEtection (PIADE) Dataset*, Diego Tosato, Enrico Convento, Chiara Masiero, Gian Antonio Susto, Alessandro Beghi | 1.0.0 (2022-09-29), [10.5281/zenodo.7071747](https://doi.org/10.5281/zenodo.7071747) | `raw_data.csv` |

The brief named record 17855209 for the heavy clay data; its latest version is record 24553268 (v2). v2 leaves
the raw files unchanged and adds two corrected daily files we do not use (see "Limits").

## What runs

**A. Impact against an independent record (heavy clay).** Both stop logs go through `POST /lines/{id}/table-import`
(brief 145) as one line, one machine per `Stop Location`. The fixed mapping rules place date, start, end, duration
and stop type; the script then does what a person does in the preview: maps `Stop` to the fault code,
`Stop Location` to the machine, `Stop group` to the reason, and keeps `Product code` as a note (the value rules
can take it for a fault code). Planned and unplanned stops stay as the log's `Stop type` says. `rules.impact`
(through `api.reports.impact.line_impact`) then compares baseline = the before log's first to last day with
pilot = the after log's first to last day. Independent side (`convert.py`, no app code): the OEE exports'
`Sum of unplannedStopsTimeSec`, summed per campaign, divided per 30 calendar days of the same windows.

**B. What to fix first (heavy clay).** The before window only, ranked as the cockpit ranks losses:
`rules.kpi.pareto(..., "machine_reason")` then `rules.today.top_losses`, top 5. For each, the after window's
minutes for the same place and reason, per 30 days. Also by location, because the dataset's README says stop
reasons were renamed between the campaigns while locations were not. The improvement is the plant's Lean Six
Sigma project; Racklore played no part.

**C. Expected back-up time backtest (PIADE).** (Lead decision: a fixed random sample of 1,000 stops per machine, seed
`racklore-public-proof-160`, 5,000 of 92,084 stops. It was first 2,000 per machine; full runs at that size were
stopped for low memory on the machine that ran them, so the lead halved it. Every estimate still uses all earlier stops of its machine as
history.) Each `downtime` interval becomes a stop (machine = `equipment_ID`,
fault code = `alarm`); each machine is its own line, imported through the same table import. Walking forward per
machine, each stop is estimated at its own start with `api.routes.back_up_time.estimate_for` (brief 152), which
only reads stops that started strictly before. The actual is the dataset's `elapsed`. Metrics: median absolute
error (minutes) and upper-bound coverage (share of actual durations at or under the stated upper bound, the 75th
percentile the app shows; the brief calls it "P80 coverage"). Baseline: the median, and 75th percentile, of every
earlier stop on the same machine, any fault. The walk also counts estimates whose used stops started at or after
the stop (leak) or had not ended yet; both must be 0.

**D. Input checks (both).** `api.routes.input_checks.check_import` (brief 153) on every import, all flagged rows
counted by rule (the screen shows at most 1,000; the script lifts that cap for counting). Nothing is excluded.

## Headline numbers (runs of 2026-12-11, `public-proof-1`, two runs byte-identical)

`results.json` is the source; these are copied from it for reading.

- **Impact (heavy clay):** Racklore 139.9 downtime minutes recovered per month; OEE exports 185.6; gap -45.7
  (-24.6%). MTTR 13.6 -> 10.2 min. Unplanned minutes per shift-day: Racklore 96.0 -> 93.7, the log's duration
  column 99.8 -> 95.8, OEE exports 99.7 -> 95.3.
- **Back-up time (PIADE, sample of 5,000 of 92,084 stops): roughly level with the simple baseline, not a win.** Median absolute error 0.43 min (baseline 0.45);
  upper-bound coverage 72.8% (baseline 74.7%). Lower error than the baseline on 4 of 5 machines, higher on s_2; the
  baseline's range covers slightly more often on every machine.
- **Input checks:** 5 and 4 of the brick line's unplanned stops flagged (`stop_too_long`); about 1% on each
  packaging machine.

## Findings (real data against the app)

1. **The table import loses time on minute-precision logs.** With start, end and a duration column, it uses
   end - start and ignores the file's `StopDuration(min)` column. The brick logs' times are to the minute and their duration to 0.1 min, so about 0.5 min per stop
   is lost before and 0.2 after. That is most of the -24.6% gap. Fix (not in this brief's files): prefer the
   duration column when end - start is a whole number of minutes and the duration has decimals, or when they
   differ by under a minute.
2. **Input checks read at most 20,000 rows of one import** (`store.input_checks.MAX_IMPORT_ROWS`). On PIADE s_1
   (32,614 stops) 12,614 stops were never checked, and the "after an import" screen does not say so.
3. **Machine matching misses non-Latin names.** Three unplanned stops at two Greek-named locations stayed on the
   line although machines with exactly those names existed.
4. **The mapping rules leave common stop-log headers unplaced:** `Stop`, `Stop Location`, `Stop group`,
   `Product code`. With the AI proposer off a person maps them. On the synthetic fixture (one product code) the
   value rules took `Product code` for a fault code.
5. **Stop reasons were renamed between campaigns.** CUTTER · MECHANICAL FAILURE (44 stops) "drops to zero" after
   the project, but 40 of those stops carry "WIRE FAILURE" in the free text, and WIRE FAILURE is a new stop reason
   after (21 stops, 99 min, against 40 stops, 253.9 min before). `convert.relabels` finds such renames from the
   data; the page shows the like-for-like numbers.
6. Nothing crashed: no step needed an app change to run.

## Limits

- Two plants, neither a bottling line; replays after the fact, not a pilot. Nobody acted on our numbers.
- Heavy clay times are local plant time, read as UTC (one day shift, so no stop changes day).
- The two campaigns differ in length and season; both sides are normalised per 30 calendar days.
- v2 of the heavy clay data corrects *planned* time in the OEE files (an unworked second shift and cleanings).
  Planned time does not enter our comparison: only unplanned stop time does, which v2 leaves unchanged.
- Half of PIADE's stops last under a minute: short automatic stops that pull every error down.
- The table import keeps seconds; PIADE has milliseconds. Two stops starting within the same second on one
  machine share a natural key and are stored as one (counted as `merged_on_import`).
