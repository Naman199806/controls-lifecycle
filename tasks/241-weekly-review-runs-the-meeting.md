# 241 The weekly review runs the meeting

Why: the weekly review (212, review, weekly-review) shows the week's numbers, but the meeting itself still lives in someone's slides. The agenda, decisions and follow-ups should come from Racklore, so last week's actions are checked automatically and decisions turn into tickets and projects.

Own: `features/weekly-review/**`, `features/review/**` (merge into weekly review per 231, keeping redirects), `services/api/src/api/routes/weekly_review*.py`, store module `weekly_review.py` (extend), migration `0241_review_meeting.sql`, and specs under your own names. Use 236's metric components and 225 goals.

1. **Agenda built from data** per line or department, using fixed rules:
   - last week's actions and their status;
   - KPIs against goals that moved most;
   - top 3 losses;
   - projects at risk (238 health);
   - overdue tickets over 7 days;
   - open line book approvals.
   The owner can reorder or add items.
2. **Meeting mode:** a timer per item, presenter view, and a quick "decision" or "action" capture on each item. An action becomes a ticket or project task with an owner and due date, in one step.
3. **Attendance and notes:** who was there, notes per item, and a 1-page summary sent through 204 after the meeting, rendered with 236 components.
4. **Follow-up:** next week's agenda opens with last week's actions. Each is done, late or dropped, with the reason kept.
5. **Department and plant reviews** use the same engine with their own scope (226 and 234 pages link to it).
6. **Tests first:** agenda rules, action to ticket, the carry-over logic, summary content. Browser specs for meeting mode on desktop and on a TV-size screen. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
