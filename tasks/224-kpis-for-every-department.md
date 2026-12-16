# 224 A KPI library for every department, with fixed and cited formulas

Why: each department is judged on different numbers. A plant manager needs them side by side, and each person needs their own. Each KPI must be a fixed rule with a cited source and a known data source. When the data doesn't exist yet, the KPI says so. It never shows a guess. No AI in any calculation.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

Own: `packages/rules/src/rules/kpi_library/**`, `features/kpi-library/**`, `app/settings/kpis/**`, `services/api/src/api/routes/kpi_library.py`, store module `kpi_values.py`, migration `0224_kpi_library.sql`, and specs and e2e under your own names. Reuse KPI math that already exists (kpi.py, reliability.py, spc.py, changeovers.py, usage_meters.py, data_quality.py); call it, don't copy it. Depends on 223 (ownership).

1. **Library:** each KPI has a definition (name, formula, unit, direction good/bad, time grain, owner kind: line, machine, team, person or department), a citation, the data it needs, and the Racklore module that feeds it. Starter set:
   - **Production:** OEE, availability, performance, quality rate (ISO 22400-2); schedule attainment; units per labour hour.
   - **Maintenance:** MTTR, MTBF, PM compliance, planned work % and backlog weeks (SMRP Best Practices); repeat faults.
   - **Quality:** first pass yield, scrap %, defect PPM, open holds, customer complaints, cost of poor quality.
   - **Controls:** data trust (214), PLC changes reviewed, alarms per operator per hour (ISA-18.2).
   - **Process engineering:** Cpk/Ppk (AIAG SPC), cycle time against standard, open engineering changes.
   - **Continuous improvement:** verified minutes recovered, verified savings, projects closed on time.
   - **EHS:** TRIR and DART (OSHA, 200,000-hour base), near misses reported, open corrective actions, energy per unit.
   - **Planning:** schedule adherence, on-time delivery.
   - **Materials:** inventory record accuracy, line-side shortages causing stops (minutes).
   - **Purchasing:** supplier on-time delivery, supplier PPM, critical spares lead time.
   - **Tooling:** tool life against plan, tooling-caused downtime.
   - **Facilities:** utility-caused downtime minutes, energy per unit.
   - **NPI:** gates on time, weeks to rate, PPAP status.
   - **IT/OT:** OT system uptime, data latency.
   - **HR and training:** skills matrix coverage per line, overdue training.
   - **Finance:** cost of downtime, verified savings.
   Note: don't add any person-level absence or attendance KPI.
2. **Data status per KPI per owner:** live, partial (show coverage %), or "no data yet". "No data yet" names the module or connection that would feed it.
3. **Custom KPIs:** an admin can build one from existing measures (sum, ratio, average, per unit) with a formula preview against last month's data. A custom KPI is marked as custom and needs a written definition.
4. **Values:** compute them on a schedule in the worker and store them per owner, per day and per week. Roll-ups weight correctly (time-weighted or count-weighted as the definition says), never a plain average of percentages.
5. **Pages:** a library page to browse by department; each KPI page shows definition, citation, data status, owners and trend.
6. **Tests first:** unit tests for every formula against worked examples from its source, for weighting, and for no-data handling. A browser spec for the library and a custom KPI. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or CI). Open a normal PR. Keep your report under 200 words.
