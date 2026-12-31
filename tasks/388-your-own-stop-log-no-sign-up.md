# 388 Your own stop log, no sign-up

The best proof is the visitor's own line. The app has `/try` (brief 189): drop a stop log, see the minutes lost, everything in the browser. The public page linked to it for two weeks, but the page was never on the public site, so the link led nowhere (found Dec 30; the link is gone now).

1. `try.html` on the public site: drop a CSV or Excel stop log, or use the sample. It shows minutes lost, the three biggest causes, how often each came back and the longest stop. Nothing leaves the browser: no request at all after the page is loaded, proven by a test that counts them, and said in one line on the page.
2. The same rules as the product: reuse the reader and the formulas of the app's `/try`, built into one file by a small script that is run by hand and checked in, with a test that both give the same numbers on the same logs. No second set of formulas.
3. Real logs are messy: other column names, two date orders, a decimal comma, a stop over midnight, a stop without an end. Say what was read, what was left out and why, and let the person correct the columns.
4. The result can be saved as a one-page PDF through the browser's own print, with "calculated in your browser from your file" on it, and leads to the pilot page. The file's content is never put into the form.
5. A log with fewer than ten stops, or no times, gets a plain answer about what is missing, not an empty chart.
6. Linked from the hero again, and from the ROI page, which takes the minutes over if the person wants that.

Keep: the look of brief 122 (charcoal, thin lines, no gradients, outlined buttons), plain files without a build step, no cookies, no trackers, no request to another host, and every rule in `apps/landing/tests`. No invented plants, people, numbers or logos; every sample says so. Pictures at 390, 768 and 1440 in the PR.

Owns: `apps/landing/try.html`, `try.js`, `try.css`, its build script and tests, the second link in the hero. Not section `#overview` (387). No migration.

Done means: tests first (`pytest apps/landing`, CI job `site`), checked by eye at 390, 768 and 1440, no console error, no page wider than the screen. Sample data only, labelled. Update `apps/landing/README.md`. Normal PR; then read CI with gh, fix and push until green. Merging does not publish: the founder says when the site goes live. Report under 200 words.
