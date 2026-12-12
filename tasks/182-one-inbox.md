# 182 One inbox for what needs attention

Why: alerts, notifications, the review queue badge and "what changed" each ask for attention in a different place. People miss what matters or stop looking.

Own: `features/notifications/**`, `features/alerts/**` (web side only), the header bell, browser specs under your own names. The review queue itself stays; the inbox links to it.

1. One inbox (bell in the header, count badge): items from alerts, notifications, review items waiting for me, and changes on my line. Each item: what happened in one line, where (line, machine), when, and one action button that opens the record.
2. Grouped by Today / Earlier; filter by line and type; mark done (one or all). Done items stay findable for 30 days.
3. Defaults per role (manager: line-level summaries; maintenance: stops, faults, parts; line owner: my line) if brief 173's `useRole()` exists on main; otherwise one default and an integration note.
4. Quiet hours and a "daily digest" preview page (what an email would say). Do not send email.
5. Tests first: specs for the badge count, an item's action, mark all done, filter by line.

Done means: web tests, tsc, lint, your specs and `ui-regressions` pass (`--workers=1`). Normal PR. Report under 200 words.
