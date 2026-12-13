# 198 Spares for each line, ready before the stop

Why: spares today are recommendations. A maintenance lead needs: which parts each machine uses, how many we have, where they are, what is below minimum, and to grab one for a work order.

Own: `features/spares/**`, `features/storeroom/**`, `app/spares/**`, API for parts BOM and stock if missing, browser specs under your own names. Agents for 195, 200, 201, 196, 197, 199 run in parallel: stay in your files.

1. **Parts list per machine (BOM):** part, vendor (full name), catalog (normalized), qty installed, critical yes/no; add by hand, import CSV, or accept a recommendation. Where-used shows every machine and line using a part.
2. **Stock:** on hand, min, max, storeroom location (bin), unit cost optional. Manual counts and CSV import from the storeroom/CMMS; read-only sync stays as is.
3. **Line coverage:** per line, "critical spares covered: 18 of 24", with the gaps listed by risk (criticality A machine, long lead time, obsolete per existing deterministic rules with cited source).
4. **Low stock list** with a reorder suggestion (quantity to reach max); export to CSV for purchasing. No ordering or payments from the app.
5. **Reserve on a work order:** from a work order, reserve parts; on-hand updates when the order closes; history kept.
6. Tests first: unit tests for coverage, reorder math, reserve/release; browser specs for BOM edit, low stock, reserve, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
