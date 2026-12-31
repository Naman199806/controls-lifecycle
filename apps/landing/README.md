# racklore.ai landing page

Plain HTML + CSS + one small deferred script (`main.js`), no build step, no cookies, no trackers,
no third-party requests. Separate from the product app in `apps/web`.

- `index.html`: the page. `thanks.html`: thank-you state after the waitlist form. `404.html`.
- `styles.css`: color tokens copied from `apps/web/app/globals.css` (a test keeps them in sync),
  plus the site look from brief 122: charcoal surfaces (`--bg`), thin 1px grid lines (`--grid`), square
  corners, no gradients or shadows, uppercase nav and outlined buttons. Every page shares one header
  (logo mark, Product / Pilot program / Proof / Security / Customers / About, Join the waitlist) and one footer.
- `main.js`: progressive enhancement only (sticky header, section reveal, the product tour and use-case tabs, the form's
  progress). With it blocked the page still works. CSP allows `script-src 'self'` only.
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

CI runs the tests (job `site`). Merging does not publish: the Netlify site `rackloreai` is deployed by hand.
