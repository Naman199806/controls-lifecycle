# 37 Demo seed + quickstart: one command to a believable demo plant

Own: `scripts/seed_demo.py`, `demo/**` (synthetic data: 3 machines across 2 lines, controller files, storeroom CSV,
nameplate images reused from evals generator), `docs/quickstart.md`, `docs/demo-script.md`, README "Quickstart" section.

- `python scripts/seed_demo.py --database-url ... [--reset]`: creates demo tenant + user, plant "Demo Plant - Line 3
  Bottling", lines, machines (filler PLC cell, capper with servo, case packer with robot), storeroom, devices via the
  real parsers from demo controller files, storeroom items via the real importer, and two pending lifecycle review
  proposals. Idempotent. Uses `store` repositories only (no raw SQL except creating the demo auth user in local dev).
- Synthetic controller files must look realistic (L5X for the filler with ControlLogix + ENBT/A + PowerFlex,
  AML for the capper, GX CSV for the case packer) and contain at least: one obsolete-looking module with a series
  mismatch in stock, one with no spare, one healthy.
- `docs/quickstart.md`: `make up` -> seed -> open web -> what to click. `docs/demo-script.md`: 5-minute investor demo
  narrative step by step (what to say, what to click, what the audience sees).
- Test: seed runs twice against testcontainers Postgres without duplicates (skip without Docker; CI has Docker).
