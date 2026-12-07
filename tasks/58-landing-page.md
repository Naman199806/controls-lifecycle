# 58 Landing page for racklore.ai

Why: something to send investors and pilot plants. Separate from the product app.

Own: `apps/landing/**` (new), `docs/screenshots/58/**`.

- A small static site (Next.js static export or plain HTML + CSS, your call; no server). Deployable to Netlify as its own site: include `apps/landing/netlify.toml`.
- Sections: hero (one-line promise for controls/maintenance teams: know which parts in your plant are obsolete and what to do before they fail), the problem (unplanned downtime from discontinued PLC parts),
  how it works in 3 steps (upload PLC project → see risk → plan migrations), what makes it trustworthy (read-only, every fact cited, AI proposes and a person confirms), screenshots of the app (reuse `docs/screenshots/47..55`),
  who it is for, FAQ (security, air-gapped plants, which vendors), and a waitlist form.
- Waitlist: Netlify Forms (`data-netlify="true"`, honeypot field), fields: name, work email, company, role, plant count. Thank-you state. No third-party trackers, no cookies banner needed.
- Follows the Racklore tokens (copy the CSS variables from `apps/web/app/globals.css`), Inter self-hosted, fast (Lighthouse performance and accessibility ≥ 95 at 390px and desktop: include the scores in the PR).
- Copy is plain and specific, no hype words. Vendor names in full. Do not claim customers or numbers we do not have.
