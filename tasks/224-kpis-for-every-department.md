# 224 A KPI library for the 8 core departments, with fixed and cited formulas

Why: each department is judged on different numbers. A plant manager needs them side by side, and each person needs their own. Each KPI must be a fixed rule with a cited source and a known data source. When the data doesn't exist yet, the KPI says so. It never shows a guess. No AI in any calculation.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

**Running in parallel with 223–227:** build against `docs/org-contract.md`. Implement the names your brief owns, with a fake. For names other briefs own, put a minimal fake in your own tests that follows the contract. Don't wait for them.

Own: `packages/rules/src/rules/kpi_library/**`, `features/kpi-library/**`, `app/settings/kpis/**`, `services/api/src/api/routes/kpi_library.py`, store module `kpi_values.py`, migration `0224_kpi_library.sql`, and specs and e2e under your own names. Reuse KPI math that already exists (kpi.py, reliability.py, spc.py, changeovers.py, usage_meters.py, data_quality.py); call it, don't copy it. Depends on 223 (ownership).

1. **Library:** each KPI has a definition (name, formula, unit, direction good/bad, time grain, owner kind: line, machine, team, person or department), a citation, the data it needs, and the Racklore module that feeds it. Starter set:
   - **Production:** OEE, availability, performance, quality rate (ISO 22400-2); schedule attainment; units per labour hour.
   - **Maintenance:** MTTR, MTBF, PM compliance, planned work % and backlog weeks (SMRP Best Practices); repeat faults.
   - **Quality:** first pass yield, scrap %, defect PPM, open holds, customer complaints, cost of poor quality.
   - **Controls:** data trust (214), PLC changes reviewed, alarms per operator per hour (ISA-18.2).
   - **Process engineering:** Cpk/Ppk (AIAG SPC), cycle time against standard, open engineering changes.
   - **Continuous improvement:** verified minutes recovered, verified savings, projects closed on time.
   - **NPI:** gates on time, weeks to rate, PPAP status.
   - **Plant leadership:** cost of downtime (minutes × the plant's own cost per minute), goals on track.
   No other departments. Don't add any person-level absence or attendance KPI.
2. **Data status per KPI per owner:** live, partial (show coverage %), or "no data yet". "No data yet" names the module or connection that would feed it.
3. **Custom KPIs:** an admin can build one from existing measures (sum, ratio, average, per unit) with a formula preview against last month's data. A custom KPI is marked as custom and needs a written definition.
4. **Values:** compute them on a schedule in the worker and store them per owner, per day and per week. Roll-ups weight correctly (time-weighted or count-weighted as the definition says), never a plain average of percentages.
5. **Pages:** a library page to browse by department; each KPI page shows definition, citation, data status, owners and trend.
6. **Tests first:** unit tests for every formula against worked examples from its source, for weighting, and for no-data handling. A browser spec for the library and a custom KPI. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or CI). Open a normal PR. Keep your report under 200 words.
