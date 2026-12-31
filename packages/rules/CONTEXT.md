# rules

One job: the only code that says "compatible", and the home of every KPI formula and alert rule, each with a cited source.

## Reads
- Typed inputs from callers (devices from `parser`, stops, counters, states).
- Versioned YAML rule data in `src/rules/data/`, loaded by `rules.loader`; a rule without `source_url` and `source_note` is rejected.

## Does
Deterministic verdicts (`engine.py`), OEE and line KPIs (`kpi.py`, `live_kpi.py`, `kpi_library/`), live-signal state building (`signals.py`; counter wrap or reset, brief 382), ingest guards (`ingest_guards/`), alert rules (`live_alerts/`, `alerting.py`), line-layout checks (`layout_checks.py`: mm, bounds, 5% machine overlap, links), the not-to-scale draft layout from a machine order (`draft_layout.py`, brief 343), plant-map colouring (`plant_map.py`: a line shows its worst machine; OEE bands), the parts a minute a good counter shows for the 3D belts (`motion.py`, brief 341: no rate for a gap, a reset or an old reading). No LLM calls.

`signal_groups.py` (brief 365): which waiting signals are the same decision and may share one approval, what goes one by one and why, and when live values disagree. Suggests no approval; no LLM.
`try_change.py` (brief 347): the gate around a what-if asked at one machine (no number under 5 production days or 5 stops of the kind), which `line_sim` change a plain choice means, the assumed values, and where a later measurement fell against the estimate. It simulates nothing.
`downtime.py` (brief 357): which record a downtime figure comes from (stop log, else failure work orders, never added), the one meaning of downtime, and where the two records differ. Every screen uses it. The line health report's tables time work orders by it (brief 364).
`kpi_check.py` (briefs 161, 369): the plant's export beside what we compute from it, and our live number beside theirs per shift. A difference is split into fixed causes; the rest is "not explained" and never spread. A live number is never filled from the export.
`machine_test.py` (brief 374): pass, fail or cannot say for one guided run on one machine, from fixed limits, with the likely cause of each failure.
`source_identity.py` (brief 377): what a source says it is, cleaned to plain text, and whether a change is another device or an update. `known_simulators.py` is the only list that reads as "simulator" by name.
`one_source.py` (brief 373): puts the counted pieces in order for "which source, and where it changes". The choice itself is made in the database (`0373`), so every reader gets the same rows.
`machine_help.py` (brief 344): the earlier fixes of a stop as one line each with a count, and when "I'm on it" lets go (5 minutes of running).

`carried.py` (brief 359): how many of the plant's shifts an item has been open (days with no calendar), the weekly-review limits, and the at-most-three first-hour suggestion (safety, stops the line, due).

`plant_pc.py` (brief 367): when the plant PC's disk, restarts or service setting are a problem, the written limits, the three steps to fix each, and when a notice may go out.

## Writes
Returns verdict and KPI objects that carry their citations. Writes nothing.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `rules` in `.github/workflows/ci.yml` (`pytest -q`). Coverage floor 97 (`--cov-fail-under=97`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

## Source clock (brief 366)
`source_clock.py`: fixed limits (behind, ahead, jumping, cannot tell), the warning's words, when the order of two starts is uncertain, and the bounds of a correction. `data_quality.py` shows it as `source_clock` on the machine's state signal.

`machine_test.py` also builds the report from the stores passed in (`observe`, `report_body`) so the API and the daily job judge a run the same way (brief 376); `source_clock.Corrected` moved here for the same reason. `changeover_store.py` (brief 380) does the same for stored changeovers.

Brief 383: `signals.py` also says what was made while nothing was read (`unread_parts`) and which shift, day or run holds it (`parts_not_read`: inside counts, across an edge goes to neither).
