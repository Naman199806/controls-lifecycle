# 391 A page for each reader

One link goes to a plant manager, a maintenance lead, a controls engineer and someone in IT. They ask different things and get the same page.

1. Four pages: `/line-owners`, `/maintenance`, `/controls-engineers`, `/it-and-ot`. Each: the question they come with as the headline, one screen of the product that answers it, three things it does for them, what they have to give, their five questions, one next step. Nothing longer than four screens on a phone. The three tabs of Use cases become links to them.
2. `/it-and-ot` is the one an IT reviewer reads before a call: one drawing of what runs where, which ports (none open, 443 out), what is read, where data is kept, what is never done, how to remove it. Every sentence points at `docs/pilot/security-overview.md` or `docs/collector.md`; a test compares the facts (ports, sources, region, retention days) with those documents, so the page cannot drift.
3. `/controls-engineers` shows a real mapping: a PLC tag, the machine state it becomes, the stop it makes, and what happens when the link drops (the gap is shown, not filled).
4. Each page is the end of its own short link for a mail or a QR code; the form keeps which page the person came from in the existing hidden field. No tracking.
5. For search and for assistants: titles and descriptions per page, `sitemap.xml`, FAQ and organisation data in the standard format (schema.org), `llms.txt` with what the product does and does not do. Only facts that are on the page.
6. Tests: the facts of point 2, every link, one headline per page, and that no page promises what the FAQ says has not happened yet.

Keep: the look of brief 122 (charcoal, thin lines, no gradients, outlined buttons), plain files without a build step, no cookies, no trackers, no request to another host, and every rule in `apps/landing/tests`. No invented plants, people, numbers or logos; every sample says so. Pictures at 390, 768 and 1440 in the PR.

Start after 390. Owns: the four new pages, `sitemap.xml`, `robots.txt`, `llms.txt`, the Use cases section. No migration.

Done means: tests first (`pytest apps/landing`, CI job `site`), checked by eye at 390, 768 and 1440, no console error, no page wider than the screen. Sample data only, labelled. Update `apps/landing/README.md`. Normal PR; then read CI with gh, fix and push until green. Merging does not publish: the founder says when the site goes live. Report under 200 words.
