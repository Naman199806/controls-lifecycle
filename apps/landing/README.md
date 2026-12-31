# racklore.ai landing page

Plain HTML + CSS + one small deferred script (`main.js`), no build step, no cookies, no trackers,
no third-party requests. Separate from the product app in `apps/web`.

- `index.html`: the page. `thanks.html`: thank-you state after the waitlist form. `404.html`.
- `styles.css`: color tokens copied from `apps/web/app/globals.css` (a test keeps them in sync),
  plus the site look from brief 122: charcoal surfaces (`--bg`), thin 1px grid lines (`--grid`), square
  corners, no gradients or shadows, uppercase nav and outlined buttons. Every page shares one header
  (logo mark, Product / Pilot program / Proof / Security / Customers / About, Join the waitlist) and one footer. Below
  900px the links sit under a **Menu** button (`details`, so it works without script); the two lists must match.
- `main.js`: progressive enhancement only (sticky header, section reveal, the product tour tabs, closing the phone menu,
  the form's errors in words and its progress). With it blocked the page still works. CSP allows `script-src 'self'` only.
- The home page (brief 390) answers a line owner in this order: what it is, what it looks like (`#overview`, `#tour`),
  does it work (`#validated`), what it takes (`#how`), is it safe (`#trust`), what it costs (`#cost`), questions, and the
  form. Add a section only for a question none of these answers. It is at most 9,500px tall at 390 wide and 8,000px at
  1440.
- The waitlist form asks name, work email, and plant or company. `role` and `plants` stay declared there as hidden
  fields (Netlify drops undeclared ones); `thanks.html#more` asks them as optional and posts them to the same `waitlist`
  form with the email, so they arrive as a second entry under the same names.
- `line-demo.js`, `line-demo.css`: the line a visitor can touch in `#overview` (brief 387): 9 machines, one stops, the
  visitor confirms the reason, reads the last fix, saves it; the second time the fix is there at once. `main.js` fetches
  both only when the section is near, and never with reduced motion; the picture stays in the HTML for those, for no
  script and while loading. No requests, nothing stored, made-up data and labelled so. Its words are the product's
  (`apps/web`: stop reasons, "Last time this happened", close with a fix); a test fails when the product renames them.
  Own script stays under 25 kB. Walk it in a browser with `node apps/landing/scripts/capture.mjs line-demo`
  (needs the preview server below; takes 390, 768 and 1440 pictures into `docs/screenshots/site`).
- `try.html`, `try.js`, `try.css`: "your own stop log, no sign-up" (brief 388). The file is read in the browser and
  nothing is requested after the page has loaded. `try-core.js` is **generated** from the app's `/try` rules
  (`apps/web/features/try/stop-log.ts`): after changing that file run `node apps/landing/scripts/build_try.mjs`
  (Node 22.13 or newer) and check the result in; a test fails if it is stale. `try.js` only reads messy files (date order, decimal
  comma), asks the same rules for three causes and the longest stop, and draws. The roi page takes the average minutes
  per stop from the address (`roi.html#minutes_to_fix=...`).
- `fonts/`: Space Grotesk, Inter and JetBrains Mono variable fonts, self-hosted and subset to Latin
  basics (OFL licences in `fonts/`). Re-subset with fontTools `pyftsubset` if you need more glyphs.
- `img/`: WebP product pictures of the app in sample mode. `scripts/capture.mjs` takes them into `docs/screenshots/site`,
  `scripts/build_images.py [name ...]` crops and compresses them (needs Pillow). `og.png` is taken from `scripts/og.html`.
  Look at every new picture before using it: it may not read like the result of a real plant. Also free-licence photos
  (`photo-*.webp`) made by `scripts/build_photos.py`. Every photo's source and licence is in `img/CREDITS.md`.
- `design-system/`: output of the ui-ux-pro-max skill (`MASTER.md`) and the Racklore override
  for this page (`pages/landing.md`), which wins where they differ.

## Deploy (Netlify)
New site from this repo with base directory `apps/landing`. `netlify.toml` publishes the folder as is.
Turn on form detection: the waitlist is a Netlify Form named `waitlist` (honeypot `bot-field`);
submissions show under Forms in the Netlify site.

## Preview and test
    py -3.12 -m http.server 8058 --directory apps/landing
    pytest apps/landing

The browser checks for `try.html` need `pip install -c constraints.txt playwright` and `playwright install chromium`
(without them they are skipped locally, never in CI). `tests/test_short_page.py` measures the budget in that browser: first load under 250 kB on a phone (text gzipped, as
Netlify sends it), largest paint under 2s on slow 4G, layout shift at most 0.02, no page wider than 320, 390 or 768.
The CI job `site` runs the tests. Merging does not publish: the Netlify site `rackloreai` is deployed by hand.
