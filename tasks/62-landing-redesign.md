# 62 Landing page redesign with the ui-ux-pro-max skill

Why: Naman's feedback on apps/landing (brief 58): "looks pretty stale". It reads like a plain document. It must look like a serious,
modern industrial-software company an investor or plant manager remembers.

Own: `apps/landing/**`, `docs/screenshots/62/**`. Do not touch apps/web.

## Use the skill (vendored at `.claude/skills/ui-ux-pro-max`, read its SKILL.md first)
1. Design system: `python .claude/skills/ui-ux-pro-max/scripts/search.py "industrial IoT manufacturing platform" --design-system -p "Racklore" --persist --output-dir apps/landing/design-system`
   It recommends a **Real-Time / Operations landing**: dark technical hero with a live product preview, key indicators, how it works, CTA. Use that pattern.
2. Targeted searches as you go (`--domain landing`, `--domain typography "technical industrial"`, `--domain motion`, `--domain ux` for forms/contrast/reduced motion, `--stack html-tailwind` if you use Tailwind).
3. Run its pre-delivery checklist (`references/pro-rules.md`) before you open the PR and paste the ticked list in the PR body.

## Direction (Racklore-specific, these win over generic skill output)
- **Brand stays Racklore**: signal amber accent (#E8890C family) for the primary CTA and highlights, lifecycle status colours for meaning (Active green, Active Mature blue, End of Life amber, Discontinued red). Ignore the skill's generic blue/glassmorphism palette; no glassmorphism.
- **Control-room hero**: deep near-black navy background, big confident headline, short subhead, two CTAs (Join the waitlist / See how it works). On the right (below on mobile): a **live product preview built in HTML/CSS/SVG**, not a screenshot: a stylised PLC rack (chassis with modules) being "scanned", modules lighting up with status pills, a small risk list ticking in (catalog numbers in mono like 1756-L61 → Discontinued, 1756-ENBT → End of Life), a risk score counting up. Subtle, smooth, 60fps, pauses offscreen, fully static under prefers-reduced-motion.
- **Sections**: Hero → strip of honest facts (Rockwell Automation · Siemens · Mitsubishi Electric; L5X · AML · GX Works CSV; Read-only; Every fact cited) → The problem (downtime from discontinued parts, told with one strong visual, no invented statistics) → How it works (3 steps, each with its own mini illustration or real app screenshot in a device frame) → Product tour (tabbed: Risk dashboard, Device page, Review queue, Reports, Walkdown on phone, using `docs/screenshots/47..61`, crisp, framed) → Trust (read-only, cited sources, AI proposes and a person confirms, works for air-gapped plants) → Who it is for → FAQ (accordion) → dark CTA band with the waitlist form → footer.
- **Typography**: a characterful display face for headlines paired with a clean sans for body and a mono for catalog numbers (pick via the skill's typography search; e.g. a geometric/grotesk display + Inter or IBM Plex Sans + JetBrains Mono). **Self-host all fonts** (no Google Fonts CDN), subset, `font-display: swap`.
- **Detail that signals quality**: subtle grid/blueprint texture in dark sections, crisp 1px borders, generous spacing, consistent radius, hover states 150-250ms, sticky translucent nav that solidifies on scroll, section reveal on scroll (IntersectionObserver, reduced-motion safe). SVG icons only (no emoji).
- **Honesty**: no fake logos, customers, testimonials or numbers. Copy plain and specific. Vendor names in full.
- **Keep working**: the Netlify waitlist form (`data-netlify="true"`, honeypot, same field names: name, work email, company, role, plant count), thank-you state, `netlify.toml`, 404 page, robots.txt, favicon. Static only, no server. No trackers.
- **Quality bar**: Lighthouse performance, accessibility, best practices and SEO ≥ 95 on mobile and desktop (paste scores), CLS < 0.05, contrast AA, keyboard and screen-reader friendly, works at 375/768/1024/1440.

## Done means
Before/after screenshots (desktop 1440 and mobile 390, full page) in `docs/screenshots/62/` embedded in the PR, the checklist, Lighthouse scores, and the existing landing tests updated and passing.
Commit, push, open the PR. Final report under 200 words.
