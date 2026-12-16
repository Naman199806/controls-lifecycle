# 232 Me: one hub for my work, my numbers and my contribution

Why (audit, Dec 16): a person's own things are scattered. My work is under Fix, My scorecard hides behind Goals, alerts sit at /me/alerts, and their contribution record (229, `/people/{id}`) isn't linked anywhere for themselves. People should open one place and see themselves.

Own: `app/me/**` (except existing `/me/alerts` internals, which you link), `features/me-hub/**`, `services/api/src/api/routes/me.py` (a read-only summary), and specs and e2e under your own names. Reuse 225 (scorecard), 229 (contribution), 226 (manager's 1:1 notes), my-work, alerts and 228 (setup status). 231 owns the sidebar: give it the key `me` under Integration notes.

1. **`/me` tabs:** Overview · My work · Scorecard · Contribution · Goals · Alerts · Setup. Each tab reuses the existing page. Don't copy it.
2. **Overview**, one screen:
   - what needs me today: stops to tag on my lines, tickets due, PMs, rounds, approvals waiting on me;
   - my KPIs against goals (4 cards);
   - my last 3 verified wins;
   - my next 1:1 with its shared notes;
   - setup steps left from 228.
3. **Contribution tab:** my own 229 record and one-pager, exactly as my manager sees it. I can add my note and download my PDF. If the company turned 229 off, the tab says so plainly.
4. **Development:** skills I'm signed off on and those about to expire (if a skills matrix exists), plus goals marked "development".
5. **Phone first:** Overview and My work work on the floor phone (205).
6. **Same rules:** only my own data, plus nothing hidden that my manager can see about me.
7. **Tests first:** the overview aggregation per department, the contribution tab matching the manager's view, the switch off. Browser specs for desktop and phone. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
