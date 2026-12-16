# 223 Reports to: everyone tracks their own KPIs and projects, and each manager sees everyone under them

Why: a line owner should see their own KPIs, goals and projects in one place. Their manager should see the same for every person under them, and the manager's manager for everyone under *them*. This should work the same way in every department (production, maintenance, quality, controls). Today we roll up by place (219: line → plant → company), but not by people. This brief adds the people tree next to the place tree.

Own: new `features/people/**`, `app/me/scorecard/**`, `app/team/**`, `packages/store/src/store/reporting.py`, `services/api/src/api/routes/reporting.py`, migration `0223_reporting_lines.sql`, `packages/rules/src/rules/scorecard.py`, and browser specs and e2e under your own names. Reuse KPIs and weighting (219), projects (201), tickets (203), teams (200), permissions (206), notifications (204), trust badges (214), PM (217) and rounds (218). 221 owns `components/shell`: if you need a sidebar entry, write it under Integration notes. Don't edit 221's files.

1. **Reporting lines.** Each person has at most one "reports to". Admins set it in Settings › Team: pick a manager per person, or import a CSV of email,manager_email. Show the tree with drag-to-move, and block cycles. A person with no manager is a top of the tree. Each person also gets a department (Production, Maintenance, Quality, Controls, or a custom name).
2. **What a person owns** decides their KPIs. Use only fixed, cited rules in `rules/scorecard.py`; no AI:
   - Line owner: their lines' OEE, downtime minutes, minutes recovered (verified), stop-reason coverage.
   - Maintenance: tickets closed, mean time to repair, PM done on time, repeat faults on their machines.
   - Quality: open holds, rework tickets, rounds done on time.
   - Controls: data trust of their lines, PLC changes reviewed, connections healthy.
   - Every role also gets: their projects (on track / at risk / off track), and their overdue tickets.
   Each number links to the page it comes from, and shows a trust badge when its data isn't trusted yet.
3. **Goals.** A person or their manager sets a goal per KPI (target and by-when). If the person proposes it, the manager approves it. Show the history of goal changes. With no goal set, show the trend against the person's own last 4 weeks.
4. **My scorecard** (`/me/scorecard`): my KPIs against my goals (this week, 4-week trend), my projects, my open and overdue tickets, and what changed since last week. Phone-friendly.
5. **My team** (`/team`): one row per direct report, with their KPIs against goals, projects at risk and overdue tickets. Expand a row to see that person's reports. Add a toggle between "Direct reports" and "Everyone under me". Team totals use the 219 weighting, never a plain average of percentages. Click a person to open their scorecard.
6. **All projects under me:** one list or board of every project owned by anyone in my subtree, filterable by person, department, line and status. Reuse the 201 views; don't copy them.
7. **Who can see what**, checked on the server: you see yourself and everyone under you. You don't see peers or anyone above you. Admins and the operations role see everyone. Add the routes to the permission inventory (206).
8. **Weekly note to managers** (opt-in, 204): who moved, which goals are at risk, and which projects went off track in their subtree.
9. **Tone:** this tracks the line and the work, not the person's minutes at a desk. No leaderboard ranking people against each other, and no activity tracking.
10. **Demo data:** a labelled sample tree with an operations director, 2 plant managers, a maintenance manager and a quality lead, plus line owners and techs under them.
11. **Tests first:** unit tests for cycle checks, subtree visibility, the KPI per role, goal approval and weighted totals; API tests that a peer or a person above gets 403/404; browser specs for scorecard, team (both toggles) and projects under me; an e2e scenario.

Done means: web tests, tsc, touched Python tests, your own specs (one file at a time with `--workers=1`, or let CI run them). You may do your own integration. Open a normal PR. Keep your report under 200 words.
