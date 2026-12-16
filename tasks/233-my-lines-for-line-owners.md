# 233 My lines: the line owner's cockpit

Why (audit, Dec 16): line owners are Racklore's core user, but they have no page that starts from "the lines I own". Line pages are per line and organised by module, not by what the owner has to act on. Since 223 knows which position owns which line, build the owner's view.

Own: `app/my-lines/**`, `features/my-lines/**`, `services/api/src/api/routes/my_lines.py` (read-only), and specs and e2e under your own names. Reuse line KPIs (224), goals (225), stops and stop reasons (211), tickets (203), projects (201), line book approvals (202), changeovers (216), rounds (218), data trust (214) and dotted lines (223). 231 owns the sidebar: give it the key `my-lines` under Integration notes.

1. **`/my-lines`:** one card per owned line. Each card shows:
   - today's and this week's downtime minutes against normal;
   - OEE against goal;
   - the biggest loss;
   - stops waiting for a reason;
   - overdue tickets;
   - projects at risk;
   - line book changes waiting on me;
   - a data trust badge.
   Sort the cards by "needs me most", using a fixed rule written on the page.
2. **Line drill-in** keeps the existing line hub, but opens on a new **Owner** tab: the same items as the card in full, plus the people on the line (solid and dotted-line), the shift's handover notes, and the week's verified wins.
3. **One-click actions** from the card: tag stops, open the weekly review, approve a line book change, start a ticket. Each uses the existing flows.
4. **Weekly owner summary** (opt-in, 204): the same card as a message on Monday morning.
5. **Owner without data:** with no connection yet, each card says what to connect and links Connect data. No empty charts.
6. **Tests first:** the card aggregation, the "needs me most" rule, and a line owner with 0, 1 and 3 lines. Browser specs on desktop and phone. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
