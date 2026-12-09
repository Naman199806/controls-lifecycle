# Brief 122: Landing site redesign (dark industrial style)

Owner files: `apps/landing/**` only (HTML, `styles.css`, `main.js`, `img/`, `tests/`).

## Why
The founder wants the public site (https://rackloreai.netlify.app) to look like a reference design he made:
a dark, minimal, engineering look. Keep every word of our current copy and positioning. Change the look.

## Reference style (match this)
- Background charcoal (#1E1E1E to #232323), thin 1px grid lines (#2E2E2E) dividing sections and columns,
  like an engineering drawing. No gradients, no glow, no rounded "SaaS" cards.
- Header: a square grid logo mark on the left (use our Racklore mark), UPPERCASE nav links on the right
  (Product, Pricing, Security, About), and one outlined UPPERCASE button "Join the waitlist".
- Hero split 50/50 with a vertical grid line between:
  - left: a very large white sans headline (about 64-72px desktop, tight leading, Helvetica/Inter-like),
    a muted grey lede, and one outlined UPPERCASE button
  - right: a full-bleed photo that bleeds to the edge
- Section 2: a centered large statement ("Every stop, solved once." works) with a short muted line under it.
- "How it works": left column with a big heading, a paragraph and a 4-item checklist with square boxes;
  right column with a thin-line schematic diagram (boxes and connectors with tiny UPPERCASE labels,
  monospace), drawn as inline SVG: FAULT → LINE MAIN (manuals, PLC, history) → FIX + SPARE → LESSON SAVED.
- "What we do": a 3x2 grid of cells separated by thin lines; each cell has a small line icon, a title and one line.
  Use our real capabilities: OEE and KPIs, Troubleshooting, Projects, Spares and obsolescence, Line main and
  handover, Security and read-only.
- "Use cases": tabs on the left (UPPERCASE, stacked, the active one highlighted) and a photo or product
  screenshot on the right: Line owners, Maintenance, Controls engineers.
- "Company" (optional, before the CTA): a short grid of cells (Mission, Founder, Security, Contact) in the same thin-line style.
- Closing CTA band: a full-bleed dark photo with a big white headline bottom-left ("Run your line from one place.")
  and one outlined button "Join the waitlist".
- Footer: four columns separated by thin vertical lines (Racklore: About, Customers, Integrators; Product: How it works,
  Line main, OEE and KPIs, Troubleshooting, Spares; Use cases: Line owners, Maintenance, Controls engineers;
  Company: Security, Pricing, Contact), then a bottom row with the copyright left and Privacy / Terms right.
- Keep the waitlist form, FAQ, pricing and footer content, restyled to match.
- Other pages (pricing, security, about, customers, integrators, thanks, 404, lookup) get the same header,
  footer, colours, type and grid lines.

## Images
- Use our own product screenshots in `img/` where a product view fits.
- For photos (production line, PLC cabinet, circuit board close-up), use only free-licence photos
  (Unsplash or Pexels). Save them to `img/` as webp at about 1600px and 800px (`-sm`), and list each photo's
  source URL and licence in `apps/landing/img/CREDITS.md`. No real company logos or brand names visible in photos.
  If you cannot download, use the existing screenshots and note it in the PR.

## Rules
- Do not change any copy, claims, prices or links unless a test forces it. Do not add customer claims,
  pilot claims or plant counts.
- Accessibility: text contrast at least 4.5:1, focus states visible, `prefers-reduced-motion` respected, real
  alt text.
- Mobile first: check 390px and 1440px. Lighthouse performance at least 90 on mobile: lazy-load images below
  the fold and keep the hero image under 250 KB.
- No tracking, no cookies, no external font or script CDNs (self-host any font in `fonts/`).
- Keep all existing tests passing; update only tests that assert old CSS or class names, and add tests for:
  the header nav, the hero split, the how-it-works schematic, the 6 capability cells and the use-case tabs
  (keyboard reachable, `role="tablist"`).

## Done when
- `pytest apps/landing/tests` passes.
- Screenshots of index, pricing and security at 1440 and 390 are in `docs/screenshots/122/` and linked in the PR.
- Draft PR open to `main` with integration notes and the image credits.
