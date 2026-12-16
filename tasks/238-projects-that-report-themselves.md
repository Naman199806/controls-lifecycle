# 238 Projects that report themselves

Why: projects (201) are boards and timelines that people must update by hand. The facts are already in Racklore: tickets done, the KPI moving on the project's line, verified minutes recovered and goal links (225). A project should show its health from those facts, and each department's way of running projects should be a template.

Own: `features/projects/**` (except the board and timeline renderers, which you extend, not rewrite), new `features/project-health/**`, `packages/rules/src/rules/project_health.py`, `services/api/src/api/routes/project_health.py`, migration `0238_project_health.sql`, and specs under your own names.

1. **Health from facts,** a fixed rule with a written reason:
   - on track / at risk / off track, from milestones against dates, open tickets that block a milestone, the target KPI's trend (224) against the project goal (225), and days since the last update;
   - shown on every project card and in 226's "All projects under me".
2. **Department templates** (from `docs/departments.md`), each with phases, milestones, a default KPI and checklist items:
   - CI: A3, kaizen event;
   - NPI: APQP phases with the 18 PPAP elements;
   - process engineering: engineering change;
   - maintenance: reliability improvement;
   - quality: CAPA / 8D;
   - controls: PLC change and commissioning;
   - production: changeover reduction (216).
3. **Auto weekly update:** every Monday, draft the project's status from facts (what closed, KPI movement, next milestone). The owner can edit it before it posts. No AI writes it; it's a template filled with numbers.
4. **Close-out:** a project closes only with a result. Verified minutes or savings (215 rules), or "no measurable result" with a reason. Results feed 229 and the case study builder.
5. **Tests first:** the health rules for each input, template instantiation, the update draft, and the close-out rules. Browser specs for a template project and the health badges. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
