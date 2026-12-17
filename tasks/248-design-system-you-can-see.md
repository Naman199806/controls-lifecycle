# 248 A design system you can see, and that the app follows

Why: 208 (Base UI) and 209 (unslop) set the direction: exact, calm, shop-floor practical, with the andon status stripe as the signature. Since then about 40 briefs added pages, and each picked its own spacing, headings, badges and empty layouts. Make the system explicit, visible, and checked by CI.

Own: `app/design/**` (new style guide, admins only), `apps/web/app/globals.css` and the Tailwind theme (tokens only), `components/ui/primitives.tsx` and `page-parts.tsx` (extend, don't break), a new lint rule package under `apps/web/eslint/`, and specs under your own names. Follow `.claude/skills/unslop/` and brief 209's direction. Don't restyle pages one by one: fix the tokens and components, then let lint find the rest.

1. **Tokens:** one scale each for spacing (4-pt), type (6 steps, tabular numbers for all figures), radius (3), elevation (2), and colour roles: ink, muted, surface, line, accent, and the status colours running, stopped, idle, warning and unknown, shared with the andon stripe. Light and dark both meet WCAG AA contrast, tested.
2. **Living style guide (`/design`):** every primitive (Button, Badge, Card, PageHeader, Tabs, Menu, Dialog, Combobox, Skeleton, NextStep, MetricCard) in every state, light and dark, compact and comfortable. Each one comes with copy-ready usage and do/don't notes.
3. **Density:** a comfortable/compact switch per person (Me › Settings). Compact tightens tables and lists, never targets on the floor phone.
4. **Lint:** fail CI on raw hex colours, arbitrary Tailwind values (`p-[13px]`), off-scale font sizes, emoji in UI labels, gradients, and uppercase tracked labels (209's "tells"). Existing violations get fixed in this PR or listed in an allowlist with a dated note; don't add to the allowlist.
5. **Page anatomy:** one `PageHeader` (title, one-line why, primary action on the right, breadcrumbs above it from 231). Any page with its own header layout moves to it.
6. **Accessibility:** run axe on every page in the crawl. Zero serious or critical issues, visible focus everywhere, and reduced-motion respected.
7. **Tests:** token contrast, the lint rule on fixtures, `/design` renders every primitive, and the axe crawl.

Done means: tests, tsc, lint, your own specs (`--workers=1`, or let CI run them). Open a normal PR with before/after screenshots of 5 pages. Keep your report under 200 words.
