# 247 Org chart you can see and rearrange, like Teams

Why: Settings › Org (223) shows the org as an indented list. People expect a top-down chart: boxes connected by lines, CEO at the top, branches below, like Microsoft Teams or the user's sample (CEO → CTO, COO, CFO, CRO → departments). Admins also want to drag a person or a whole branch to another manager, and draw dotted lines to another manager or branch.

Own: `features/org/**` (the view layer: add `org-chart.tsx`, keep the list as a second view), `app/settings/org/**`, `services/api/src/api/routes/org.py` (move and dotted-line endpoints only, reusing 223's store rules), and specs under your own names. 223's rules (no cycles, moving a subtree moves its reports, history kept) stay the source of truth.

1. **Chart view (the default):**
   - top-down tree with rounded boxes showing name, title and a department colour chip, with right-angle connectors from each manager to their reports;
   - dotted lines drawn dashed, with a small label (e.g. "Dotted: Filler line 1");
   - pan and zoom (mouse, trackpad, pinch), fit to screen, and collapse or expand any branch with a count of the people under it;
   - search that flies to a person and highlights the path up to the top;
   - a breadcrumb of the selected person's chain;
   - wide levels wrap into rows under their manager, so a manager with 12 reports stays readable;
   - layout by a tidy-tree algorithm, with no overlaps for 500 people.
2. **List view** stays (today's view) as a toggle, and it's the accessible fallback.
3. **Drag to move** (admins, or whoever 206 allows):
   - drag a person, with their branch, onto another manager's box;
   - a drop preview shows the new chain;
   - a confirm dialog lists who moves ("Taylor Moss and 2 reports move from Chris Boyd to Lee Park");
   - invalid drops (onto themselves or their own subtree) are refused, using 223's cycle rule;
   - every move is audited and undoable for 10 minutes.
4. **Link to another manager or branch:**
   - hold Alt while dropping, or use "Add dotted line…" from the box menu;
   - creates a dotted line to a manager, a line, an area or a project (223's DottedLine);
   - remove it from the box menu.
5. **Keyboard and touch:** arrow keys move focus through the chart. "Move to…" and "Add dotted line…" open a searchable picker, so every drag has a non-drag way. Long-press to drag on touch.
6. **Who can see:** the chart shows only people the viewer may see (`can_see`). Non-admins see it read-only from Me › My team and department pages.
7. **Tests first:** layout (no overlaps, stable order), drop validation, the move preview list, dotted-line create and remove, the audit and undo. Browser specs for chart render, search, drag move with confirm, Alt-drop dotted line, and the keyboard "Move to…". An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
