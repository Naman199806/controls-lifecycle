# 221 Your sidebar: the important tabs up front, and yours to arrange

Why: Tickets and Projects (195, 201) are hidden inside "Work orders" and "Plants and lines", so people don't find them. And every person works differently: a maintenance lead lives in tickets and PM, a quality engineer in holds and rounds, a manager in the roll-up. Let each person choose and order their sidebar, starting from a good default for their role. Owning your workspace makes the tool feel like yours.

Own: `components/shell/**` (sidebar, nav-items, a new customize panel), new `features/sidebar-prefs/**`, API route and table for per-user sidebar preferences in `services/api`/`packages/store`, the nav/persona/role specs that assert the sidebar, browser specs under your own names. Other agents run in parallel: stay in your files.

## Decisions (fixed)
- **Top-level tabs for the important things.** Add Tickets (`/tickets`) and Projects (`/projects`) as their own sidebar entries. Rename "Work orders" to "Tickets" in the sidebar (work orders are one ticket kind; `/work-orders` keeps working and opens Tickets filtered to Work orders). Add a "New ticket" button in the header (keyboard `C` when not typing), visible to every role that can create tickets.
- **Role defaults** (pinned, in this order; everything else stays under "More tools"):
  - Line owner: Home, My line, Tickets, Projects, Line book, Weekly review.
  - Maintenance: Home, My work, Tickets, PM, Machines, Floor view.
  - Quality: Home, Tickets, Operator rounds, Line book, Reports.
  - Controls: Home, Tickets, Connect data, Data health, What changed.
  - Manager: Home, Plant overview, Weekly review, Projects, Tickets.
  - Admins also get Settings.
- **Customize, per person:** a "Customize sidebar" item at the bottom of the sidebar opens a panel where you can:
  - pin or unpin any page you're allowed to see (search the list);
  - reorder pinned items (drag, and Move up / Move down buttons for keyboard and phone);
  - rename a pinned item's label for yourself (original name shown as a hint; max 24 characters);
  - group pins under your own headings (optional, max 6 groups);
  - "Reset to my role's default".
- **Limits that keep it usable:** at most 12 pinned items; Home always first; pages the person can't access (206) can't be pinned; if a role change removes access, the pin hides with a one-line note, it isn't silently lost.
- **Plant admins** can set the default per role for their plant, and lock up to 3 items they need everyone to see (e.g. Tickets); locked items show a lock and can't be unpinned. Never more than 3.
- **Saved per person** on the server (follows them to phone and another computer); demo mode keeps it in the browser, labelled sample. The phone sidebar uses the same pins.

## Tests first
Unit tests for defaults per role, the 12-pin and 3-lock limits, access filtering, reset; API tests for save/load and tenant isolation; browser specs: pin, unpin, reorder by drag and by buttons, rename, reset, admin lock, role change hiding a pin, phone 390px, keyboard only. Update the existing navigation/persona/role specs to the new defaults (list each changed expectation in the PR).

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Do your own integration (router, store export, contracts/types, permission inventory, page-purpose). Normal PR. Report under 200 words.
