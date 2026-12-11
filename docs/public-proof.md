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

## Headline numbers (runs of 2026-12-11, `public-proof-2`, two runs byte-identical)

`results.json` is the source; these are copied from it for reading. `public-proof-2` is the rerun after PR #195
(table importer keeps exact durations; input checks read every row).

- **Impact (heavy clay):** Racklore 176.9 downtime minutes recovered per month; OEE exports 185.6; gap -8.7
  (-4.7%). MTTR 14.1 -> 10.4 min. Unplanned minutes per shift-day: Racklore 99.8 -> 95.8, the log's duration
  column 99.8 -> 95.8, OEE exports 99.7 -> 95.3. Racklore now stores exactly the log's duration column (0.0 min
  apart on both campaigns); the remaining gap is the stop log and the OEE exports counting slightly different time
  (0.1 min per shift-day before, 0.5 after). History: the first run (`public-proof-1`), when the import rebuilt every
  duration from minute-rounded start and end times, gave 139.9 against 185.6, a gap of -45.7 (-24.6%).
- **Back-up time (PIADE, sample of 5,000 of 92,084 stops): roughly level with the simple baseline, not a win.** Median absolute error 0.43 min (baseline 0.45);
  upper-bound coverage 72.8% (baseline 74.7%). Lower error than the baseline on 4 of 5 machines, higher on s_2; the
  baseline's range covers slightly more often on every machine.
- **Input checks:** every unplanned stop of every import is now checked (s_1: all 32,614). Flagged, all
  `stop_too_long`: brick line 5 of 438 before and 4 of 396 after; packaging s_1 337, s_2 174, s_3 79, s_4 183,
  s_5 160 (about 1% each). In the first run the checks read at most 20,000 rows of one import, so 12,614 of s_1's
  32,614 stops were never checked (201 flagged then).

## Findings (real data against the app)

1. **Fixed in PR #195: the table import lost time on minute-precision logs.** With start, end and a duration
   column it used end - start and ignored the file's `StopDuration(min)` column, losing about 0.5 min per stop
   before and 0.2 after: most of the first run's -24.6% gap. The import now takes the duration when it agrees with
   end - start within a minute; on this data Racklore's stored minutes equal the log's column.
2. **Fixed in PR #195: input checks read at most 20,000 rows of one import.** They now read an import in pages
   (`store.input_checks.PAGE_ROWS`) up to a 250,000-row safety cap and say "checked X of Y rows" if it is hit.
   On PIADE s_1 all 32,614 stops are checked (12,614 were missed before).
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
