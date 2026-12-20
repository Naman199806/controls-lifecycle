# Exercise 2: add a KPI with a cited source

**Task.** Add *First pass yield* (`first_pass_yield`, %): parts good at the first attempt divided by parts started.
Cite ISO 22400-2 as its source, give it a compute rule, and make "no parts started" answer *no data* (`None`).

**Why it matters.** A KPI is a fixed rule with a cited source. No LLM, no guess: a KPI with no data says "no data yet".

**Real code to read first:** `packages/rules/src/rules/kpi_library/catalog.py` (`DEFS`, `_d`, the `ISO`/`SMRP`/`RL` citations)
and `packages/rules/tests/test_kpi_library.py` (what every definition must have).

**Check.** `make first-week N=2`. **Known answer.** `solution.py`.
