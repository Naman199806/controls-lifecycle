# 225 Goals that cascade from company to person, and a scorecard for everyone

Why: a company goal (say, "recover 10% of downtime minutes") should flow down to plants, then departments, then teams, then people. Each person should see how their goals add up to their manager's. Today goals don't exist outside projects.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

**Running in parallel with 223–227:** build against `docs/org-contract.md`. Implement the names your brief owns, with a fake. For names other briefs own, put a minimal fake in your own tests that follows the contract. Don't wait for them.

Own: `features/goals/**`, `features/scorecard/**`, `app/me/scorecard/**`, `app/goals/**`, `services/api/src/api/routes/goals.py`, store module `goals.py`, migration `0225_goals.sql`, `packages/rules/src/rules/goals.py`, and specs and e2e under your own names. Depends on 223 (org) and 224 (KPI library).

1. **Goal:** a KPI from 224, an owner (company, plant, department, team or person), a target, a baseline, a by-when date, and an optional parent goal. A goal can also be a milestone ("Line 3 changeover under 20 min by Q2") linked to a project (201).
2. **Cascade:** a manager splits a goal down to their reports. The children's targets must add up to, or support, the parent's (the rule says how per KPI type). Show a tree from a company goal down to each person, coloured by on track / at risk / off track. The status rule is fixed: projected value from the trend against the target and date.
3. **Agreement:** the person proposes, or the manager sets. Either way the other side accepts or sends back with a note. Keep the history of every change.
4. **Check-ins:** a weekly or monthly note from the goal owner ("on track / at risk / off track" plus text). It is prefilled with the KPI movement; the person only writes the why.
5. **My scorecard** (`/me/scorecard`): my goals with progress, my KPIs from 224, my projects, my overdue tickets, and what changed since last week. Phone-friendly.
6. **Periods:** quarterly or yearly, set per company. Closed periods are read-only, and goals can be copied forward.
7. **Visibility:** 223's `can_see`. Peers see each other's goals only where the company turns that on.
8. **Tests first:** cascade sums, status projection, approval flow, closing a period, visibility. Browser specs for the cascade tree, the scorecard and a check-in. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or CI). Open a normal PR. Keep your report under 200 words.
