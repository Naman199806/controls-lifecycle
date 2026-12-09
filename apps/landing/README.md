# racklore.ai landing page

Plain HTML + CSS + one small deferred script (`main.js`), no build step, no cookies, no trackers,
no third-party requests. Separate from the product app in `apps/web`.

- `index.html`: the page. `thanks.html`: thank-you state after the waitlist form. `404.html`.
- `styles.css`: color tokens copied from `apps/web/app/globals.css` (a test keeps them in sync),
  plus the site look from brief 122: charcoal surfaces (`--bg`), thin 1px grid lines (`--grid`), square
  corners, no gradients or shadows, uppercase nav and outlined buttons. Every page shares one header
  (logo mark, Product / Pricing / Security / About, Join the waitlist) and one footer.
- `main.js`: progressive enhancement only (sticky header, section reveal, the product tour and use-case tabs, the demo
  console animation with three scenes (PLC rack, plant asset list, line losses turning into a fix with payback), scene buttons and pause, offscreen and reduced-motion handling). With it blocked the page still
  works and the hero shows its final static state. CSP allows `script-src 'self'` only.
- `fonts/`: Space Grotesk, Inter and JetBrains Mono variable fonts, self-hosted and subset to Latin
  basics (OFL licences in `fonts/`). Re-subset with fontTools `pyftsubset` if you need more glyphs.
- `img/`: WebP product screenshots made from `docs/screenshots/47..66` by `scripts/build_images.py`
  (`py -3.12 apps/landing/scripts/build_images.py [name ...]`, needs Pillow), and free-licence photos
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
