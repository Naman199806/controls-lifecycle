# racklore.ai landing page

Plain HTML + CSS, no build step, no JavaScript, no cookies, no third-party requests.
Separate from the product app in `apps/web`.

- `index.html`: the page. `thanks.html`: thank-you state after the waitlist form. `404.html`.
- `styles.css`: color tokens copied from `apps/web/app/globals.css` (a test keeps them in sync).
- `fonts/`: Inter variable (latin), self-hosted, OFL licence in `fonts/OFL.txt`.
- `img/`: WebP images made from `docs/screenshots/49..55` by `scripts/build_images.py`
  (`py -3.12 apps/landing/scripts/build_images.py`, needs Pillow).

## Deploy (Netlify)
New site from this repo with base directory `apps/landing`. `netlify.toml` publishes the folder as is.
Turn on form detection: the waitlist is a Netlify Form named `waitlist` (honeypot `bot-field`);
submissions show under Forms in the Netlify site.

## Preview and test
    py -3.12 -m http.server 8058 --directory apps/landing
    pytest apps/landing
