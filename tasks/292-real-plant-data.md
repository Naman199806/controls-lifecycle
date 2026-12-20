# 292 Data that survives a real plant

Why: real PLCs do things plantsim does not: counters roll over or reset at shift change, a PLC reboots, clocks drift, tags come back in the wrong units, the same reading arrives twice. Any of these makes OEE wrong in week one of a pilot.

Own: `packages/rules/src/rules/ingest_guards/**`, `services/collector/src/collector/normalize/**` and new plantsim fault modes in `services/plantsim/src/plantsim/faults/**`.

1. **Counters:** rollover at 16/32-bit, resets to 0 (PLC restart or shift reset) and backwards jumps are told apart by fixed rules and never counted as negative or huge production. Each correction is recorded with the reason.
2. **Time:** clock drift corrected against collector time; out-of-order and duplicate readings dropped idempotently; DST and shift calendars that cross midnight handled (test the March and November switches).
3. **Units and scaling:** each mapped tag carries its unit and scale; a value outside the tag's physical range is held as suspect, not used.
4. **Gaps:** missing data is shown as unknown, never as stopped or running.
5. **plantsim fault modes** for each case above, and a test per case that the live numbers (284) and the shift OEE stay correct. Data health (data-quality page) lists every guard that fired.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
