# 389 The site in Spanish

The floor pages of the product are in Spanish; the site says so and is English only.

1. `/es/` for the home page, the pilot page, security, proof and the form with its thank-you page. The other pages say in Spanish that they are in English. A switch in the header keeps the page and the place on it. The browser's language decides the first visit only through a line that offers the other language, never a jump.
2. One source of words: a words file per language and a small script that writes the pages from the English ones, so a change in English shows which Spanish sentence is now old. A test fails on a missing or old sentence.
3. Use the words of `docs/spanish-review.md` and the product's own word files for stops, reasons, shift and handover. Mark every new sentence in `docs/spanish-review.csv` for the reviewer. The page may not claim a native review before there was one.
4. Product pictures in Spanish where the product screen has Spanish (`scripts/capture.mjs` takes both).
5. `lang`, `hreflang`, titles, descriptions, the share picture and picture texts in both languages. The form sends its language, so the answer comes in the right one.

Keep: the look of brief 122 (charcoal, thin lines, no gradients, outlined buttons), plain files without a build step, no cookies, no trackers, no request to another host, and every rule in `apps/landing/tests`. No invented plants, people, numbers or logos; every sample says so. Pictures at 390, 768 and 1440 in the PR.

Do this last of 387 to 391: it translates what they built. Owns: `apps/landing/es/**`, the words files, the script, the switch in the header. No migration.

Done means: tests first (`pytest apps/landing`, CI job `site`), checked by eye at 390, 768 and 1440, no console error, no page wider than the screen. Sample data only, labelled. Update `apps/landing/README.md`. Normal PR; then read CI with gh, fix and push until green. Merging does not publish: the founder says when the site goes live. Report under 200 words.
