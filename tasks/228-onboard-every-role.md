# 228 Onboard every person in 15 minutes, in any of the 8 departments

Why: today's onboarding (day-one and first-day checklists, go-live, invites, tour) gets a *plant* live. People still land on a screen that isn't about them. Since 223 knows each person's department, manager and lines, nobody should start empty. Each person confirms what's filled in, does one real piece of their own daily work, and sees their own numbers. The department list is in `docs/departments.md`. Follow it.

Own: new `features/person-onboarding/**`, `app/welcome/**`, `services/api/src/api/routes/person_onboarding.py`, store module `person_onboarding.py`, migration `0228_person_onboarding.sql`, and specs and e2e under your own names. Reuse invites, `features/onboarding` (day-one and first-day, extend them; don't fork), the tour, the adoption funnel, 221 (sidebar defaults), 223 (org), 224 (KPIs), 225 (goals) and 227 (department work). 221 owns `components/shell`: put any change there under Integration notes. Depends on 223; if 224, 225 or 227 aren't merged yet, hide those steps behind a check, don't stub them.

1. **Invite from the org:** when 223 imports people, an admin can invite a whole department or plant at once, by email or text link. The invite says who invited you and why ("Maria added you as line owner of Filler line 1").
2. **Welcome flow** (`/welcome`), at most 5 steps, each skippable and resumable:
   1. Sign in (company login where set up).
   2. **Confirm your patch:** lines, machines, processes or launches from 223 ownership, pre-filled. Fixing one sends a change request to the admin; it doesn't edit the org directly.
   3. **One real action** for the department, done on real data. Use the sample line only if the plant has no data yet, and label it.
      - Plant leadership: review one department's goals.
      - Production: tag reasons on today's untagged stops.
      - Maintenance: close a work order from the phone.
      - Quality: log or release a hold.
      - Controls: open data health and fix one gap.
      - Process engineering: review an SOP or open an engineering change.
      - Continuous improvement: turn one idea into a project.
      - NPI: start a launch from the APQP/PPAP template.
   4. **Your numbers:** the person's KPIs (224), or "no data yet" with the connection that would feed each one.
   5. **Agree goals:** accept or reply to goals the manager proposed (225). If none were proposed, skip this step and show nothing.
3. **Templates per department**, seeded once per plant and editable: shift handover, PM by usage, hold and rework flow, connection checklist, engineering change, A3 and kaizen, launch with APQP phases and the 18 PPAP elements.
4. **Phone first** for production, maintenance and quality: the whole flow works on the floor phone (205).
5. **Manager and admin view:** a setup status per person in 226 My team (invited, signed in, step 3 done), and nudges through 204 after 2 days without step 3. Allow at most 2 nudges.
6. **Champions:** an admin names one champion per department per plant. Champions get the setup checklist first, and their department's progress.
7. **Adoption funnel:** add "did step 3 within 24 hours" per department. That is the activation measure.
8. **Tests first:** the step order per department, skip and resume, the change request instead of an edit, the nudge limits, and the funnel counts. Browser specs for each department's flow on desktop, and production on phone. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
