# 390 Half as long on a phone

On a phone the page is 18,372 px long: 22 screens. It says "read-only" seven times, has the same button four times, and the form is on screen 18. The desktop page is 12,747 px.

1. At most 9,500 px at 390 wide and 8,000 px at 1440, with nothing a visitor needs gone. Count what each section answers; two that answer the same become one (Trust and the checklist of How it works; Use cases and What it does; Company and the About page). List in the PR what went and where its answer is now.
2. The order follows the questions of a line owner: what is it, what does it look like on a line, does it work, what does it take, is it safe, what does it cost, how do I start. Proof comes before the FAQ, as now.
3. The form asks three things: name, work email, plant or company. Role and number of plants become optional and come after, on the thank-you page. Errors next to the field, in words. The founder sees the same fields in Netlify as before; the old names stay.
4. The other pages say the same as the product: "at the published price" is gone since the pilot program, `integrators.html`, `customers.html`, `design-partner.html` and `roi.html` still tell the story of exports only. Go through every sentence of the 13 pages and list each one that was no longer true.
5. A budget with a test: first load under 250 kB on a phone, largest picture painted under 2 s on a slow 4G profile, no layout shift over 0.02, no page wider than the screen at 320, 390 and 768. Run in CI (job `site`), with Playwright.
6. On a phone the menu takes two rows. One row with a menu button that works without script (`details`), the same on all pages.

Keep: the look of brief 122 (charcoal, thin lines, no gradients, outlined buttons), plain files without a build step, no cookies, no trackers, no request to another host, and every rule in `apps/landing/tests`. No invented plants, people, numbers or logos; every sample says so. Pictures at 390, 768 and 1440 in the PR.

Start after 387 and 388 are merged. Owns: all pages and `styles.css` of `apps/landing` except the files of 387 and 388. No migration.

Done means: tests first (`pytest apps/landing`, CI job `site`), checked by eye at 390, 768 and 1440, no console error, no page wider than the screen. Sample data only, labelled. Update `apps/landing/README.md`. Normal PR; then read CI with gh, fix and push until green. Merging does not publish: the founder says when the site goes live. Report under 200 words.
