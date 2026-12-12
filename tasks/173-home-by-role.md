# 173 One home page per role: what needs me today

Why (goal doc: 5 letters of intent): a plant manager, a maintenance tech (MX) and a line owner open Racklore for different reasons. Today everyone lands on the same Home and has to work out where to look. Each should see their three most useful things in the first five seconds.

Own: `features/home/**`, a new `features/roles/**` (role preference), `components/shell/nav-items.ts` ordering only, browser specs under your own names.

1. Role: Plant manager, Maintenance, Line owner. Picked once (first visit card, changeable in Settings); stored per user (local preference offline, user setting online if the API already has a place for it, else localStorage and an integration note).
2. Home per role, each from data the app already has (no new numbers):
   - **Plant manager:** downtime minutes this week vs baseline per line, the one line to look at, pilot status.
   - **Maintenance:** open stops and work orders assigned or unassigned, repeat faults, spares at risk on critical machines.
   - **Line owner:** my line's minutes lost today and this week, the biggest loss and its next step, open stops.
   Each card ends in one action ("Open the stop", "See the fix", "Review 3 items").
3. Sidebar order follows the role (the same items, the role's most used first). No item disappears.
4. Tests first: a spec per role asserting its three cards and their actions; switching role changes Home without a reload.

Done means: web tests, tsc, lint, your specs and `sidebar`, `ui-regressions` pass (`--workers=1`). Normal PR. Report under 200 words.
