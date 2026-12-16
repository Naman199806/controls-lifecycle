# 226 Manager views: my team, everyone under me, and every project under me

Why: each manager, at every level and in every department, should see their people's goals, KPIs and projects in one place, without asking for spreadsheets. Their manager should see the same one level up.

The agreed department list, with each one's KPIs and work, is in `docs/departments.md`. Follow it.

**Running in parallel with 223–227:** build against `docs/org-contract.md`. Implement the names your brief owns, with a fake. For names other briefs own, put a minimal fake in your own tests that follows the contract. Don't wait for them.

Own: `features/my-team/**`, `app/team/**`, `app/departments/**`, `services/api/src/api/routes/my_team.py`, and specs and e2e under your own names. Reuse 223 (org), 224 (KPIs), 225 (goals and scorecards), 201 (project views; don't copy them), 203 (tickets), 204 (notifications) and 219 (place roll-ups).

1. **My team** (`/team`): one row per direct report, showing their goals (on track / at risk / off track counts), key KPIs, projects at risk, overdue tickets and last check-in. Expand a row to see their reports. Toggle "Direct" or "Everyone under me", and filter by department, plant and level.
2. **Everyone under me:** roll up goals and KPIs per department in my subtree. Show where it's slipping (rules: a goal off track 2 check-ins running, a KPI that worsened 3 weeks running, no check-in in 3 weeks). Each slip comes with its reason.
3. **All projects under me:** every project owned by anyone in my subtree or dotted-line slice, as a 201 table, board or timeline. Group by person, department, line or goal.
4. **Department pages** (`/departments/{id}`): the department's goals, KPIs, people, projects and open work. Visible to the department's chain and to plant leadership.
5. **Plant leadership view:** all departments side by side for one plant, each with goals and KPI status. Click into any department.
6. **1:1 prep:** for any report, a page with their goals, check-ins, wins (verified minutes and savings), stuck items and what changed since the last 1:1, plus a shared notes field that both people can see.
7. **Weekly note** (opt-in, 204): what moved in my subtree, which goals are at risk, which projects went off track, and missing check-ins.
8. **No leaderboard:** no ranking of people against each other. Compare departments or lines, not individuals.
9. **Tests first:** subtree aggregation, the slip rules, visibility with dotted lines, and that a peer or someone above gets 403/404. Browser specs for team (both toggles), projects under me, a department page and 1:1 prep. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or CI). Open a normal PR. Keep your report under 200 words.
