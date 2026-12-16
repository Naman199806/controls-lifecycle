# 227 Every department has a front door: its own ticket kinds, forms and queue

Why: maintenance, quality and controls already get work routed to them (200/203). EHS, materials, tooling, facilities, purchasing, planning, NPI, IT/OT and training don't. Their work is the input to their KPIs (224). They should use the same tickets, not a new silo.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

Own: `features/department-work/**`, `app/departments/[id]/work/**`, `services/api/src/api/routes/department_work.py`, store module `department_work.py`, migration `0227_department_work.sql`, and specs and e2e under your own names. Extend tickets through their public API. 222 owns the ticket side panel fields: put any change there under Integration notes. Depends on 223.

1. **Ticket kinds per department**, each with a short form, a default team and an SLA:
   - **EHS:** near miss, injury or first aid (no names of the injured stored in free text; a fixed private field visible only to EHS), unsafe condition, environmental spill, corrective action.
   - **Materials:** line-side shortage (links to the stop it caused), wrong part delivered, count discrepancy.
   - **Tooling:** tool or die damage, tool life reached, fixture change.
   - **Facilities:** utility failure (air, power, water, HVAC), building issue.
   - **Purchasing:** expedite request, supplier problem (supplier PPM input).
   - **Planning:** schedule change request.
   - **NPI:** launch issue, PPAP item.
   - **IT/OT:** OT system down, network, access.
   - **HR and training:** training request, skill sign-off.
2. **Department queue:** each department gets a queue page with its open work, ages and SLA breaches. It reuses the ticket list.
3. **Skills matrix** (HR and training): people × skills per line, with sign-off date and expiry. Coverage per line feeds 224, and gaps show on the line page.
4. **Cause links:** a stop can be tagged as caused by materials, tooling, facilities or quality. Then minutes lost count against that department in 224 (fixed rule: the tagged reason's minutes).
5. **Floor phone (205):** operators can raise any department's kind in 3 taps.
6. **Tests first:** routing per kind, SLA timers, the private EHS field's visibility, skills coverage, and cause-link minutes. Browser specs for one queue per department type and the skills matrix. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or CI). Open a normal PR. Keep your report under 200 words.
