# 213 The plant's loss tree and fault-code map

Why: every plant names its losses differently. Reasons must come from the plant's own loss tree (rolled up to the six big losses so KPIs compare), and PLC fault codes must map to reasons so most stops get a suggested reason without typing.

Own: new `features/loss-tree/**`, `app/settings/loss-tree/**`, API routes and migration for loss tree and fault map, browser specs under your own names. 211 reads these through exported functions; coordinate via integration notes.

1. **Loss tree editor:** up to 3 levels (e.g. Breakdown › Filler › Jam at infeed), each leaf rolled up to one of the six big losses (breakdowns, setup/changeover, minor stops, speed loss, startup rejects, production rejects) plus planned stops (excluded from availability). Start from a sample tree (labelled) or import CSV.
2. **Fault-code map:** per machine model or machine, fault code → leaf reason, imported from CSV or from 197 machine records' fault codes; unmapped faults listed by minutes so the biggest get mapped first.
3. **Changes are controlled:** editing the tree or the map after go-live goes through the line book change flow (202) with Production + Quality approval, because it changes past KPIs; a re-roll-up of history shows before/after numbers before approval.
4. **Validation:** no orphan reasons; renaming keeps history; retiring a reason maps its history to another.
5. Tests first: unit tests for roll-up, re-roll-up diff, validation; API tests; browser specs for editor, import, unmapped-faults list.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Normal PR. Report under 200 words.
