# 387 A line you can touch

The public page shows a picture of a line in 3D (Dec 30, 2026). A visitor can look at it and nothing else. The product's promise is "every stop, solved once": let them do it once, in a minute, before we ask for their name.

1. In place of the picture, a small sample line that runs: 8 to 10 machines, drawn with SVG or canvas, moving product, one machine stops by itself after a few seconds. The picture stays as what people see without script, with reduced motion, and while it loads.
2. The visitor clicks the stopped machine and goes through what an operator and a technician go through: the fault, the suggested reason to confirm, the fix that worked last time with its source, "fixed". The line runs again and the count of minutes lost stops. The second time the same fault comes, the fix is there at once. That is the whole message; one sentence says it at the end, next to "Join the waitlist".
3. Works with a finger, a mouse and the keyboard, and reads well in a screen reader (each step is text, not only a drawing). Nothing moves off screen or when the tab is hidden; a pause button.
4. At most 25 kB of our own script, no library, nothing loaded before it is near the screen. The page's first load may not get slower: measure before and after.
5. The words and the order of the steps are the product's own (`features/stops`, the floor pages). If the product says it otherwise, the product wins.
6. Found while taking the pictures: the sample Live page of the app can say "Filler has been stopped 70 min" while its card says it is running, and performance 121%. Make the sample tell one story (the app's mock only), with a test.

Keep: the look of brief 122 (charcoal, thin lines, no gradients, outlined buttons), plain files without a build step, no cookies, no trackers, no request to another host, and every rule in `apps/landing/tests`. No invented plants, people, numbers or logos; every sample says so. Pictures at 390, 768 and 1440 in the PR.

Owns: section `#overview` of `apps/landing/index.html`, a new `line-demo.js` and `line-demo.css`, `scripts/capture.mjs`; the Live sample in `apps/web/lib/mock`. No migration.

Done means: tests first (`pytest apps/landing`, CI job `site`), checked by eye at 390, 768 and 1440, no console error, no page wider than the screen. Sample data only, labelled. Update `apps/landing/README.md`. Normal PR; then read CI with gh, fix and push until green. Merging does not publish: the founder says when the site goes live. Report under 200 words.
