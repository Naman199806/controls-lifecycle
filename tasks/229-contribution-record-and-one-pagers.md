# 229 Contribution record and one-pagers: fair evidence for managers, visible to the person too

Why: managers need to understand what each person contributes: for reviews, development, promotions and hard calls. They should get that from facts, not memory or politics. Racklore already knows verified wins, projects, goals and skills. This brief turns that into a per-person record and a one-page summary with charts that a manager can collect for each report. It is deliberately **not** a ranking or a "who to let go" score. That would break trust on the floor (people stop logging honest data), misattribute line results to one person, and fall under high-risk rules for AI in employment decisions (EU AI Act Annex III 4(b)). The department list is in `docs/departments.md`; follow it. Build against `docs/org-contract.md`.

Own: `features/contribution/**`, `app/people/[id]/**`, `app/team/one-pagers/**`, `services/api/src/api/routes/contribution.py`, store module `contribution.py`, `packages/rules/src/rules/contribution.py`, `packages/reports/src/reports/one_pager.py`, migration `0229_contribution.sql`, and specs and e2e under your own names. Reuse 223 (org, `can_see`), 224 (KPIs), 225 (goals, check-ins), 226 (1:1 prep, My team), 201 (projects), 203 (tickets), 215 (verified results and case studies), 227 (ideas) and the skills matrix if one is present. Depends on 223–226. Fake whatever isn't merged yet.

1. **Contribution record** (`/people/{id}`), built only from facts Racklore already holds, each one linking to its source:
   - **Verified wins:** projects led or helped, with verified minutes recovered and savings (215 rules, not estimates); ideas that became projects; fixes captured; repeat faults eliminated.
   - **Goals and follow-through:** goals agreed, met, missed and open; check-ins kept.
   - **Work done:** tickets closed by kind, PMs done on time, engineering changes, PPAP items, holds handled (as fits the department).
   - **Skills and coverage:** skills signed off, and lines where they are the only cover.
   - **Context beside every number:** data trust for their lines, workload (open items, lines owned), and the line's difficulty against the plant (baseline OEE and stop rate). A low number on a hard line must read as context, not blame.
2. **One-pager:** a single page per person for a chosen period (quarter or year). Header (name, title, department, manager, period); 3–4 charts (wins over time, goals status, work done by kind, their lines' KPI trend with the plant line for context); top 5 verified wins with numbers; open goals; the person's own note; the manager's note. Export to PDF through `packages/reports`. **No AI writes or summarises anything about the person.** Every sentence is a template filled with cited numbers.
3. **Collect for my team** (`/team/one-pagers`): a manager picks a period and gets one-pagers for every direct report (or everyone under them) as a set of PDFs or one combined file. Sort alphabetically or by department only, never by any score.
4. **Fairness guardrails, enforced in code and tested:**
   - no composite score, no ranking, no "top/bottom" list, no comparison of one person against another;
   - each person can always see their own record and one-pager, exactly as their manager sees it, and add a note;
   - nothing about attendance, hours online, clicks or activity;
   - visibility through `can_see` only (the person, their chain above, admins). Every view and export is written to the audit log, and the person can see who exported theirs;
   - a footer on every page: "Facts from Racklore for discussion. Decisions about people are made by managers and HR, not by this software."
5. **Admin switch:** a company can turn this module off entirely, or limit it to their own reports. Ships off by default until an admin turns it on, so a buyer's HR and legal can review it first.
6. **Tests first:** every number traced to its source; the context fields; no ordering by score anywhere (an API test that tries to sort by any metric gets 400); the person sees the same page; the audit entries on view and export; the module switch. Browser specs for the record, one one-pager (desktop and print) and team collect. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
