# 227 Department front doors: each core department gets its own work types and queue

Why: production, maintenance, quality and controls already get work routed to them (200/203). Process engineering, continuous improvement, NPI / launch and plant leadership don't. Every department's work is the input to its KPIs (224). It goes through the same tickets, not a new silo. Scope is the 8 core departments only: the department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

**Running in parallel with 223–227:** build against `docs/org-contract.md`. Implement the names your brief owns, with a fake. For names other briefs own, put a minimal fake in your own tests that follows the contract. Don't wait for them.

Own: `features/department-work/**`, `app/departments/[id]/work/**`, `services/api/src/api/routes/department_work.py`, store module `department_work.py`, migration `0227_department_work.sql`, and specs and e2e under your own names. Extend tickets through their public API. 222 owns the ticket side panel fields: put any change there under Integration notes. Depends on 223.

1. **Ticket kinds per department**, each with a short form, a default team and an SLA:
   - **Process engineering:** engineering change request (what, why, affected machines/SOPs, approval by quality and production, reusing the 202 line book approval flow), standard work update, cycle time study request.
   - **Continuous improvement:** improvement idea (from anyone, a 3-tap form on the floor phone), kaizen event, A3 / problem-solving record linked to a project.
   - **NPI / launch:** launch issue, PPAP item (element, owner, due, status), gate review.
   - **Plant leadership:** escalation (from any ticket that breaches its SLA twice, or raised by hand).
   - **Existing departments:** check that the production, maintenance, quality and controls kinds are labelled with their department. Add none for them.
2. **Department queue** (`/departments/{id}/work`): open work, ages and SLA breaches. It reuses the ticket list.
3. **Ideas to projects:** CI can turn an idea into a project (201) with one click. The idea's author stays credited, and verified savings and minutes come back to the idea.
4. **Cause links:** a stop can be tagged as caused by quality, controls or process (engineering). Those minutes then count against that department in 224 (fixed rule: the tagged reason's minutes).
5. **Tests first:** routing per kind, SLA timers, escalation rules, idea to project, cause-link minutes. Browser specs for one queue per new department and the engineering change flow. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
